from calendar import monthrange
from collections import Counter, OrderedDict
from concurrent.futures import Future
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from html.parser import HTMLParser
import json
import re
from threading import Lock
from time import monotonic, sleep
from typing import Callable, TypeVar
from urllib.parse import urlsplit
from unicodedata import category, name as unicode_name, normalize

import httpx2
from pydantic import ValidationError

from app.schemas.attractions import AttractionPhoto, ExchangeRate, safe_https
from app.services.admission import MAX_RATE_AGE, normalized, official_admission, reference_rates, utc_date

WIKIDATA = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
WIKIPEDIA = "https://en.wikipedia.org/w/api.php"
# Language hints are optional; unknown destinations still use normal discovery.
COUNTRY_LANGUAGES = {
    "japan": ("ja",), "jp": ("ja",), "\u65e5\u672c": ("ja",),
    "china": ("zh",), "cn": ("zh",), "taiwan": ("zh",), "tw": ("zh",),
    "south korea": ("ko",), "kr": ("ko",), "france": ("fr",), "fr": ("fr",),
    "spain": ("es",), "es": ("es",), "germany": ("de",), "de": ("de",),
    "italy": ("it",), "it": ("it",), "portugal": ("pt",), "pt": ("pt",),
    "brazil": ("pt",), "br": ("pt",), "india": ("hi",), "in": ("hi",),
    "united arab emirates": ("ar",), "uae": ("ar",), "ae": ("ar",),
    "greece": ("el",), "gr": ("el",), "russia": ("ru",), "ru": ("ru",),
}
WIKIPEDIA_ENDPOINTS = {"en": WIKIPEDIA, **{
    language: f"https://{language}.wikipedia.org/w/api.php"
    for language in set().union(*map(set, COUNTRY_LANGUAGES.values()))
}}
SEARCH_LANGUAGES = {*WIKIPEDIA_ENDPOINTS, "mul"}

RATES = "https://api.frankfurter.dev/v2/rates"
USER_AGENT = "AI-Travel-Planner/1.0"
QID = re.compile(r"Q[1-9]\d{0,14}")
MAX_BYTES = 300_000
MAX_REQUESTS = 32
DIAGNOSTIC_PHOTO_REQUESTS = 12
PHOTO_WINDOW_SECONDS = 10.0
PHOTO_CONNECT_SECONDS = 2.0
PHOTO_READ_SECONDS = 3.5
RATE_WINDOW_SECONDS = 2.0
ENTITY_BATCH = 8
MAX_GEOGRAPHIC_ENTITIES = 64
MAX_GEOGRAPHIC_DEPTH = 4
MAX_ARTICLE_REQUESTS = 10
MAX_SHARED_DESTINATION_REQUESTS = 5
ARTICLE_REJECTION_REASONS = frozenset({
    "missing_page", "invalid_page", "title_mismatch", "disambiguation",
    "missing_or_invalid_entity_id", "unexpected_page_count",
})
MAX_ARTICLE_PARENTS = 8
# Wikidata types for people and Wikimedia organizational pages.
NON_ATTRACTION_TYPES = frozenset({"Q5", "Q4167410", "Q13406463", "Q4167836"})
# ECB reference currencies used by the supported trip currencies and admission catalog.
ECB_CURRENCIES = frozenset("AUD CAD CHF CNY EUR GBP INR JPY NZD SGD USD".split())
RATE_REFRESH_SECONDS = 3600
RATE_FAILURE_COOLDOWN = 120
# Wikidata classes for settlements, administrative areas, regions, islands and archipelagos.
SETTLEMENT_TYPES = frozenset({"Q486972", "Q515", "Q3957", "Q532", "Q5119", "Q1549591"})
DESTINATION_TYPES = SETTLEMENT_TYPES | {"Q56061", "Q82794", "Q23442", "Q33837", "Q6256"}
GEOGRAPHIC_RELATIONS = ("P131", "P17")
ATTRACTION_DESCRIPTORS = frozenset({"temple", "museum", "palace", "cathedral", "castle", "national garden"})
GREGORIAN_CALENDARS = {"http://www.wikidata.org/entity/Q1985727", "https://www.wikidata.org/entity/Q1985727"}
WIKIDATA_START = re.compile(r"\+(\d{4,16})-(\d{2})-(\d{2})T00:00:00Z", re.ASCII)
ACTIVITY_PREFIX = re.compile(r"^(?:visit|explore|tour|discover)\s+(?:the\s+)?", re.IGNORECASE)
GENERIC_ATTRACTIONS = {
    "explore a local neighborhood", "visit a local attraction", "explore a museum",
    "walk around the city", "visit a public park",
}
T = TypeVar("T")
cache_lock = Lock()
cache: OrderedDict[tuple, tuple[float, object]] = OrderedDict()
retry_after: dict[str, float] = {}
destination_pending: dict[tuple, Future] = {}
GEOGRAPHIC_PROPERTIES = ("P31", "P131", "P17", "P276")
CACHED_PROPERTIES = (*GEOGRAPHIC_PROPERTIES, "P18", "P856", "P279", "P297", "P298")


def cached(key: tuple, fetch: Callable[[], T], *, store: Callable[[T], bool] = lambda _: True,
           ttl: Callable[[T], float] = lambda result: 12 * 3600 if result else 120) -> T:
    with cache_lock:
        entry = cache.get(key)
        if entry and entry[0] > monotonic():
            cache.move_to_end(key)
            return entry[1]
    result = fetch()
    if not store(result):
        return result
    remember(key, result, ttl(result))
    return result


def remember(key: tuple, value: object, ttl: float) -> None:
    with cache_lock:
        cache[key] = (monotonic() + ttl, value)
        cache.move_to_end(key)
        if len(cache) > 512:
            cache.popitem(last=False)


def read_cache(key: tuple) -> tuple[str, object]:
    with cache_lock:
        entry = cache.get(key)
        if entry is None:
            return "miss", None
        if entry[0] <= monotonic():
            cache.pop(key)
            return "expired", None
        cache.move_to_end(key)
        return "hit", entry[1]


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


