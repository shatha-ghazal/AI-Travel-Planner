from collections import Counter, OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass
from math import ceil
import hashlib
import hmac
import json
import logging
from threading import BoundedSemaphore, Lock
from time import monotonic
from uuid import UUID

import httpx2

from app.schemas.attractions import AttractionDetails, AttractionPhoto
from app.schemas.trip import Activity, Itinerary, TripCreate
from app.services.admission import MAX_RATE_AGE, convert_admission, converted_amount, normalized, official_admission, utc_date
from app.services.attraction_sources import (
    AttractionSources, MAX_REQUESTS, PHOTO_WINDOW_SECONDS, USER_AGENT, cached, destination_key, read_cache, retry_after, wikimedia_name,
)

PERIODS = ("morning", "afternoon", "evening")
MAX_UNIQUE = 48
lookup_slot = BoundedSemaphore(1)
rate_slot = BoundedSemaphore(1)
request_lock = Lock()
last_lookup: OrderedDict[tuple[UUID, str], float] = OrderedDict()
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PhotoDelivery:
    photo: AttractionPhoto | None = None
    website: str | None = None
    outcome: str = "unavailable"
    retry_after: int | None = None


photo_requests: dict[tuple, Future[PhotoDelivery]] = {}



def signature(details: AttractionDetails, destination: str, title: str, secret: str) -> str:
    data = json.dumps(
        [normalized(destination), normalized(title), details.model_dump(mode="json", exclude={"seal"})],
        separators=(",", ":"), sort_keys=True, ensure_ascii=False,
    )
    return hmac.new(secret.encode(), b"attraction-details-v1\0" + data.encode(), hashlib.sha256).hexdigest()


def trusted_details(activity: Activity, destination: str, secret: str) -> AttractionDetails | None:
    details = activity.attraction
    if (activity.category == "attraction" and details is not None
            and hmac.compare_digest(details.seal, signature(details, destination, activity.title, secret))):
        return details
    return None


def trusted_itinerary(itinerary: Itinerary, destination: str, secret: str) -> Itinerary:
    return itinerary.model_copy(update={"days": [
        day.model_copy(update={
            period: [activity.model_copy(update={"attraction": trusted_details(activity, destination, secret)})
                     for activity in getattr(day, period)] for period in PERIODS
        }) for day in itinerary.days
    ]})


def allow_lookup(account_id: UUID, kind: str, interval: float = 3) -> bool:
    now = monotonic()
    key = (account_id, kind)
    with request_lock:
        previous = last_lookup.get(key)
        if previous is not None and now - previous < interval:
            return False
        last_lookup[key] = now
        last_lookup.move_to_end(key)
        if len(last_lookup) > 1024:
            last_lookup.popitem(last=False)
    return True


