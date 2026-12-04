from secrets import token_hex
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, StringConstraints, field_validator

from app.auth.dependencies import Database, active_user, signing_secret
from app.db.models import User
from app.schemas.attractions import AttractionPhoto, safe_https
from app.schemas.trip import DeleteRevision, TripCreate, TripDetail, TripPage, TripSummary, TripUpdate
from app.services import trips
from app.services.attraction_sources import DIAGNOSTIC_PHOTO_REQUESTS, MAX_REQUESTS
from app.services.attractions import attraction_preview, lookup_photo_result
from app.services.budget import calculate_budget
from app.services.itineraries import ItineraryPreview
from app.services.pdf import content_disposition, render_trip_pdf

TRIPS_PATH = "/api/v1/trips"
router = APIRouter(
    prefix=TRIPS_PATH, tags=["Trips"],
    responses={
        401: {"description": "Sign-in required or account inactive"},
        422: {"description": "Invalid trip request"},
    },
)
Owner = Annotated[User, Depends(active_user)]
SigningSecret = Annotated[str, Depends(signing_secret)]
NOT_FOUND = {404: {"description": "Trip unavailable to this account"}}
WRITE_ERRORS = NOT_FOUND | {409: {"description": "Stale trip revision"}}


@router.post("", status_code=201)
def create_trip(payload: TripCreate, owner: Owner, db: Database, response: Response, secret: SigningSecret) -> TripDetail:
    """Save a validated itinerary to the current account."""
    trip = trips.create_trip(db, owner.id, payload, secret)
    response.headers["Location"] = f"{TRIPS_PATH}/{trip.id}"
    return trip


@router.get("")
def list_trips(page: Annotated[TripPage, Query()], owner: Owner, db: Database) -> list[TripSummary]:
    """List the current account's trips ordered by start date and ID, without loading itineraries."""
    return trips.list_trips(db, owner.id, page.limit, page.offset)


@router.post("/attraction-preview")
def preview_attractions(
    payload: TripCreate, request: Request, owner: Owner, db: Database, secret: SigningSecret,
    include_photos: bool = True,
) -> ItineraryPreview:
    """Look up optional public attraction details without writing a trip or reserving AI quota."""
    account_id = owner.id
    db.rollback()
    settings = request.app.state.settings
    itinerary = attraction_preview(payload, secret, account_id, settings.attraction_lookups_enabled, settings.wikimedia_contact,
                                   include_photos=include_photos)
    return ItineraryPreview(itinerary=itinerary, budget_summary=calculate_budget(
        payload.currency, payload.budget, itinerary, payload.travelers,
    ))


class PhotoLookup(BaseModel):
    destination: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


    exclude_url: Annotated[str, StringConstraints(max_length=1500)] | None = None

    @field_validator("exclude_url")
    @classmethod
    def known_image_host(cls, value: str | None) -> str | None:
        return safe_https(value, {"upload.wikimedia.org", "thumb.wikimedia.org"}) if value is not None else None


class PhotoLookupResult(BaseModel):
    photo: AttractionPhoto | None
    website: str | None


@router.post("/attraction-photo")
def preview_photo(payload: PhotoLookup, request: Request, response: Response, owner: Owner, db: Database) -> PhotoLookupResult:
    """Enrich a single visible attraction without changing the itinerary or budget."""
    account_id = owner.id
    db.rollback()
    settings = request.app.state.settings
    loopback = {"127.0.0.1", "::1", "localhost"}
    diagnostics = (request.headers.get("X-Photo-Diagnostics") == "1" and request.client is not None
                   and request.client.host in loopback and request.url.hostname in loopback)
    supplied_limits = request.headers.getlist("X-Photo-Request-Limit")
    request_limit = MAX_REQUESTS
    if supplied_limits:
        if not diagnostics or settings.auth_cookie_secure or request.url.scheme != "http":
            raise HTTPException(403, "Photo request limits require local development diagnostics.")
        if supplied_limits != [str(DIAGNOSTIC_PHOTO_REQUESTS)]:
            raise HTTPException(422, "The supported diagnostic photo request limit is 12.")
        request_limit = DIAGNOSTIC_PHOTO_REQUESTS
        response.headers["X-Photo-Request-Limit"] = str(request_limit)
    lookup_id = token_hex(4) if diagnostics else None
    if lookup_id:
        response.headers["X-Photo-Lookup-Id"] = lookup_id
    result = lookup_photo_result(payload.destination, payload.title, account_id,
                                 settings.attraction_lookups_enabled, settings.wikimedia_contact,
                                 lookup_id=lookup_id, request_limit=request_limit, exclude_url=payload.exclude_url)
    response.headers["X-Photo-Outcome"] = result.outcome
    if result.retry_after is not None:
        response.headers["Retry-After"] = str(result.retry_after)
    return PhotoLookupResult(photo=result.photo, website=result.website)


@router.get("/{trip_id}", responses=NOT_FOUND)
def get_trip(trip_id: UUID, owner: Owner, db: Database) -> TripDetail:
    """Return an owned trip and its itinerary."""
    return trips.get_trip(db, owner.id, trip_id)


@router.get("/{trip_id}/pdf", response_class=Response, responses={
    **NOT_FOUND, 200: {"description": "Saved itinerary PDF", "content": {"application/pdf": {}}},
})
def download_trip_pdf(trip_id: UUID, owner: Owner, db: Database) -> Response:
    """Export the owner's saved itinerary and budget as a portrait PDF."""
    trip = trips.get_trip(db, owner.id, trip_id)
    db.rollback()
    return Response(
        render_trip_pdf(trip), media_type="application/pdf",
        headers={"Content-Disposition": content_disposition(trip), "X-Content-Type-Options": "nosniff"},
    )


@router.put("/{trip_id}", responses=WRITE_ERRORS)
def update_trip(trip_id: UUID, payload: TripUpdate, owner: Owner, db: Database, secret: SigningSecret) -> TripDetail:
    """Replace an owned trip using its current revision."""
    return trips.update_trip(db, owner.id, trip_id, payload, secret)


@router.delete("/{trip_id}", status_code=204, responses=WRITE_ERRORS)
def delete_trip(trip_id: UUID, query: Annotated[DeleteRevision, Query()], owner: Owner, db: Database) -> Response:
    """Delete an owned trip using its current revision."""
    trips.delete_trip(db, owner.id, trip_id, query.revision)
    return Response(status_code=204)