class PhotoSourceError(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def attribution(value: object) -> str:
    if not isinstance(value, str) or len(value) > 4000:
        return ""
    parser = PlainText()
    parser.feed(value)
    return " ".join(" ".join(parser.parts).split())[:300]


def claim_entity_id(statement: dict) -> str | None:
    snak = statement.get("mainsnak")
    datavalue = snak.get("datavalue") if isinstance(snak, dict) else None
    value = datavalue.get("value") if isinstance(datavalue, dict) else None
    if not isinstance(value, dict) or value.get("entity-type", "item") != "item":
        return None
    if isinstance(value.get("id"), str):
        return value["id"]
    numeric = value.get("numeric-id")
    if type(numeric) is int and numeric > 0 and value.get("entity-type") == "item":
        return f"Q{numeric}"
    return None


def claims(entity: dict, prop: str) -> list:
    result = []
    for statement in entity.get("claims", {}).get(prop, [])[:12]:
        if statement.get("rank") == "deprecated":
            continue
        value = statement.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(value, dict):
            value = value.get("id")
        if isinstance(value, str):
            result.append(value)
    return result


def wikimedia_name(value: str, *, fold_latin_accents: bool = False) -> str:
    if fold_latin_accents:
        letters = []
        latin = False
        for char in normalize("NFD", value):
            if category(char).startswith("M"):
                if not latin:
                    letters.append(char)
            else:
                latin = unicode_name(char, "").startswith("LATIN ")
                letters.append(char)
        value = "".join(letters)
    return " ".join("".join(
        char if category(char)[0] in "LMN" else " " for char in normalize("NFC", value).casefold()
    ).split())


def attraction_name(value: str, city: str = "") -> str:
    # Apostrophes within a word do not delimit an identity token.
    fold = lambda text: wikimedia_name(re.sub(r"(?<=\w)['’](?=\w)", "", text), fold_latin_accents=True)
    if city:
        for separator in (",", " ("):
            base, found, qualifier = value.rpartition(separator)
            if found and (separator == "," or qualifier.endswith(")")) and fold(qualifier) == city:
                return fold(base)
        folded = fold(value)
        if folded.startswith(city + " "):
            return folded[len(city) + 1:]
    return fold(value)


def destination_key(destination: str) -> tuple[str, ...]:
    return tuple(wikimedia_name(part) for part in destination.split(","))


def related(entity: dict, properties: tuple[str, ...]) -> set[str]:
    identifiers = {value for prop in properties if prop not in {"P17", "P131", "P276"}
                   for value in claims(entity, prop) if QID.fullmatch(value)}
    if "P17" in properties:
        identifiers.update(country_evidence(entity, today=utc_date())[0])
    today = utc_date()
    # Several current location links can coexist across local and regional levels.
    for prop in {"P131", "P276"}.intersection(properties):
        for statement in entity.get("claims", {}).get(prop, [])[:12]:
            identifiers.update(country_evidence({"claims": {prop: [statement]}}, today=today, prop=prop)[0])
    return identifiers


def start_date_rejection(starts: object, today: date) -> str | None:
    if not isinstance(starts, list) or len(starts) != 1 or not isinstance(starts[0], dict):
        return "start_date_invalid"
    snak = starts[0]
    value_info = snak.get("datavalue")
    if snak.get("snaktype") != "value" or not isinstance(value_info, dict) or value_info.get("type") != "time":
        return "start_date_invalid"
    value = value_info.get("value")
    if not isinstance(value, dict):
        return "start_date_invalid"
    calendar = value.get("calendarmodel")
    if not isinstance(calendar, str) or calendar not in GREGORIAN_CALENDARS:
        return "start_calendar_unsupported"
    if any(type(value.get(key)) is not int or value[key] != 0 for key in ("before", "after", "timezone")):
        return "start_date_uncertain"
    precision = value.get("precision")
    if type(precision) is not int or precision not in (9, 10, 11):
        return "start_precision_unsupported"
    timestamp = value.get("time")
    match = WIKIDATA_START.fullmatch(timestamp) if isinstance(timestamp, str) else None
    if not match:
        return "start_date_invalid"
    year, month, day = map(int, match.groups())
    try:
        if not 1 <= year <= 9999 or not 0 <= month <= 12 or not 0 <= day <= 31:
            return "start_date_invalid"
        if day:
            date(year, month, day)
        # Verify that the entire stated day, month or year has passed in UTC.
        if precision == 9:
            first, last = date(year, 1, 1), date(year, 12, 31)
        elif precision == 10:
            first, last = date(year, month, 1), date(year, month, monthrange(year, month)[1])
        else:
            first = last = date(year, month, day)
    except ValueError:
        return "start_date_invalid"
    if first > today:
        return "start_date_future"
    if last >= today:
        return "start_date_not_elapsed"
    return None


def country_evidence(entity: dict, *, today: date | None = None, prop: str = "P17") -> tuple[set[str], dict[str, str]]:
    preferred: set[str] = set()
    normal: set[str] = set()
    rejected: dict[str, str] = {}
    for statement in entity.get("claims", {}).get(prop, [])[:12]:
        rank = statement.get("rank", "normal")
        value = statement.get("mainsnak", {}).get("datavalue", {}).get("value")
        identifier = value.get("id") if isinstance(value, dict) else None
        if not isinstance(identifier, str) or not QID.fullmatch(identifier):
            continue
        qualifiers = statement.get("qualifiers", {})
        reason = None
        if rank not in ("preferred", "normal"):
            reason = "country_rank_ineligible"
        elif not isinstance(qualifiers, dict):
            reason = "country_qualifiers_invalid"
        elif "P585" in qualifiers or (
            "P582" in qualifiers and (prop not in {"P131", "P276"} or today is None
                                      or start_date_rejection(qualifiers["P582"], today) != "start_date_future")
        ):
            reason = "country_ended_or_point_in_time"
        elif "P580" in qualifiers:
            reason = (start_date_rejection(qualifiers["P580"], today)
                      if today is not None and (rank == "preferred" or prop in {"P131", "P276"})
                      else "country_start_not_eligible")
        if reason:
            rejected[identifier] = reason
        else:
            (preferred if rank == "preferred" else normal).add(identifier)
    return preferred or normal, rejected


def current_place_types(statements: list) -> set[str]:
    # Different current place types can coexist even when one has preferred rank.
    today = utc_date()
    return set().union(*(country_evidence({"claims": {"P31": [statement]}}, today=today, prop="P31")[0]
                         for statement in statements[:12]))


def place_names(entity: dict) -> set[str]:
    label = entity.get("labels", {}).get("en", {}).get("value", "")
    aliases = entity.get("aliases", {}).get("en", [])
    return {wikimedia_name(value) for value in [
        label, *(alias["value"] for alias in aliases), *claims(entity, "P297"), *claims(entity, "P298"),
    ] if value}


def country_place_names(entity: dict) -> set[str]:
    names = place_names(entity)
    # Keep explicitly published initialisms comparable across punctuation.
    return names | {name.replace(" ", "") for name in names if re.fullmatch(r"(?:[a-z] ){2,4}[a-z]", name)}


def canonical_photo_license(label: str, url: object) -> str:
    if not isinstance(url, str) or not url:
        raise PhotoSourceError("license_url:missing")
    normalized_url = "https:" + url if url.startswith("//") else url
    if normalized_url.startswith("http://"):
        normalized_url = "https://" + normalized_url.removeprefix("http://")
    try:
        parsed = urlsplit(safe_https(normalized_url, {"creativecommons.org", "www.creativecommons.org"}))
    except ValueError:
        raise PhotoSourceError("license_url:unsafe") from None
    if parsed.query or parsed.fragment:
        raise PhotoSourceError("license_url:unrecognized")
    suffix = r"(?:/(?:legalcode|deed(?:\.[A-Za-z-]{2,15})?))?/?"
    path = re.fullmatch(r"/licenses/(by|by-sa)/(1\.0|2\.0|2\.5|3\.0|4\.0)" + suffix, parsed.path)
    if path:
        kind, version = path.groups()
        correct = re.fullmatch(r"cc (by|by-sa)(?: (\d+\.\d+))?", label.casefold())
        if not correct or correct[1] != kind or (correct[2] and correct[2] != version):
            raise PhotoSourceError("license:conflicting")
        return f"https://creativecommons.org/licenses/{kind}/{version}/"
    if re.fullmatch(r"/publicdomain/zero/1\.0" + suffix, parsed.path):
        if label.casefold() not in {"cc0", "cc0 1.0"}:
            raise PhotoSourceError("license:conflicting")
        return "https://creativecommons.org/publicdomain/zero/1.0/"
    raise PhotoSourceError("license_url:unrecognized")


@dataclass
class VerifiedDestination:
    identifier: str
    country: set[str]
    # Parent scopes provide context only. They never substitute for the requested locality.
    parents: frozenset[str] = frozenset()
    types: frozenset[str] = frozenset()
    requested_scope: tuple[str, ...] = ()


class GeographicOutcome(Enum):
    MATCH = "match"
    CONTRADICTION = "contradiction"
    INSUFFICIENT = "insufficient"


@dataclass
class ArticleGeography:
    key: tuple[str, ...]
    qualifier: str
    target: str | None
    country: set[str]
    namesakes: set[str] | None = None
    country_matches: dict[str, bool] = field(default_factory=dict)
    parent_decisions: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    terminal_countries: dict[str, set[str]] = field(default_factory=dict)


class AttractionSources:
    def __init__(self, client: httpx2.Client, wikimedia_contact: str | None = None, *,
                 request_limit: int = MAX_REQUESTS, destination_first: bool = False):
        if type(request_limit) is not int or request_limit not in (DIAGNOSTIC_PHOTO_REQUESTS, MAX_REQUESTS):
            raise ValueError("Invalid photo request limit")
        self.client = client
        self.wikimedia_contact = wikimedia_contact
        self.request_limit = request_limit
        self.destination_first = destination_first
        self.requests = 0
        self.deadline = monotonic() + PHOTO_WINDOW_SECONDS
        self.last_mediawiki_request = 0.0
        self.failure = "source_unavailable"
        self.photo_status = "photo_unavailable"
        self.photo_stage = "destination_search"
        self.metadata_rejections: tuple[str, ...] = ()
        self.shortcut_decision = "not_reached"
        self.photo_timings: dict[str, dict[str, int]] = {}
        self.rate_outcomes: dict[str, str] = {}
        self.rate_requests = 0
        self.rate_deadline: float | None = None
        self.diagnostics: Counter[str] = Counter()
        self.traversal_depth = 0
        self.destination_country: set[str] = set()
        self.destination_context: VerifiedDestination | None = None
        self.destination_context_key: tuple[str, ...] | None = None
        self.destination_failure: PhotoSourceError | None = None
        self.destination_languages: tuple[str, ...] = ()
        self.article_title_only: set[str] = set()
        self.article_exact_titles: set[str] = set()
        self.article_incompatible_ids: set[str] = set()
        self.article_request_ceiling: int | None = None
        self.shared_destination_ceiling: int | None = None
        self.reserve_commons = False
        self.search_cache: dict[tuple[str, str, str, str], list[str]] = {}
        self.descriptor_matches: dict[tuple[str, str], tuple[str, ...]] = {}
        self.entity_cache: dict[tuple[str, bool], dict] = {}
        self.projected_entities: dict[tuple[str, bool, str], dict] = {}

    @property
    def available(self) -> bool:
        return self.requests < self.request_limit and monotonic() < self.deadline

    @property
    def request_limit_code(self) -> str:
        return "diagnostic_request_limit" if self.request_limit == DIAGNOSTIC_PHOTO_REQUESTS else "photo_request_limit"

    def get(self, endpoint: str, params: dict) -> object:
        if endpoint == RATES:
            return self.fetch_json(endpoint, params)
        start = monotonic()
        requests_before = self.requests
        stage = self.photo_stage
        try:
            return self.fetch_json(endpoint, params)
        finally:
            timing = self.photo_timings.setdefault(stage, {"calls": 0, "blocked": 0, "total_ms": 0, "max_ms": 0})
            if self.requests == requests_before:
                timing["blocked"] += 1
            else:
                elapsed_ms = round((monotonic() - start) * 1000)
                timing["calls"] += 1
                timing["total_ms"] += elapsed_ms
                timing["max_ms"] = max(timing["max_ms"], elapsed_ms)

    def fetch_json(self, endpoint: str, params: dict) -> object:
        self.failure = "source_unavailable"
        if endpoint not in {WIKIDATA, COMMONS, RATES, *WIKIPEDIA_ENDPOINTS.values()}:
            return None
        if endpoint != RATES:
            if self.requests >= self.request_limit:
                if endpoint == COMMONS:
                    self.diagnostics["commons_reservation_exhausted"] += 1
                self.failure = self.request_limit_code
                return None
            if self.reserve_commons and self.requests >= self.request_limit - 1:
                self.diagnostics["commons_reservation_blocked"] += 1
                self.failure = "commons_capacity_reserved"
                return None
            if self.shared_destination_ceiling is not None and self.requests >= self.shared_destination_ceiling:
                self.failure = "shared_destination_request_limit"
                return None
            if self.article_request_ceiling is not None and self.requests >= self.article_request_ceiling:
                self.failure = "article_request_limit"
                return None
        if endpoint == RATES and self.rate_deadline is None:
            self.rate_deadline = monotonic() + RATE_WINDOW_SECONDS
        deadline = self.rate_deadline if endpoint == RATES else self.deadline
        if monotonic() >= deadline:
            self.failure = "lookup_budget_exhausted" if endpoint == RATES else "preview_deadline"
            return None
        if endpoint == RATES and self.rate_requests >= 2:
            self.failure = "lookup_budget_exhausted"
            return None
        if retry_after.get(endpoint, 0) > monotonic():
            self.failure = "source_backoff"
            return None
        if endpoint != RATES:
            delay = self.last_mediawiki_request + 0.2 - monotonic()
            if delay >= deadline - monotonic():
                self.failure = "preview_deadline"
                return None
            if delay > 0:
                sleep(delay)
            self.last_mediawiki_request = monotonic()
            if monotonic() >= deadline:
                self.failure = "preview_deadline"
                return None
        if endpoint == RATES:
            self.rate_requests += 1
        else:
            self.requests += 1
            if endpoint == COMMONS:
                self.diagnostics["commons_transport_attempts"] += 1
        try:
            remaining = max(0.001, deadline - monotonic())
            timeout = httpx2.Timeout(min(2.0, remaining))
            if endpoint != RATES:
                timeout = httpx2.Timeout(min(PHOTO_CONNECT_SECONDS, remaining),
                                         read=min(PHOTO_READ_SECONDS, remaining))
            with self.client.stream("GET", endpoint, params=params, follow_redirects=False, timeout=timeout) as response:
                if monotonic() >= deadline:
                    self.failure = "network_timeout" if endpoint == RATES else "preview_deadline"
                    return None
                if response.status_code in (429, 503):
                    delay_header = response.headers.get("Retry-After", "")
                    seconds = min(300, max(5, int(delay_header))) if delay_header.isascii() and delay_header.isdigit() and len(delay_header) < 8 else 60
                    retry_after[endpoint] = monotonic() + seconds
                if response.status_code != 200 or "application/json" not in response.headers.get("content-type", "").lower():
                    self.failure = f"source_http_{response.status_code}" if response.status_code != 200 else "source_invalid_response"
                    return None
                data = bytearray()
                for chunk in response.iter_bytes():
                    if monotonic() >= deadline:
                        self.failure = "network_timeout" if endpoint == RATES else "preview_deadline"
                        return None
                    if len(data) + len(chunk) > MAX_BYTES:
                        self.failure = "source_response_limit"
                        return None
                    data.extend(chunk)
                payload = json.loads(data, parse_float=Decimal)
                error = payload.get("error") if isinstance(payload, dict) else None
                if endpoint != RATES and isinstance(error, dict) and error.get("code") in ("maxlag", "ratelimited"):
                    delay_header = response.headers.get("Retry-After", "")
                    seconds = int(delay_header) if delay_header.isascii() and delay_header.isdigit() and len(delay_header) < 8 else 60
                    retry_after[endpoint] = max(retry_after.get(endpoint, 0), monotonic() + max(5, seconds))
                return payload
        except httpx2.TimeoutException as error:
            if endpoint == RATES:
                self.failure = "network_timeout"
            elif monotonic() >= deadline:
                self.failure = "preview_deadline"
            else:
                self.failure = {
                    httpx2.ConnectTimeout: "connect_timeout", httpx2.ReadTimeout: "read_timeout",
                    httpx2.WriteTimeout: "write_timeout", httpx2.PoolTimeout: "pool_timeout",
                }.get(type(error), "network_timeout")
            return None
        except httpx2.HTTPError:
            self.failure = "network_error"
            return None
        except (UnicodeError, ValueError, RecursionError):
            self.failure = "source_invalid_response"
            return None

    def mediawiki(self, endpoint: str, **params) -> dict:
        if not self.wikimedia_contact:
            raise PhotoSourceError("wikimedia_contact_missing")
        data = self.get(endpoint, {"format": "json", "maxlag": 5, **params})
        if not isinstance(data, dict):
            raise PhotoSourceError(self.failure)
        if "error" in data:
            error = data["error"]
            code = error.get("code") if isinstance(error, dict) else None
            category = {
                "badvalue": "query", "invalidparammix": "query",
                "badlanguage": "language", "unknown_language": "language",
                "maxlag": "maxlag", "ratelimited": "ratelimited",
            }.get(code, "other") if isinstance(code, str) else "other"
            self.diagnostics["mediawiki_error_" + category] += 1
            raise PhotoSourceError("mediawiki_search_parameter" if (
                category in {"query", "language"} and params.get("action") == "wbsearchentities"
            ) else "mediawiki_api_error")
        return data

    def search(self, name: str, language: str = "en", *, city: str = "") -> list[str]:
        name = normalize("NFC", name)
        key = (language, attraction_name(name, city) if city else wikimedia_name(name, fold_latin_accents=True), city, wikimedia_name(name))
        if key in self.search_cache:
            return self.search_cache[key]
        self.diagnostics["search_language_" + (language if language in SEARCH_LANGUAGES else "other")] += 1
        data = self.mediawiki(WIKIDATA, action="wbsearchentities", search=name, language=language, limit=8)
        exact = []
        exact_labels = set()
        exact_aliases = set()
        descriptors = []
        for row in data.get("search", [])[:8]:
            entity_id = row.get("id")
            if not isinstance(entity_id, str) or not QID.fullmatch(entity_id):
                continue
            label = row.get("label", "")
            matched_name = row.get("match", {})
            match = matched_name.get("text", "")
            label_key = (attraction_name(label, city) if city else wikimedia_name(label, fold_latin_accents=True)) if isinstance(label, str) else ""
            match_key = (attraction_name(match, city) if city else wikimedia_name(match, fold_latin_accents=True)) if isinstance(match, str) else ""
            if label_key == key[1]:
                exact_labels.add(entity_id)
            if label_key and match_key == key[1] and matched_name.get("type") == "alias":
                exact_aliases.add(entity_id)
            if key[1] in (label_key, match_key):
                exact.append(entity_id)
            elif label_key.removeprefix(key[1] + " ") in ATTRACTION_DESCRIPTORS and label_key.startswith(key[1] + " "):
                descriptors.append(entity_id)
        self.search_cache[key] = list(dict.fromkeys(exact))
        if len(self.search_cache[key]) == 1 and self.search_cache[key][0] in exact_aliases - exact_labels and descriptors:
            self.descriptor_matches[wikimedia_name(name, fold_latin_accents=True), self.search_cache[key][0]] = tuple(dict.fromkeys(descriptors))
        return self.search_cache[key]

    def attraction_candidates(self, title: str) -> list[str]:
        if normalized(title) in GENERIC_ATTRACTIONS:
            return []
        scope = self.destination_context
        city = attraction_name(scope.requested_scope[0]) if scope and scope.requested_scope else ""
        def discover(value, language="en"):
            return self.search(value, language, city=city) if city else self.search(value, language)

        identifiers = discover(title)
        if identifiers:
            return identifiers
        alternate = ACTIVITY_PREFIX.sub("", title).strip() or title
        if alternate != title:
            identifiers = discover(alternate)
            if identifiers:
                return identifiers
        language = next((tag for pattern, tag in (
            (r"[\u3040-\u30ff]", "ja"), (r"[\u3400-\u9fff]", "zh"),
            (r"[\u0600-\u06ff]", "ar"), (r"[\u0400-\u04ff]", "ru"),
        ) if re.search(pattern, alternate)), "mul")
        return discover(alternate, next(iter(self.destination_languages), language))

    def destination_candidates(self, name: str) -> list[str]:
        return cached(("destination_names", wikimedia_name(name)), lambda: self.search(name))

    def required_properties(self) -> tuple[str, ...]:
        return {
            "attraction_entities": ("P131", "P276", "P17", "P18", "P856"),
            "destination_types": ("P279",),
            "attraction_geography": ("P131", "P276"),
        }.get(self.photo_stage, ("P31", "P131", "P17"))

    def geographic_fact(self, identifier: str, prop: str) -> object:
        state, value = read_cache(("geographic_fact", identifier, prop))
        self.diagnostics["facts_" + state] += 1
        return value

    def entities(self, identifiers: list[str], *, with_names: bool = False) -> dict:
        ids = list(dict.fromkeys(value for value in identifiers if QID.fullmatch(value)))
        missing = []
        missing_names = []
        for identifier in ids:
            key = (identifier, with_names, self.photo_stage)
            if ((identifier, with_names) in self.entity_cache or (identifier, True) in self.entity_cache
                    or key in self.projected_entities):
                self.diagnostics["entity_local_hit"] += 1
                continue
            properties = self.required_properties()
            known = {prop: self.geographic_fact(identifier, prop) for prop in properties}
            names = self.geographic_fact(identifier, "names") if with_names else {}
            if with_names and known.get("P31") is not None and "Q6256" in related({"claims": known}, ("P31",)):
                known.update({prop: self.geographic_fact(identifier, prop) for prop in ("P297", "P298")})
            oversized = read_cache(("oversized_entity", identifier))[0] == "hit"
            if names is not None and all(value is not None for value in known.values()):
                self.projected_entities[key] = {**names, "claims": known}
            elif with_names and names is None and all(value is not None for value in known.values()):
                missing_names.append(identifier)
            elif oversized or any(value is not None for value in known.values()) or (with_names and names is not None):
                self.load_projection(identifier, with_names)
            else:
                missing.append(identifier)
        for offset in range(0, len(missing_names), ENTITY_BATCH):
            self.fetch_names(missing_names[offset:offset + ENTITY_BATCH])
        for identifier in missing_names:
            self.load_projection(identifier, with_names)
        for offset in range(0, len(missing), ENTITY_BATCH):
            self.fetch_entities(missing[offset:offset + ENTITY_BATCH], with_names)
        return {value: self.entity_cache.get((value, True),
                                             self.projected_entities.get((value, with_names, self.photo_stage),
                                                                         self.entity_cache.get((value, False), {})))
                for value in ids}

    def fetch_entities(self, ids: list[str], with_names: bool) -> None:
        self.diagnostics[f"entity_batch_{len(ids)}"] += 1
        try:
            result = self.mediawiki(WIKIDATA, action="wbgetentities", ids="|".join(ids),
                                    props="claims|labels|aliases" if with_names else "claims",
                                    languages="en").get("entities", {})
        except PhotoSourceError as error:
            if error.reason != "source_response_limit" or not self.available:
                raise
            if len(ids) == 1:
                identifier = ids[0]
                remember(("oversized_entity", identifier), True, 3600)
                self.load_projection(identifier, with_names)
                return
            midpoint = len(ids) // 2
            self.fetch_entities(ids[:midpoint], with_names)
            self.fetch_entities(ids[midpoint:], with_names)
            return
        for identifier in ids:
            entity = result.get(identifier, {})
            self.entity_cache[identifier, with_names] = entity
            statements = entity.get("claims")
            if isinstance(statements, dict):
                for prop in CACHED_PROPERTIES:
                    remember(("geographic_fact", identifier, prop), statements.get(prop, [])[:12], 3600)
            if with_names and entity and "missing" not in entity:
                remember(("geographic_fact", identifier, "names"),
                         {key: entity.get(key, {}) for key in ("labels", "aliases")}, 3600)

    def load_projection(self, identifier: str, with_names: bool) -> None:
        key = (identifier, with_names, self.photo_stage)
        names = self.geographic_fact(identifier, "names") if with_names else {}
        if names is None:
            self.fetch_names([identifier])
            names = self.geographic_fact(identifier, "names") or {}

        selected = {prop: self.load_property(identifier, prop) for prop in self.required_properties()}
        if with_names and "Q6256" in related({"claims": selected}, ("P31",)):
            selected.update({prop: self.load_property(identifier, prop) for prop in ("P297", "P298")})
        self.projected_entities[key] = {**names, "claims": selected}

    def fetch_names(self, identifiers: list[str]) -> None:
        self.diagnostics[f"label_batch_{len(identifiers)}"] += 1
        try:
            response = self.mediawiki(WIKIDATA, action="wbgetentities", ids="|".join(identifiers),
                                      props="labels|aliases", languages="en")
        except PhotoSourceError as error:
            if error.reason != "source_response_limit" or len(identifiers) == 1 or not self.available:
                raise
            midpoint = len(identifiers) // 2
            self.fetch_names(identifiers[:midpoint])
            self.fetch_names(identifiers[midpoint:])
            return
        entities = response.get("entities", {})
        for identifier in identifiers:
            entity = entities.get(identifier, {})
            if entity and "missing" not in entity:
                remember(("geographic_fact", identifier, "names"),
                         {key: entity.get(key, {}) for key in ("labels", "aliases")}, 3600)

    def load_property(self, identifier: str, prop: str) -> list:
        found = self.geographic_fact(identifier, prop)
        if found is not None:
            return found
        self.diagnostics["property_" + prop] += 1
        data = self.mediawiki(WIKIDATA, action="wbgetclaims", entity=identifier, property=prop)
        statements = data.get("claims", {}).get(prop, [])[:12]
        # Keep successful properties even if a later request in this projection fails.
        remember(("geographic_fact", identifier, prop), statements, 3600)
        return statements

    def geographic_paths(self, roots: dict, properties: tuple[str, ...], *, with_names: bool = False,
                         terminals: frozenset[str] = frozenset(), qualifiers: frozenset[str] = frozenset()):
        paths = {identifier: set() for identifier in roots}
        frontier = {identifier: related(entity, properties) for identifier, entity in roots.items()}
        known = dict(roots)
        for depth in range(MAX_GEOGRAPHIC_DEPTH):
            self.traversal_depth = max(self.traversal_depth, depth + 1)
            for identifier, parents in frontier.items():
                paths[identifier].update(parents - {identifier})
            pending = set().union(*(parents - terminals for identifier, parents in frontier.items()
                                    if not paths[identifier] & terminals))
            if with_names:
                pending |= set().union(*frontier.values())
            pending -= known.keys()
            if len(pending | known.keys()) > MAX_GEOGRAPHIC_ENTITIES:
                raise PhotoSourceError("geographic_entity_limit")
            if pending and (with_names or depth + 1 < MAX_GEOGRAPHIC_DEPTH):
                known.update(self.entities(sorted(pending), with_names=with_names))
            frontier = {
                identifier: set().union(*(related(known.get(parent, {}), properties) for parent in parents
                                          if not with_names or "Q6256" not in related(known.get(parent, {}), ("P31",))))
                - paths[identifier] - {identifier}
                for identifier, parents in frontier.items() if parents and not paths[identifier] & terminals
                and not (qualifiers and qualifiers <= set().union(*(
                    place_names(known.get(parent, {})) for parent in paths[identifier]
                )))
            }
            if not any(frontier.values()):
                break
        return paths, known

    def destination_entity(self, destination: str) -> str:
        name, *context = (part.strip() for part in destination.split(","))
        qualifiers = {wikimedia_name(part) for part in context if part}
        self.photo_stage = "destination_search"
        identifiers = self.destination_candidates(name) if name else []
        if not identifiers:
            raise PhotoSourceError("destination_not_matched")
        self.photo_stage = "destination_entities"
        entities = self.entities(identifiers, with_names=True)
        self.diagnostics["destination_candidates"] = len(identifiers)
        types = {identifier: related(entity, ("P31",)) for identifier, entity in entities.items()}
        # Geographic claims are cheap evidence for eliminating namesakes before any type lookup.
        places = {identifier: entity for identifier, entity in entities.items()
                  if types[identifier] & DESTINATION_TYPES or related(entity, GEOGRAPHIC_RELATIONS)}
        self.photo_stage = "destination_geography"
        if qualifiers or len(places) > 1:
            paths, geography = self.geographic_paths(places, GEOGRAPHIC_RELATIONS, with_names=True,
                                                      qualifiers=frozenset(qualifiers))
            if qualifiers:
                places = {
                    identifier: entity for identifier, entity in places.items()
                    if qualifiers <= set().union(*(place_names(geography.get(parent, {})) for parent in paths[identifier]))
                }
        else:
            paths = {identifier: set() for identifier in places}

        self.photo_stage = "destination_types"
        # Exact names plus matching geographic qualifiers already narrow the type check.
        # Inspect at most one superclass level, and only for relevant unclassified places.
        unknown = sorted(set().union(*(types[identifier] for identifier in places
                                      if not types[identifier] & DESTINATION_TYPES)))
        if len(unknown) > ENTITY_BATCH:
            raise PhotoSourceError("destination_type_uncertain")
        classes = self.entities(unknown)
        for identifier in places:
            types[identifier].update(set().union(*(related(classes.get(kind, {}), ("P279",))
                                                  for kind in types[identifier])))
        places = {identifier: entity for identifier, entity in places.items()
                  if types[identifier] & DESTINATION_TYPES}
        if not places:
            raise PhotoSourceError("destination_context_not_matched" if qualifiers else "destination_type_not_matched")

        # Prefer a settlement over an explicitly containing, same-name administrative area.
        containers = set().union(*(paths[identifier] for identifier in places if types[identifier] & SETTLEMENT_TYPES))
        places = {identifier: entity for identifier, entity in places.items()
                  if identifier not in containers or types[identifier] & SETTLEMENT_TYPES}
        if len(places) != 1:
            raise PhotoSourceError("ambiguous_destination" if places else "destination_context_not_matched")
        target, place = next(iter(places.items()))
        self.destination_country = ({target} if "Q6256" in types[target]
                                    else country_evidence(place, today=utc_date())[0])
        return target

    def photo(self, destination: str, title: str, *, exclude_url: str | None = None) -> tuple[str, AttractionPhoto | None, str | None] | None:
        self.photo_status = "photo_unavailable"
        self.photo_stage = "destination_search"
        self.metadata_rejections = ()
        self.shortcut_decision = "not_reached"
        result = None
        try:
            result = self.resolve_photo(destination, title, exclude_url=exclude_url) if exclude_url else self.resolve_photo(destination, title)
        except PhotoSourceError as error:
            self.photo_status = error.reason
        except (AttributeError, KeyError, TypeError, ValueError, IndexError):
            self.photo_status = "source_invalid_response"
        return result

    def shared_country_matches(
        self, attraction: dict, target: str, destination: dict, parents: dict, qualifiers: frozenset[str],
    ) -> bool:
        countries, _ = country_evidence(attraction)
        if len(countries) != 1:
            self.shortcut_decision = "attraction_country_ambiguous" if countries else "attraction_country_missing"
            return False
        country = next(iter(countries))
        destination_countries, rejected = country_evidence(destination, today=utc_date())
        if destination_countries != countries:
            self.shortcut_decision = ("destination_country_conflict" if country in destination_countries
                                      else rejected.get(country, "destination_country_mismatch"))
            return False
        # The same country must be asserted by a location that actually links the attraction to the target.
        anchors = [country_evidence(entity)[0] for identifier, entity in parents.items()
                   if identifier == target or target in related(entity, ("P131",))]
        if any(evidence and evidence != countries for evidence in anchors):
            self.shortcut_decision = "linking_country_conflict"
            return False
        if countries not in anchors:
            self.shortcut_decision = "linking_country_missing"
            return False
        self.shortcut_decision = "country_label_lookup"
        matched = qualifiers <= cached(("country_names", country), lambda: self.country_names(country), store=bool)
        self.shortcut_decision = "accepted" if matched else "country_qualifier_mismatch"
        return matched

    def country_names(self, identifier: str) -> set[str]:
        names = self.geographic_fact(identifier, "names")
        if names is None:
            self.fetch_names([identifier])
            names = self.geographic_fact(identifier, "names")
        return country_place_names(names or {})

    def linked_candidates(self, destination: str, attractions: dict) -> list[str]:
        name, *context = (part.strip() for part in destination.split(","))
        qualifiers = frozenset(wikimedia_name(part) for part in context if wikimedia_name(part))
        if not qualifiers:
            self.shortcut_decision = "destination_qualifier_missing"
            return []
        self.photo_stage = "destination_search"
        namesakes = set(self.destination_candidates(name))
        self.photo_stage = "linked_geography"
        # Try direct locations and one intervening district before expanding a destination search.
        locations = {identifier: related(entity, ("P131", "P276")) for identifier, entity in attractions.items()}
        direct = set().union(*locations.values())
        if len(direct) > ENTITY_BATCH:
            self.shortcut_decision = "direct_location_limit"
            return []
        parents = self.entities(sorted(direct))
        linked = {
            identifier: (values | set().union(*(related(parents.get(value, {}), ("P131",)) for value in values)))
            & namesakes for identifier, values in locations.items()
        }
        targets = set().union(*linked.values())
        if not targets or len(targets) > ENTITY_BATCH:
            self.shortcut_decision = "no_linked_destination" if not targets else "linked_destination_limit"
            return []
        # If any located attraction candidate needs deeper evidence, use the full ambiguity check.
        if any(not linked[identifier] for identifier in locations):
            self.shortcut_decision = "unresolved_attraction_location"
            return []
        targets = self.entities(sorted(targets))
        if any(not related(entity, ("P31",)) & DESTINATION_TYPES for entity in targets.values()):
            self.shortcut_decision = "linked_destination_type_unknown"
            return []
        if len(qualifiers) == len(attractions) == len(targets) == 1:
            identifier, attraction = next(iter(attractions.items()))
            target, entity = next(iter(targets.items()))
            if self.shared_country_matches(attraction, target, entity, parents, qualifiers):
                if len(namesakes) == 1:
                    self.remember_destination(destination_key(destination), target,
                                              country_evidence(entity, today=utc_date())[0])
                return [identifier]
            if self.shortcut_decision != "attraction_country_missing":
                return []
        else:
            self.shortcut_decision = "shortcut_requires_unique_qualified_match"
        direct_context = {target: related(entity, GEOGRAPHIC_RELATIONS) for target, entity in targets.items()}
        context_ids = set().union(*direct_context.values())
        if len(context_ids) > ENTITY_BATCH:
            return []
        geography = self.entities(sorted(context_ids), with_names=True)
        confirmed = {target for target, path in direct_context.items() if qualifiers <= set().union(*(
            place_names(geography.get(parent, {})) for parent in path
        ))}
        # With competing locations, the full resolver still checks qualifiers that may be on deeper parents.
        if len(targets) > 1 and len(confirmed) != len(targets):
            return []
        if len(confirmed) > 1:
            raise PhotoSourceError("ambiguous_destination")
        if len(namesakes) == len(confirmed) == 1:
            target = next(iter(confirmed))
            country = country_evidence(targets[target], today=utc_date())[0]
            if len(country) == 1:
                self.remember_destination(destination_key(destination), target, country)
        result = []
        for identifier, values in linked.items():
            country = country_evidence(attractions[identifier])[0]
            for target in values & confirmed:
                destination_country = country_evidence(targets[target], today=utc_date())[0]
                if len(country) == len(destination_country) == 1 and country.isdisjoint(destination_country):
                    continue
                result.append(identifier)
                break
        return result

    def article_candidate(self, title: str, destination: str, exact_ids: list[str]) -> list[str]:
        def folded(value: str) -> str:
            return wikimedia_name(value, fold_latin_accents=True)

        def article_title(value: str) -> str:
            name, separator, qualifier = value.rpartition(" (")
            if separator and qualifier.endswith(")") and folded(qualifier[:-1]) in {
                folded(destination), folded(destination.split(",", 1)[0]),
            }:
                return name
            return value

        self.photo_stage = "article_search"
        term = ACTIVITY_PREFIX.sub("", title).strip() or title
        # Strip query operators from user text and scope search to articles.
        city = destination.split(",", 1)[0]
        query = f'"{wikimedia_name(term)}" "{wikimedia_name(city)}"'
        language = "en" if exact_ids else next(iter(self.destination_languages), "en")
        self.diagnostics["article_language_" + language] += 1
        response = self.mediawiki(WIKIPEDIA_ENDPOINTS[language], action="query", generator="search", gsrsearch=query,
                                  gsrlimit=5, gsrnamespace=0, prop="pageprops",
                                  ppprop="wikibase_item|disambiguation", formatversion=2)
        named, aliases, search_only = set(), set(), set()
        for page in response.get("query", {}).get("pages", [])[:5]:
            properties = page.get("pageprops", {})
            identifier = properties.get("wikibase_item", "")
            if "disambiguation" in properties:
                if isinstance(identifier, str) and QID.fullmatch(identifier):
                    self.article_incompatible_ids.add(identifier)
                self.diagnostics["article_identity_disambiguation"] += 1
                continue
            name = page.get("title")
            if not isinstance(identifier, str) or not QID.fullmatch(identifier) or not isinstance(name, str):
                continue
            normalized_title = article_title(name)
            if self.destination_context:
                city_key = attraction_name(city)
                matches = attraction_name(normalized_title, city_key) == attraction_name(term, city_key)
            else:
                matches = folded(normalized_title) == folded(term)
            if matches:
                named.add(identifier)
            elif identifier in exact_ids:
                aliases.add(identifier)
            else:
                search_only.add(identifier)
        # Corroborate at most one otherwise unsupported localized article.
        if not (named or aliases) and language != "en" and len(search_only) == 1:
            identifier = next(iter(search_only))
            entity = self.mediawiki(WIKIDATA, action="wbgetentities", ids=identifier,
                                    props="labels|aliases", languages=f"en|{language}").get("entities", {}).get(identifier, {})
            if folded(term) in {folded(value) for value in self.identity_names(entity)}:
                aliases.add(identifier)
                self.diagnostics["article_localized_alias_verified"] += 1
        # Conflicting exact titles and independently supported aliases remain eligible.
        candidates = named | aliases
        self.article_exact_titles = named
        self.article_title_only = named - set(exact_ids)
        self.diagnostics["article_search_only"] += len(search_only - candidates)
        self.diagnostics["article_candidates"] = len(candidates)
        return sorted(candidates)

    def article_country(self, identifier: str) -> set[str]:
        return country_evidence({"claims": {"P17": self.load_property(identifier, "P17")}})[0]

    @staticmethod
    def identity_names(entity: dict) -> list[str]:
        aliases = (alias for group in entity.get("aliases", {}).values() for alias in group)
        labels = entity.get("labels", {}).values()
        return [item["value"] for item in (*labels, *aliases)
                if isinstance(item, dict) and isinstance(item.get("value"), str)]

    def remember_destination(self, key: tuple[str, ...], identifier: str, country: set[str]) -> None:
        remember(("destination", key), (identifier, tuple(country), None), 3600)
        self.destination_context = self.verified_scope(key, identifier, country)

    def verified_scope(self, key: tuple[str, ...], identifier: str, country: set[str]) -> VerifiedDestination:
        _, statements = read_cache(("geographic_fact", identifier, "P31"))
        types = current_place_types(statements or [])
        return VerifiedDestination(identifier, set(country), frozenset(self.cached_parents(identifier)),
                                   frozenset(types), key)

    def destination_article(self, title: str, language: str, *, stage: str = "shared_destination_article") -> str:
        self.photo_stage = stage
        data = self.mediawiki(WIKIPEDIA_ENDPOINTS[language], action="query", titles=title, redirects=1,
                              prop="pageprops", ppprop="wikibase_item|disambiguation", formatversion=2)
        query = data.get("query", {})
        pages = query.get("pages", [])
        if len(pages) != 1:
            raise PhotoSourceError("unexpected_page_count")
        page = pages[0]
        if "invalid" in page and page["invalid"] is not False:
            raise PhotoSourceError("invalid_page")
        if "missing" in page and page["missing"] is not False:
            raise PhotoSourceError("missing_page")
        # Resolve only explicit title normalization and redirects from the requested title.
        titles = {wikimedia_name(title)}
        for entry in (*query.get("normalized", []), *query.get("redirects", [])):
            if wikimedia_name(entry.get("from", "")) in titles:
                titles.add(wikimedia_name(entry.get("to", "")))
        if wikimedia_name(page.get("title", "")) not in titles:
            raise PhotoSourceError("title_mismatch")
        properties = page.get("pageprops", {})
        identifier = properties.get("wikibase_item", "")
        if "disambiguation" in properties:
            raise PhotoSourceError("disambiguation")
        if not isinstance(identifier, str) or not QID.fullmatch(identifier):
            raise PhotoSourceError("missing_or_invalid_entity_id")
        return identifier

    def destination_article_languages(self, title: str) -> tuple[str, str]:
        # The country hint helps interpret Han-only titles and transliterations.
        hint = next(iter(self.destination_languages), "en")
        script = next((language for pattern, language in (
            (r"[\u3040-\u30ff]", "ja"), (r"[\uac00-\ud7af]", "ko"),
            (r"[\u3400-\u9fff]", "ja" if hint == "ja" else "zh"),
            (r"[\u0600-\u06ff]", "ar"), (r"[\u0400-\u04ff]", "ru"),
            (r"[\u0370-\u03ff]", "el"), (r"[\u0900-\u097f]", "hi"),
        ) if re.search(pattern, title)), hint)
        return script, hint if hint != script else "en"

    def selective_destination(self, destination: str) -> str:
        """Resolve article-backed scope on the existing five-attempt destination allowance."""
        self.shared_destination_ceiling = self.requests + MAX_SHARED_DESTINATION_REQUESTS
        try:
            return self.verify_selective_destination(destination)
        finally:
            self.shared_destination_ceiling = None

    def verify_selective_destination(self, destination: str) -> str:
        name, *qualifiers = destination_key(destination)
        title = destination.split(",", 1)[0].strip()
        primary, alternate = self.destination_article_languages(title)
        used_alternate = False
        try:
            identifier = self.destination_article(title, primary)
        except PhotoSourceError as error:
            if error.reason not in ARTICLE_REJECTION_REASONS:
                raise
            self.diagnostics["destination_article_" + error.reason] += 1
            if primary == alternate or self.requests >= self.request_limit - 1:
                raise
            used_alternate = True
            self.diagnostics["destination_article_alternate"] += 1
            try:
                identifier = self.destination_article(title, alternate)
            except PhotoSourceError as alternative_error:
                if alternative_error.reason in ARTICLE_REJECTION_REASONS:
                    self.diagnostics["destination_article_" + alternative_error.reason] += 1
                raise

        self.photo_stage = "shared_destination_claims"
        types = current_place_types(self.load_property(identifier, "P31"))
        if (not types & DESTINATION_TYPES or types & NON_ATTRACTION_TYPES) and not used_alternate and primary != alternate:
            self.diagnostics["destination_article_scope_alternate"] += 1
            other = self.destination_article(title, alternate)
            if other != identifier:
                identifier = other
                used_alternate = True
                self.photo_stage = "shared_destination_claims"
                # Batch the alternate scope claims within the original allowance.
                # Oversized records still use the existing selective fallback.
                self.entities([identifier])
                types = current_place_types(self.load_property(identifier, "P31"))
            else:
                self.photo_stage = "shared_destination_claims"
        if not types & DESTINATION_TYPES or types & NON_ATTRACTION_TYPES:
            raise PhotoSourceError("destination_type_uncertain")
        country = country_evidence({"claims": {"P17": self.load_property(identifier, "P17")}},
                                   today=utc_date())[0]
        if len(country) != 1:
            raise PhotoSourceError("destination_context_not_matched")
        if len(qualifiers) == 1 and qualifiers[0] not in self.country_names(next(iter(country))):
            raise PhotoSourceError("destination_context_not_matched")
        # Preserve verified containment as context, never as a substitute for the article entity.
        # A country-qualified locality does not require an extra parent fetch to prove its own scope.
        # Attraction verification still requires an administrative path to this exact entity.
        claims_ceiling = min(self.shared_destination_ceiling or self.request_limit, self.request_limit - 1)
        if used_alternate and len(qualifiers) == 1 and self.requests >= claims_ceiling:
            parents = self.cached_parents(identifier)
        else:
            statements = self.load_property(identifier, "P131")
            parents = country_evidence({"claims": {"P131": statements}}, today=utc_date(), prop="P131")[0]
        if len(qualifiers) > 1:
            related_ids = country | parents
            if len(related_ids) > ENTITY_BATCH:
                raise PhotoSourceError("destination_context_not_matched")
            missing = [qid for qid in sorted(related_ids) if self.geographic_fact(qid, "names") is None]
            if missing:
                self.fetch_names(missing)
            country_names = country_place_names(self.geographic_fact(next(iter(country)), "names") or {})
            parent_names = set().union(*(place_names(self.geographic_fact(qid, "names") or {}) for qid in parents))
            if qualifiers[-1] not in country_names or not set(qualifiers[:-1]) <= parent_names:
                raise PhotoSourceError("destination_context_not_matched")
        # An exact article must not override independently supported unrelated namesakes.
        _, namesakes = read_cache(("destination_names", name))
        for sibling in set(namesakes or ()) - parents - {identifier}:
            if identifier in self.cached_parents(sibling):
                continue
            _, sibling_types = read_cache(("geographic_fact", sibling, "P31"))
            _, sibling_countries = read_cache(("geographic_fact", sibling, "P17"))
            sibling_country = country_evidence({"claims": {"P17": sibling_countries or []}}, today=utc_date())[0]
            if current_place_types(sibling_types or []) & DESTINATION_TYPES and sibling_country == country:
                raise PhotoSourceError("ambiguous_destination")
        self.destination_country = country
        return identifier

    def prepare_destination(self, destination: str) -> None:
        key = destination_key(destination)
        if key == self.destination_context_key:
            return
        self.destination_context_key = key
        self.destination_context = None
        self.destination_failure = None
        self.destination_country = set()
        try:
            target = self.cached_destination(key)
        except PhotoSourceError as failure:
            self.destination_failure = failure
            target = None
        if target:
            self.destination_context = self.verified_scope(key, target, self.destination_country)
            self.diagnostics["destination_scope_parents"] += len(self.destination_context.parents)
        hints = list(key[-1:]) if len(key) > 1 else []
        if self.destination_context:
            for identifier in sorted(self.destination_context.country):
                state, facts = read_cache(("geographic_fact", identifier, "names"))
                if state == "hit":
                    hints.extend(sorted(place_names(facts)))
        self.destination_languages = tuple(dict.fromkeys(
            lang for hint in hints for lang in COUNTRY_LANGUAGES.get(hint, ())
        ))[:2]
        if (self.destination_first and not target and not self.destination_failure
                and len(key) > 1 and all(key)):
            try:
                target = self.shared_destination(destination, key, selective=True)
            except PhotoSourceError as failure:
                self.diagnostics["shared_destination_" + failure.reason] += 1
                if failure.reason == "ambiguous_destination":
                    raise
            else:
                self.destination_context = self.verified_scope(key, target, self.destination_country)

    def cached_parents(self, identifier: str) -> set[str]:
        _, statements = read_cache(("geographic_fact", identifier, "P131"))
        return country_evidence({"claims": {"P131": statements or []}}, today=utc_date(), prop="P131")[0]

    def article_destination(self, destination: str) -> ArticleGeography:
        key = destination_key(destination)
        self.diagnostics["article_destination_resolutions"] += 1
        self.prepare_destination(destination)
        context = self.destination_context
        if context:
            self.diagnostics["article_destination_reused"] += 1
        self.photo_stage = "article_geography"
        return ArticleGeography(key, next(part for part in key[1:] if part), context.identifier if context else None,
                                set(context.country) if context else set())

    def article_country_matches(self, context: ArticleGeography, countries: set[str]) -> None:
        pending = sorted(countries - context.country_matches.keys())
        names = {identifier: self.geographic_fact(identifier, "names") for identifier in pending}
        missing = [identifier for identifier in pending if names[identifier] is None]
        for offset in range(0, len(missing), ENTITY_BATCH):
            self.fetch_names(missing[offset:offset + ENTITY_BATCH])
        for identifier in missing:
            names[identifier] = self.geographic_fact(identifier, "names")
        context.country_matches.update(
            (identifier, context.qualifier in place_names(names[identifier] or {})) for identifier in pending
        )

    def narrow_article_countries(self, countries: dict[str, set[str]], context: ArticleGeography) -> set[str]:
        verified = context.country
        if not verified:
            possible = set().union(*(country for country in countries.values() if len(country) == 1))
            self.article_country_matches(context, possible)
            verified = {identifier for identifier in possible if context.country_matches[identifier]}
        if len(verified) != 1:
            return set()
        contradictory = {candidate for candidate, country in countries.items()
                         if len(country) == 1 and country.isdisjoint(verified)}
        self.diagnostics["article_contradictory_country"] += len(contradictory)
        return contradictory

    def cached_article_identity(self, identifier: str, title: str, official_url: str | None) -> tuple[bool, int]:
        """Use corroborated identity signals without treating absent evidence as contradiction."""
        def fact(prop: str):
            return read_cache(("geographic_fact", identifier, prop))[1]

        types = country_evidence({"claims": {"P31": fact("P31") or []}}, prop="P31")[0]
        if types and types <= NON_ATTRACTION_TYPES:
            self.diagnostics["article_identity_incompatible_type"] += 1
            return False, 0
        names = fact("names") or {}
        term = ACTIVITY_PREFIX.sub("", title).strip() or title
        folded = wikimedia_name(term, fold_latin_accents=True)
        name_match = any(wikimedia_name(value, fold_latin_accents=True) == folded
                         for value in self.identity_names(names))
        if name_match:
            self.diagnostics["article_identity_verified_name"] += 1
        websites = [statement for statement in fact("P856") or [] if not statement.get("qualifiers")]
        website_match = bool(official_url and official_url in claims({"claims": {"P856": websites}}, "P856"))
        if website_match:
            self.diagnostics["article_identity_exact_website"] += 1
        return True, int(name_match) + int(website_match)

    def article_venue_check(self, identifier: str, country: set[str], context: ArticleGeography) -> GeographicOutcome:
        self.diagnostics["article_second_identity_attempted"] += 1
        try:
            statements = self.load_property(identifier, "P276")
            current = [statement for statement in statements
                       if isinstance(statement.get("qualifiers", {}), dict)
                       and not (statement.get("qualifiers", {}).keys() - {"P580", "P582", "P585"})]
            venues = country_evidence({"claims": {"P276": current}}, today=utc_date(), prop="P276")[0]
            if len(current) != len(statements):
                venues = set()
            if len(venues) != 1 or identifier in venues:
                reason = "ambiguous" if len(venues) > 1 else "unusable" if statements else "missing"
                self.diagnostics["article_venue_" + reason] += 1
                outcome = GeographicOutcome.INSUFFICIENT
            else:
                venue = next(iter(venues))
                venue_country = self.article_country(venue)
                if country and len(venue_country) == 1 and country != venue_country:
                    # Conflicting evidence about the candidate itself leaves it plausible.
                    self.diagnostics["article_venue_conflicting_country"] += 1
                    outcome = GeographicOutcome.INSUFFICIENT
                else:
                    expected = context.country or {qid for qid, matched in context.country_matches.items() if matched}
                    if len(expected) == len(venue_country) == 1 and expected.isdisjoint(venue_country):
                        outcome = GeographicOutcome.CONTRADICTION
                    else:
                        outcome = self.article_location(venue, venue_country or country, context)
        except PhotoSourceError:
            self.diagnostics["article_second_identity_interrupted"] += 1
            self.diagnostics["article_venue_rejected"] += 1
            raise
        self.diagnostics["article_second_identity_" + outcome.value] += 1
        self.diagnostics["article_venue_rejected" if outcome is GeographicOutcome.INSUFFICIENT
                         else "article_venue_accepted"] += 1
        return outcome

    def article_location(self, identifier: str, country: set[str], context: ArticleGeography) -> GeographicOutcome:
        outcome = self.article_administrative_location(identifier, country, context)
        if outcome is not GeographicOutcome.INSUFFICIENT:
            return outcome
        if context.target and context.country and country == context.country:
            direct, _ = country_evidence(
                {"claims": {"P276": self.load_property(identifier, "P276")}}, today=utc_date(), prop="P276",
            )
            if direct == {context.target}:
                administrative, _ = country_evidence(
                    {"claims": {"P131": self.load_property(identifier, "P131")}}, today=utc_date(), prop="P131",
                )
                if administrative <= ({context.target} | self.cached_parents(context.target)):
                    self.diagnostics["article_direct_locality_verified"] += 1
                    return GeographicOutcome.MATCH

        return outcome

    def article_administrative_location(self, identifier: str, country: set[str], context: ArticleGeography) -> GeographicOutcome:
        if len(country) > 1:
            return GeographicOutcome.INSUFFICIENT
        if context.country and country and country != context.country:
            return GeographicOutcome.CONTRADICTION
        if country and not context.country:
            self.article_country_matches(context, country)
            if not context.country_matches[next(iter(country))]:
                return GeographicOutcome.INSUFFICIENT

        if context.namesakes is not None:
            self.diagnostics["article_destination_reused"] += 1
        node = identifier
        visited = {node}
        for depth in range(MAX_GEOGRAPHIC_DEPTH):
            self.traversal_depth = max(self.traversal_depth, depth + 1)
            if node in context.parent_decisions:
                self.diagnostics["article_shared_parent_decisions"] += 1
            else:
                statements = self.load_property(node, "P131")
                parents = country_evidence({"claims": {"P131": statements}}, today=utc_date(), prop="P131")[0]
                reason = ("conflicting" if len(parents) > 1 else "unusable" if statements else "missing")
                context.parent_decisions[node] = (next(iter(parents)), None) if len(parents) == 1 else (None, reason)
            parent, reason = context.parent_decisions[node]
            if not parent or parent in visited or len(visited) >= MAX_ARTICLE_PARENTS:
                self.diagnostics["article_geography_" + (reason or "unusable")] += 1
                return GeographicOutcome.INSUFFICIENT
            if context.namesakes is None:
                context.namesakes = {context.target} if context.target else set(self.destination_candidates(context.key[0]))
            if not context.namesakes:
                return GeographicOutcome.INSUFFICIENT
            if parent in context.namesakes:
                if parent not in context.terminal_countries:
                    context.terminal_countries[parent] = context.country if context.target and context.country else (
                        country_evidence({"claims": {"P17": self.load_property(parent, "P17")}}, today=utc_date())[0]
                    )
                verified = context.terminal_countries[parent]
                if len(verified) != 1:
                    return GeographicOutcome.INSUFFICIENT
                if not context.country:
                    self.article_country_matches(context, verified)
                    if not context.country_matches[next(iter(verified))]:
                        return GeographicOutcome.INSUFFICIENT
                if country and country != verified:
                    return GeographicOutcome.CONTRADICTION
                if len(context.namesakes) == 1 and not context.country:
                    context.target, context.country = parent, verified
                    self.remember_destination(context.key, parent, verified)
                return GeographicOutcome.MATCH
            visited.add(parent)
            node = parent
        return GeographicOutcome.INSUFFICIENT

    def article_match(self, destination: str, title: str, exact_ids: list[str]) -> tuple[str, list[str], str | None] | None:
        if len([part for part in destination_key(destination)[1:] if part]) != 1:
            return None
        self.article_request_ceiling = min(self.request_limit - 1, self.requests + MAX_ARTICLE_REQUESTS)
        try:
            self.article_exact_titles.clear()
            candidates = self.article_candidate(title, destination, exact_ids)
            if not candidates:
                self.diagnostics["article_no_identity_candidate"] += 1
                self.diagnostics["article_unconfirmed"] += 1
                return None
            multiple = len(candidates) > 1
            if multiple:
                self.diagnostics["article_multiple_candidates"] += 1
                named = self.article_exact_titles & set(candidates)
                if len(named) == 1 and (identifier := next(iter(named))) in exact_ids:
                    if self.distinct_article_subject(identifier, candidates):
                        self.diagnostics["article_distinct_subject"] += 1
                        candidates = [identifier]
                        multiple = False
            context = self.article_destination(destination)
            identity = {}
            if multiple or self.destination_first:
                reviewed_url = official_admission(destination, title, utc_date()).source_url
                for candidate in candidates:
                    eligible, support = self.cached_article_identity(candidate, title, reviewed_url)
                    if eligible and self.destination_first and candidate in self.article_title_only and not support:
                        types = country_evidence({"claims": {"P31": self.load_property(candidate, "P31")}},
                                                 today=utc_date(), prop="P31")[0]
                        if types and types <= NON_ATTRACTION_TYPES:
                            self.diagnostics["article_identity_incompatible_type"] += 1
                            eligible = False
                    if eligible:
                        identity[candidate] = support
                    else:
                        self.article_incompatible_ids.add(candidate)
                candidates = list(identity)
            countries = {candidate: self.article_country(candidate) for candidate in candidates}
            contradictory = self.narrow_article_countries(countries, context) if multiple else set()
            remaining = [candidate for candidate in candidates if candidate not in contradictory]
            verified = []
            second_check_used = False
            # Examine a plausible rival before spending requests on stronger candidates.
            for candidate in sorted(remaining, key=lambda value: (identity.get(value, 0), bool(countries[value]))):
                outcome = self.article_location(candidate, countries[candidate], context)
                if outcome is GeographicOutcome.INSUFFICIENT and multiple and not second_check_used:
                    # A venue cannot override competing current claims about the candidate itself.
                    if context.parent_decisions.get(candidate) in {(None, "missing"), (None, "unusable")}:
                        second_check_used = True
                        outcome = self.article_venue_check(candidate, countries[candidate], context)
                    else:
                        self.diagnostics["article_venue_conflicting_or_unresolved_direct_geography"] += 1
                if outcome is GeographicOutcome.MATCH:
                    verified.append(candidate)
                    if len(verified) > 1:
                        self.diagnostics["article_unresolved_ambiguity"] += 1
                        raise PhotoSourceError("ambiguous_attraction")
                elif outcome is GeographicOutcome.INSUFFICIENT and multiple:
                    self.diagnostics["article_unresolved_candidates"] += 1
                    raise PhotoSourceError("article_geography_unconfirmed")
            if not verified:
                self.diagnostics["article_geography_unconfirmed"] += 1
                self.diagnostics["article_unconfirmed"] += 1
                return None
            identifier = verified[0]
            self.photo_stage = "article_image_claims"
            images = claims({"claims": {"P18": self.load_property(identifier, "P18")}}, "P18")
            websites = claims({"claims": {"P856": self.geographic_fact(identifier, "P856") or []}}, "P856")
            try:
                website = safe_https(websites[0]) if websites else None
            except ValueError:
                website = None
            self.diagnostics["article_verified"] += 1
            return identifier, images, website
        except PhotoSourceError as failure:
            self.diagnostics["article_failed"] += 1
            self.diagnostics["article_" + failure.reason] += 1
            if failure.reason in {"ambiguous_destination", "ambiguous_attraction"} or (
                self.diagnostics["article_multiple_candidates"] and failure.reason != "mediawiki_search_parameter"
            ):
                raise
            return None
        finally:
            self.article_request_ceiling = None

    def geographic_attraction_matches(self, entities: dict, target: str) -> tuple[list[str], int]:
        self.photo_stage = "attraction_geography"
        roots = {identifier: entity for identifier, entity in entities.items()
                 if not self.contradictory_country(entity)}
        self.diagnostics["contradictory_candidates"] += len(entities) - len(roots)
        if not roots:
            return [], 0
        paths, _ = self.geographic_paths(roots, ("P131", "P276"), terminals=frozenset({target}))
        return [identifier for identifier, path in paths.items() if target in path], len(roots)

    def distinct_article_subject(self, identifier: str, candidates: list[str]) -> bool:
        """An exact named article can distinguish independently typed subjects."""
        target_types = current_place_types(self.load_property(identifier, "P31"))
        if not target_types or target_types & NON_ATTRACTION_TYPES:
            return False
        for rival in candidates:
            if rival == identifier:
                continue
            types = current_place_types(self.load_property(rival, "P31"))
            if not types or types & target_types:
                return False
        return True

    def two_candidate_article(self, title: str, identifiers: list[str], verified: list[str]) -> str | None:
        if not verified or not self.available or self.requests >= self.request_limit - 1:
            return None
        term = ACTIVITY_PREFIX.sub("", title).strip() or title
        language = "en" if all(not char.isalpha() or "LATIN" in unicode_name(char, "") for char in term) else (
            self.destination_article_languages(term)[0]
        )
        self.article_request_ceiling = min(self.request_limit - 1, self.requests + MAX_ARTICLE_REQUESTS)
        try:
            eligible = {value for value in verified if self.distinct_article_subject(value, identifiers)}
            if not eligible:
                return None
            self.diagnostics["attraction_two_candidate_article"] += 1
            identifier = self.destination_article(term, language, stage="attraction_exact_article")
            if identifier in eligible:
                self.diagnostics["article_distinct_subject"] += 1
                return identifier
        except PhotoSourceError as error:
            self.diagnostics["attraction_two_candidate_" + error.reason] += 1
        finally:
            self.article_request_ceiling = None
        return None

    def corroborate_descriptor(self, term: str, identifier: str, entity: dict) -> bool:
        folded = wikimedia_name(term, fold_latin_accents=True)
        if not any(wikimedia_name(name, fold_latin_accents=True) == folded for name in self.identity_names(entity)):
            self.diagnostics["attraction_exact_article_rejected"] += 1
            self.diagnostics["attraction_exact_article_independent_name_missing"] += 1
            return False
        if self.requests >= self.request_limit - 1:
            self.diagnostics["attraction_exact_article_insufficient_capacity"] += 1
            return False
        if monotonic() >= self.deadline:
            self.diagnostics["attraction_exact_article_deadline"] += 1
            return False
        # Latin-script names use the English edition; other scripts use existing language hints.
        latin = all(not letter.isalpha() or "LATIN" in unicode_name(letter, "") for letter in term)
        language = "en" if latin else self.destination_article_languages(term)[0]
        self.diagnostics["attraction_exact_article_attempted"] += 1
        try:
            article = self.destination_article(term, language, stage="attraction_exact_article")
        except PhotoSourceError as error:
            self.diagnostics["attraction_exact_article_rejected"] += 1
            self.diagnostics["attraction_exact_article_" + error.reason] += 1
            return False
        if article != identifier:
            self.diagnostics["attraction_exact_article_rejected"] += 1
            self.diagnostics["attraction_exact_article_mismatch"] += 1
            return False
        self.diagnostics["attraction_exact_article_accepted"] += 1
        return True

    def eligible_attraction_entities(self, entities: dict) -> dict:
        candidates = {}
        for identifier, entity in entities.items():
            types = current_place_types(entity.get("claims", {}).get("P31", []))
            if types and types <= NON_ATTRACTION_TYPES:
                self.diagnostics["attraction_incompatible_type"] += 1
            else:
                candidates[identifier] = entity
        return candidates

    def descriptor_attraction(self, title: str, alias: str, target: str) -> tuple[str, dict] | None:
        term = ACTIVITY_PREFIX.sub("", title).strip() or title
        identifiers = self.descriptor_matches.get((wikimedia_name(title, fold_latin_accents=True), alias),
                      self.descriptor_matches.get((wikimedia_name(term, fold_latin_accents=True), alias), ()))
        if not identifiers or self.requests >= self.request_limit - 1 or not self.available:
            return None
        self.diagnostics["attraction_descriptor_candidates"] += len(identifiers)
        self.photo_stage = "attraction_entities"
        entities = self.eligible_attraction_entities(self.entities(list(identifiers), with_names=True))
        matches, plausible_count = self.geographic_attraction_matches(entities, target)
        unresolved = plausible_count - len(matches)
        self.diagnostics["attraction_descriptor_geographic_matches"] += len(matches)
        self.diagnostics["attraction_descriptor_unresolved_rivals"] += unresolved
        if len(matches) > 1:
            self.diagnostics["attraction_descriptor_multiple_geographic_matches"] += 1
            raise PhotoSourceError("ambiguous_attraction")
        if not matches:
            return None
        identifier = matches[0]
        if len(country_evidence(entities[identifier], today=utc_date())[0]) > 1:
            return None
        if unresolved and not self.corroborate_descriptor(term, identifier, entities[identifier]):
            raise PhotoSourceError("ambiguous_attraction")
        self.diagnostics["attraction_descriptor_verified"] += 1
        return identifier, entities[identifier]

    def match_attraction(self, destination: str, title: str) -> tuple[str, list[str], str | None]:
        if normalized(title) in GENERIC_ATTRACTIONS:
            self.photo_stage = "attraction_search"
            raise PhotoSourceError("attraction_not_matched")
        self.article_incompatible_ids.clear()
        self.prepare_destination(destination)
        self.photo_stage = "attraction_search"
        try:
            identifiers = self.attraction_candidates(title)
        except PhotoSourceError as error:
            if error.reason != "mediawiki_search_parameter":
                raise
            self.diagnostics["article_search_error_fallback"] += 1
            article = self.article_match(destination, title, [])
            if article is not None:
                return article
            self.photo_stage = "attraction_search"
            raise
        if normalized(title) not in GENERIC_ATTRACTIONS and (not identifiers or len(identifiers) >= 3):
            article = self.article_match(destination, title, identifiers)
            if article is not None:
                return article
        if not identifiers and self.destination_context and self.destination_context.requested_scope:
            city = self.destination_context.requested_scope[0]
            term = ACTIVITY_PREFIX.sub("", title).strip() or title
            self.photo_stage = "attraction_search"
            identifiers = self.search(f"{city} {term}", city=attraction_name(city))
        identifiers = [identifier for identifier in identifiers if identifier not in self.article_incompatible_ids]
        if not identifiers:
            self.photo_stage = "attraction_search"
            raise PhotoSourceError("attraction_not_matched")
        self.photo_stage = "attraction_entities"
        loaded = self.entities(identifiers)
        entities = self.eligible_attraction_entities(loaded)
        identifiers = [identifier for identifier in identifiers if identifier not in loaded or identifier in entities]
        if not entities:
            raise PhotoSourceError("attraction_not_matched")
        self.diagnostics["attraction_candidates"] = len(identifiers)
        self.photo_stage = "attraction_geography"
        target = self.destination_context.identifier if self.destination_context else None
        if not target and not any(related(entity, ("P131", "P276")) for entity in entities.values()):
            raise PhotoSourceError("attraction_not_matched")

        key = destination_key(destination)
        cooldown = self.destination_failure
        if cooldown:
            self.diagnostics["linked_during_destination_cooldown"] += 1
        candidates = [] if target else self.linked_candidates(destination, entities)
        if not candidates:
            if cooldown:
                self.photo_stage = "destination_cache"
                raise cooldown
            target = target or self.shared_destination(destination, key)
            candidates, plausible_count = self.geographic_attraction_matches(entities, target)
            if len(identifiers) == 2 and candidates and (len(candidates) != 1 or plausible_count != 1):
                selected = self.two_candidate_article(title, identifiers, candidates)
                if selected is not None:
                    candidates, plausible_count = [selected], 1
            if candidates and len(candidates) != plausible_count:
                raise PhotoSourceError("ambiguous_attraction")
            if not candidates and len(identifiers) == 1:
                fallback = self.descriptor_attraction(title, identifiers[0], target)
                if fallback:
                    identifier, entity = fallback
                    entities[identifier] = entity
                    candidates = [identifier]
        if len(candidates) != 1:
            raise PhotoSourceError("ambiguous_attraction" if candidates else "attraction_not_matched")
        identifier = candidates[0]
        images = claims(entities[identifier], "P18")
        websites = claims(entities[identifier], "P856")
        try:
            website = safe_https(websites[0]) if websites else None
        except ValueError:
            website = None
        return identifier, images, website

    def contradictory_country(self, entity: dict) -> bool:
        country, _ = country_evidence(entity, today=utc_date())
        return len(country) == len(self.destination_country) == 1 and country.isdisjoint(self.destination_country)

    def cached_destination(self, key: tuple[str, ...]) -> str | None:
        state, entry = read_cache(("destination", key))
        self.diagnostics["destination_" + state] += 1
        if entry is None:
            return None
        target, country, failure = entry
        if failure:
            self.photo_stage = "destination_cache"
            self.diagnostics["destination_temporary_failure"] += 1
            raise PhotoSourceError(failure)
        self.destination_country = set(country)
        return target

    def shared_destination(self, destination: str, key: tuple[str, ...], *, selective: bool = False) -> str:
        pending_key = (key, self.request_limit, selective)
        failure_key = ("selective_destination_failure", key, self.request_limit)
        if selective:
            _, failure = read_cache(failure_key)
            if failure:
                raise PhotoSourceError(failure)
        with cache_lock:
            active = destination_pending.get(pending_key)
            owner = active is None
            if owner:
                if len(destination_pending) >= MAX_REQUESTS:
                    raise PhotoSourceError("lookup_busy")
                active = destination_pending[pending_key] = Future()
        if not owner:
            self.diagnostics["destination_coalesced"] += 1
            try:
                target, country, failure = active.result(timeout=max(0, self.deadline - monotonic()))
            except TimeoutError:
                self.photo_stage = "destination_cache"
                raise PhotoSourceError("preview_deadline") from None
            if failure:
                self.photo_stage = "destination_cache"
                raise PhotoSourceError(failure)
            self.destination_country = set(country)
            return target
        try:
            # Check again after acquiring ownership in case another request finished meanwhile.
            target = self.cached_destination(key)
            if target is None:
                self.diagnostics["destination_resolutions"] += 1
                try:
                    target = (self.selective_destination if selective else self.destination_entity)(destination)
                except PhotoSourceError as error:
                    entry = (None, (), error.reason)
                    if selective:
                        remember(failure_key, error.reason, 15)
                    elif self.request_limit == MAX_REQUESTS:
                        remember(("destination", key), entry, 15)
                    active.set_result(entry)
                    raise
                self.remember_destination(key, target, self.destination_country)
            active.set_result((target, tuple(self.destination_country), None))
            return target
        except Exception as error:
            if not active.done():
                active.set_exception(error)
            raise
        finally:
            with cache_lock:
                destination_pending.pop(pending_key, None)

    def resolve_photo(self, destination: str, title: str, *, exclude_url: str | None = None) -> tuple[str, AttractionPhoto | None, str | None]:
        self.reserve_commons = True
        try:
            identifier, images, website = cached(("attraction_match", destination_key(destination), wikimedia_name(title)),
                                                 lambda: self.match_attraction(destination, title))
        finally:
            self.reserve_commons = False
        self.photo_stage = "commons_metadata"
        if images:
            self.diagnostics["commons_reservation_available"] += 1
        for filename in images[:3]:
            try:
                photo = cached(("commons_photo", filename), lambda: self.commons_photo(filename),
                               store=lambda result: result is not None)
            except PhotoSourceError as error:
                self.photo_status = error.reason
                break
            if photo is not None and photo.url != exclude_url:
                self.photo_status = "photo_available"
                return identifier, photo, website
        if self.photo_status in {"photo_unavailable", "unsupported_image", "license_or_attribution_unavailable", "unsafe_image_metadata"}:
            photo = self.commons_depiction(identifier, images, exclude_url) if self.destination_first else None
            if photo is not None:
                self.photo_status = "photo_available"
                return identifier, photo, website
        return identifier, None, website

    def commons_depiction(self, identifier: str, attempted: list[str], exclude_url: str | None) -> AttractionPhoto | None:
        if not QID.fullmatch(identifier) or not self.available or self.request_limit - self.requests < 3:
            return None
        self.photo_stage = "commons_depiction"
        tried = {name.replace("_", " ") for name in attempted[:3]}
        try:
            result = self.mediawiki(COMMONS, action="query", list="search", srnamespace=6, srlimit=2,
                                    srsearch=f"haswbstatement:P180={identifier} filetype:bitmap", formatversion=2)
            candidates = []
            for item in result.get("query", {}).get("search", [])[:2]:
                page, title = item.get("pageid"), item.get("title")
                if type(page) is int and page > 0 and isinstance(title, str) and title.startswith("File:"):
                    filename = title[5:]
                    if filename.replace("_", " ") not in tried:
                        candidates.append((page, filename))
            if not candidates:
                return None
            data = self.mediawiki(COMMONS, action="wbgetentities",
                                  ids="|".join(f"M{page}" for page, _ in candidates), props="claims")
            for page, filename in candidates:
                media = data.get("entities", {}).get(f"M{page}", {})
                statements = media.get("statements", media.get("claims", {})).get("P180", [])
                if not any(row.get("rank") in {"normal", "preferred"}
                           and row.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("id") == identifier
                           for row in statements[:12] if isinstance(row, dict)):
                    continue
                self.photo_stage = "commons_metadata"
                photo = cached(("commons_depiction_photo", identifier, page, filename),
                               lambda: self.commons_photo(filename, expected_page=page),
                               store=lambda result: result is not None)
                if photo is not None and photo.url != exclude_url:
                    self.diagnostics["commons_depiction_verified"] += 1
                    return photo
        except PhotoSourceError as error:
            self.photo_status = error.reason
        return None

    def commons_photo(self, filename: str, *, expected_page: int | None = None) -> AttractionPhoto | None:
        self.metadata_rejections = ()
        if not 1 <= len(filename) <= 256 or any(char in filename for char in "|\r\n"):
            self.photo_status = "photo_unavailable"
            self.metadata_rejections = ("file:invalid_title",)
            return None
        data = self.mediawiki(COMMONS, action="query", titles="File:" + filename, prop="imageinfo",
                              iiprop="url|size|mime|extmetadata", iiurlwidth=480, redirects=1,
                              iiextmetadatafilter="Artist|LicenseShortName|LicenseUrl|Credit", formatversion=2)
        try:
            page = data["query"]["pages"][0]
            if expected_page is not None and page.get("pageid") != expected_page:
                self.photo_status = "photo_unavailable"
                return None
            image, = page["imageinfo"]
            if image["mime"] not in {"image/jpeg", "image/png", "image/webp"}:
                self.photo_status = "unsupported_image"
                self.metadata_rejections = ("mime:unsupported",)
                return None
            image_url = image.get("thumburl")
            if not image_url and type(image.get("width")) is int and 0 < image["width"] <= 480:
                image_url = image.get("url")
            if not image_url:
                self.photo_status = "photo_unavailable"
                self.metadata_rejections = ("url:missing_image",)
                return None
        except (KeyError, IndexError, ValueError, TypeError):
            self.photo_status = "photo_unavailable"
            self.metadata_rejections = ("imageinfo:missing_or_invalid",)
            return None
        meta = image.get("extmetadata")
        if not isinstance(meta, dict):
            self.photo_status = "license_or_attribution_unavailable"
            self.metadata_rejections = ("extmetadata:missing_or_invalid",)
            return None
        values = {key: entry.get("value") for key, entry in meta.items()
                  if key in {"Artist", "LicenseShortName", "LicenseUrl"} and isinstance(entry, dict)}
        artist = attribution(values.get("Artist"))
        license_name = attribution(values.get("LicenseShortName"))
        license_url = values.get("LicenseUrl")
        rejections = []
        if not artist:
            rejections.append("artist:missing_or_invalid")
        if not license_name:
            rejections.append("license:missing_or_invalid")
        try:
            license_url = canonical_photo_license(license_name, license_url)
        except PhotoSourceError as error:
            rejections.append(error.reason)
        if rejections:
            self.photo_status = "license_or_attribution_unavailable"
            self.metadata_rejections = tuple(rejections)
            return None
        if not image.get("descriptionurl"):
            self.photo_status = "unsafe_image_metadata"
            self.metadata_rejections = ("source_url:missing",)
            return None
        try:
            return AttractionPhoto(
                url=image_url, source_url=image["descriptionurl"],
                artist=artist, license=license_name, license_url=license_url,
            )
        except ValidationError as error:
            self.photo_status = "unsafe_image_metadata"
            self.metadata_rejections = tuple(
                f"{detail['loc'][0]}:{detail['type']}"
                for detail in error.errors(include_input=False, include_context=False, include_url=False)
                if detail["loc"] and detail["loc"][0] in AttractionPhoto.model_fields
            )
            return None

    def rates(self, base: str, currencies: set[str]) -> dict[str, ExchangeRate]:
        today = utc_date()
        supported = currencies & ECB_CURRENCIES if base in ECB_CURRENCIES else set()
        self.rate_outcomes = dict.fromkeys(currencies - supported, "unsupported_currency")
        rates = {}
        fallback = {}
        missing = set()
        now = monotonic()
        with cache_lock:
            for currency in supported:
                key = ("rate", base, currency)
                entry = cache.get(key)
                if entry and today - MAX_RATE_AGE <= entry[1].rate_date <= today:
                    cache.move_to_end(key)
                    if entry[0] > now:
                        rates[currency] = entry[1]
                        continue
                    fallback[currency] = entry[1]
                attempt = cache.get(("rate_failure", base, currency))
                if attempt and attempt[0] > now:
                    self.rate_outcomes[currency] = attempt[1]
                else:
                    missing.add(currency)
        if missing:
            self.fetch_rates(base, missing, today, rates)
        for currency, rate in fallback.items():
            if currency not in rates:
                rates[currency] = rate
        return {currency: rate.model_copy(update={"converted_on": today}) for currency, rate in rates.items()}

    def fetch_rates(self, base: str, currencies: set[str], today: date, rates: dict[str, ExchangeRate]) -> None:
        payload = self.get(RATES, {"base": base, "quotes": ",".join(sorted(currencies)), "providers": "ECB"})
        received = reference_rates(payload, base, currencies, today)
        reason = self.failure if payload is None else "invalid_rate_response"
        if self.failure in {"source_invalid_response", "source_unavailable"}:
            reason = "invalid_rate_response"
        now = monotonic()
        with cache_lock:
            for currency in currencies:
                if currency in received:
                    key, entry = ("rate", base, currency), (now + RATE_REFRESH_SECONDS, received[currency])
                    cache.pop(("rate_failure", base, currency), None)
                else:
                    self.rate_outcomes[currency] = reason
                    if reason == "lookup_budget_exhausted":
                        continue
                    key, entry = ("rate_failure", base, currency), (now + RATE_FAILURE_COOLDOWN, reason)
                cache[key] = entry
                cache.move_to_end(key)
                if len(cache) > 512:
                    cache.popitem(last=False)
        rates.update(received)