def enrich_trip(
    payload: TripCreate, secret: str, sources: AttractionSources | None, *, skipped: str | None = None, include_photos: bool = True,
) -> Itinerary:
    itinerary = trusted_itinerary(payload.itinerary, payload.destination, secret)
    today = utc_date()
    place_key = destination_key(payload.destination)
    seen: dict[str, AttractionDetails | None] = {}
    photo_outcomes: Counter[str] = Counter()
    photo_failures: dict[str, Counter[str]] = {}
    photo_shortcuts: Counter[str] = Counter()
    photo_metadata: Counter[str] = Counter()
    photo_started = monotonic()
    rate_outcomes: Counter[str] = Counter()

    def lookup_rates(base: str, currencies: set[str]):
        if sources is None:
            rate_outcomes[skipped or "lookups_disabled"] += len(currencies)
            return {}
        result = sources.rates(base, currencies)
        rate_outcomes.update(sources.rate_outcomes.values())
        return result

    def decorate(activity: Activity) -> Activity:
        if activity.category != "attraction":
            return activity
        name = wikimedia_name(activity.title)
        if not name:
            return activity
        if name not in seen and len(seen) < MAX_UNIQUE:
            previous = activity.attraction
            matched = None
            if include_photos and (previous is None or previous.photo is None):
                if sources is None:
                    if skipped:
                        photo_outcomes[skipped] += 1
                elif not sources.wikimedia_contact:
                    photo_outcomes["wikimedia_contact_missing"] += 1
                else:
                    previous_calls = len(sources.photo_timings)
                    previous_requests = sources.requests
                    matched = cached(("photo", place_key, name),
                                     lambda: sources.photo(payload.destination, activity.title),
                                     store=lambda result: result is not None and result[1] is not None)
                    if sources.requests != previous_requests or len(sources.photo_timings) != previous_calls:
                        photo_shortcuts[sources.shortcut_decision] += 1
                    if matched and matched[1]:
                        photo_outcomes["photo_available"] += 1
                    else:
                        photo_outcomes[sources.photo_status] += 1
                        photo_failures.setdefault(sources.photo_stage, Counter())[sources.photo_status] += 1
                        photo_metadata.update(sources.metadata_rejections)
            existing = (previous.identity, previous.photo, previous.admission.source_url) if previous else (name, None, None)
            identity, photo, website = matched or existing
            admission = official_admission(payload.destination, activity.title, today)
            if admission.status != "unknown":
                admission = convert_admission(
                    admission, payload.currency, payload.travelers, today,
                    lookup_rates,
                )
                if (previous and previous.admission.original_amount == admission.original_amount
                        and previous.admission.original_currency == admission.original_currency):
                    old = previous.admission
                    preserved = {}
                    if (admission.usd_rate is None and old.usd_rate and old.usd_rate.rate_date
                            and today - MAX_RATE_AGE <= old.usd_rate.rate_date <= today):
                        preserved.update(usd_rate=old.usd_rate, usd_per_person=old.usd_per_person,
                                         usd_group_total=converted_amount(admission.original_amount, old.usd_rate.rate,
                                                                         payload.travelers))
                    if (admission.budget_rate is None and old.budget_rate is not None
                            and old.budget_rate.currency == payload.currency and old.budget_rate.rate_date
                            and today - MAX_RATE_AGE <= old.budget_rate.rate_date <= today):
                        preserved["budget_rate"] = old.budget_rate
                    admission = admission.model_copy(update=preserved)
            if admission.source_url is None and website:
                admission = admission.model_copy(update={"source_url": website})
            details = None
            if photo is not None or admission.source_url is not None:
                details = AttractionDetails(identity=identity, photo=photo, admission=admission, seal="0" * 64)
                details = details.model_copy(update={"seal": signature(details, payload.destination, activity.title, secret)})
            seen[name] = details
        return activity.model_copy(update={"attraction": seen.get(name, activity.attraction)})

    result = itinerary.model_copy(update={"days": [
        day.model_copy(update={period: [decorate(activity) for activity in getattr(day, period)] for period in PERIODS})
        for day in itinerary.days
    ]})
    if photo_outcomes and set(photo_outcomes) != {"photo_available"}:
        logger.warning("Attraction photo lookup outcomes: %s", dict(photo_outcomes))
    if sources and (sources.photo_timings or photo_failures):
        log = logger.warning if photo_failures else logger.info
        log("Attraction photo stages: failures=%s shortcuts=%s metadata=%s timings=%s requests=%d preview_elapsed_ms=%d",
            {stage: dict(counts) for stage, counts in photo_failures.items()}, dict(photo_shortcuts), dict(photo_metadata),
            sources.photo_timings, sources.requests, round((monotonic() - photo_started) * 1000))
    if rate_outcomes:
        logger.warning("Attraction currency lookup outcomes: %s", dict(rate_outcomes))
    return result


def attraction_preview(payload: TripCreate, secret: str, account_id: UUID, enabled: bool, contact: str | None,
                       *, include_photos: bool = True) -> Itinerary:
    slot = lookup_slot if include_photos else rate_slot
    kind = "preview" if include_photos else "rates"
    if not enabled:
        return enrich_trip(payload, secret, None, skipped="lookups_disabled", include_photos=include_photos)
    if not slot.acquire(blocking=False):
        return enrich_trip(payload, secret, None, skipped="lookup_busy", include_photos=include_photos)
    try:
        if not allow_lookup(account_id, kind):
            return enrich_trip(payload, secret, None, skipped="lookup_throttled", include_photos=include_photos)
        user_agent = f"{USER_AGENT} ({contact})" if contact else USER_AGENT
        with httpx2.Client(headers={"User-Agent": user_agent, "Accept": "application/json"}, trust_env=False,
                           follow_redirects=False, timeout=2.0) as client:
            return enrich_trip(payload, secret, AttractionSources(client, contact), include_photos=include_photos)
    finally:
        slot.release()


def lookup_photo(destination: str, title: str, account_id: UUID, enabled: bool,
                 contact: str | None, *, lookup_id: str | None = None,
                 request_limit: int = MAX_REQUESTS) -> tuple[AttractionPhoto | None, str | None]:
    result = lookup_photo_result(destination, title, account_id, enabled, contact,
                                 lookup_id=lookup_id, request_limit=request_limit)
    return result.photo, result.website


