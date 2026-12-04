from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request

from app.ai.contracts import Outcome
from app.ai.errors import AIAccountError, AIError, AIInputError, AIProviderError, AIQuotaError
from app.ai.extract import grounded_response, prepare_extraction
from app.ai.service import AIService
from app.auth.dependencies import Database, active_user, unauthorized
from app.db.models import User
from app.schemas.ai import ExtractRequest, ExtractResponse
from app.schemas.trip import Itinerary, TripFields
from app.services.budget import calculate_budget
from app.services.itineraries import (
    ItineraryDurationError, ItineraryPreview, NewItinerary, OfflineDestinationError,
    RegenerateItinerary, prepare_itinerary,
)
from app.services.trips import get_trip

AI_PATH = "/api/v1/ai"
router = APIRouter(prefix=AI_PATH, tags=["AI"])


@router.post("/extract", responses={
    401: {"description": "Active account required"},
    422: {"description": "Invalid input or provider refusal"},
    429: {"description": "Account, application, or provider quota exhausted"},
    502: {"description": "Invalid provider response"},
    503: {"description": "Extraction service unavailable"},
    504: {"description": "Provider timeout"},
})
def extract_trip(
    payload: ExtractRequest, request: Request, user: Annotated[User, Depends(active_user)], db: Database,
) -> ExtractResponse:
    """Extract explicitly stated trip facts for review without saving a trip."""
    settings = request.app.state.settings
    account_id = user.id
    db.rollback()  # Release the authentication read transaction before provider work.
    try:
        source, ai_request, fake = prepare_extraction(payload.text, settings.ai_provider == "fake")
        service = AIService(settings, request.app.state.session_factory, fake)
        result = service.run(account_id, ai_request)
        return grounded_response(source, result.content)
    except AIInputError:
        raise HTTPException(422, "Review the trip text, dates, budget, currency, travelers, and duration.") from None
    except AIAccountError:
        raise unauthorized() from None
    except AIQuotaError:
        raise HTTPException(429, "The daily extraction limit was reached.") from None
    except AIProviderError as failure:
        status, message = {
            Outcome.TIMEOUT: (504, "Extraction timed out."),
            Outcome.REFUSED: (422, "The request could not be processed."),
            Outcome.PROVIDER_QUOTA: (429, "The extraction provider is temporarily at capacity."),
            Outcome.CREDENTIALS: (503, "Extraction is temporarily unavailable."),
            Outcome.CONNECTION: (503, "Extraction is temporarily unavailable."),
        }.get(failure.outcome, (502, "The provider returned an unusable result."))
        raise HTTPException(status, message) from None
    except AIError:
        raise HTTPException(503, "Extraction is temporarily unavailable.") from None


@router.post("/itineraries", responses={
    401: {"description": "Active account required"},
    404: {"description": "Saved trip not found"},
    409: {"description": "Saved trip revision changed"},
    422: {"description": "Invalid input, generation capacity exceeded, or provider refusal"},
    429: {"description": "Account, application, or provider quota exhausted"},
    502: {"description": "Invalid provider response"},
    503: {"description": "Itinerary service unavailable"},
    504: {"description": "Provider timeout"},
})
def generate_itinerary(
    payload: NewItinerary | RegenerateItinerary, request: Request,
    user: Annotated[User, Depends(active_user)], db: Database,
) -> ItineraryPreview:
    """Generate a reviewable itinerary from planner inputs or an owned saved revision."""
    settings = request.app.state.settings
    account_id = user.id
    if isinstance(payload, RegenerateItinerary):
        saved = get_trip(db, account_id, payload.trip_id)
        if saved.revision != payload.revision:
            raise HTTPException(409, "Trip changed. Reload it and try again.")
        trip = TripFields.model_validate(saved.model_dump(include=set(TripFields.model_fields)))
    else:
        trip = payload.trip
    db.rollback()
    try:
        ai_request, fake = prepare_itinerary(trip, settings)
        service = AIService(settings, request.app.state.session_factory, fake)
        result = service.run(account_id, ai_request)
        itinerary = Itinerary(
            version=result.content.version, days=result.content.days, generation_source=settings.ai_provider,
        )
        return ItineraryPreview(
            itinerary=itinerary, budget_summary=calculate_budget(trip.currency, trip.budget, itinerary),
        )
    except ItineraryDurationError as failure:
        raise HTTPException(422, {"code": "itinerary_duration", "message": str(failure)}) from None
    except OfflineDestinationError as failure:
        raise HTTPException(422, {"code": "offline_destination", "message": str(failure)}) from None
    except AIInputError:
        raise HTTPException(422, "Trip details exceed AI input capacity. Shorten the preferences or use manual planning.") from None
    except AIAccountError:
        raise unauthorized() from None
    except AIQuotaError:
        raise HTTPException(429, "The daily AI request limit was reached.") from None
    except AIProviderError as failure:
        status, message = {
            Outcome.TIMEOUT: (504, "Itinerary generation timed out."),
            Outcome.REFUSED: (422, "The provider could not fulfill this itinerary request."),
            Outcome.PROVIDER_QUOTA: (429, "The itinerary provider is temporarily at capacity."),
            Outcome.CREDENTIALS: (503, "Itinerary generation is temporarily unavailable."),
            Outcome.CONNECTION: (503, "Itinerary generation is temporarily unavailable."),
        }.get(failure.outcome, (502, "The provider returned an unusable itinerary."))
        raise HTTPException(status, message) from None
    except AIError:
        raise HTTPException(503, "Itinerary generation is temporarily unavailable.") from None