def lookup_photo_result(destination: str, title: str, account_id: UUID, enabled: bool,
                 contact: str | None, *, lookup_id: str | None = None,
                 request_limit: int = MAX_REQUESTS, exclude_url: str | None = None) -> PhotoDelivery:
    if not enabled or not contact:
        if lookup_id:
            logger.warning("Photo lookup id=%s outcome=disabled_or_unconfigured requests=0", lookup_id)
        return PhotoDelivery(outcome="disabled")
    cache_key = ("photo", destination_key(destination), wikimedia_name(title))
    _, hit = read_cache(cache_key)
    if hit and hit[1] is not None and hit[1].url != exclude_url:
        if lookup_id:
            logger.warning("Photo lookup id=%s outcome=photo_available cache=hit requests=0", lookup_id)
        return PhotoDelivery(hit[1], hit[2], "available")
    key = (*cache_key, request_limit, exclude_url)
    with request_lock:
        active = photo_requests.get(key)
        owner = active is None
        if owner:
            if len(photo_requests) >= 32:
                return PhotoDelivery(outcome="busy", retry_after=ceil(PHOTO_WINDOW_SECONDS))
            active = photo_requests[key] = Future()
    if not owner:
        try:
            if lookup_id:
                logger.warning("Photo lookup id=%s cache=in_flight requests=0", lookup_id)
            return active.result(timeout=PHOTO_WINDOW_SECONDS)
        except TimeoutError:
            return PhotoDelivery(outcome="busy", retry_after=ceil(PHOTO_WINDOW_SECONDS))
    try:
        result = fetch_visible_photo(destination, title, account_id, contact, lookup_id=lookup_id,
                                     request_limit=request_limit, exclude_url=exclude_url)
        active.set_result(result)
        return result
    except Exception as error:
        active.set_exception(error)
        raise
    finally:
        with request_lock:
            photo_requests.pop(key, None)


def fetch_visible_photo(destination: str, title: str, account_id: UUID,
                        contact: str, *, lookup_id: str | None = None,
                        request_limit: int = MAX_REQUESTS, exclude_url: str | None = None) -> PhotoDelivery:
    if not lookup_slot.acquire(blocking=False):
        if lookup_id:
            logger.warning("Photo lookup id=%s outcome=busy requests=0", lookup_id)
        return PhotoDelivery(outcome="busy", retry_after=ceil(PHOTO_WINDOW_SECONDS))
    try:
        if not allow_lookup(account_id, "photo", interval=0.25):
            if lookup_id:
                logger.warning("Photo lookup id=%s outcome=throttled requests=0", lookup_id)
            return PhotoDelivery(outcome="throttled", retry_after=1)
        with httpx2.Client(headers={"User-Agent": f"{USER_AGENT} ({contact})", "Accept": "application/json"},
                           trust_env=False, follow_redirects=False, timeout=2.0) as client:
            sources = AttractionSources(client, contact, request_limit=request_limit, destination_first=True)
            if exclude_url is None:
                result = cached(("photo", destination_key(destination), wikimedia_name(title)),
                                lambda: sources.photo(destination, title),
                                store=lambda match: match is not None and match[1] is not None)
            else:
                result = sources.photo(destination, title, exclude_url=exclude_url)
            if sources.photo_timings:
                log = logger.info if result and result[1] else logger.warning
                log("Attraction photo stages: stage=%s outcome=%s shortcut=%s metadata=%s timings=%s requests=%d",
                    sources.photo_stage, sources.photo_status, sources.shortcut_decision, sources.metadata_rejections,
                    sources.photo_timings, sources.requests)
            if lookup_id:
                outcome = "photo_available" if result and result[1] else sources.photo_status
                logger.warning("Photo lookup id=%s stage=%s outcome=%s counters=%s depth=%d timings=%s requests=%d limit=%d",
                            lookup_id, sources.photo_stage, outcome, dict(sources.diagnostics),
                            sources.traversal_depth, sources.photo_timings, sources.requests, sources.request_limit)
            photo, website = (result[1], result[2]) if result else (None, None)
            if photo:
                return PhotoDelivery(photo, website, "available")
            if (sources.photo_status in {"source_backoff", "source_http_429", "source_http_503"}
                    or sources.diagnostics["mediawiki_error_maxlag"] or sources.diagnostics["mediawiki_error_ratelimited"]):
                delay = max(1, ceil(max(tuple(retry_after.values()), default=monotonic()) - monotonic()))
                return PhotoDelivery(website=website, outcome="upstream_backoff", retry_after=delay)
            return PhotoDelivery(website=website)
    finally:
        lookup_slot.release()
