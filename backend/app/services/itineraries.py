from datetime import date
from decimal import Decimal
from itertools import cycle
from typing import Annotated, Self
from uuid import UUID

from pydantic import Field, ValidationInfo, model_validator
from pydantic.json_schema import SkipJsonSchema
from pydantic_core import PydanticCustomError

from app.ai.contracts import AIRequest, Operation, ProviderResponse
from app.ai.errors import AIInputError
from app.ai.fake import FakeProvider
from app.ai.offline_destinations import ATTRACTION_HIGHLIGHTS, offline_destination
from app.ai.prompts.itinerary import itinerary_prompt
from app.ai.schema import compact_provider_schema
from app.core.config import Settings
from app.schemas.budget import TripBudget
from app.schemas.trip import (
    MAX_REVISION, Activity, DailyExpenses, Itinerary, ItineraryDay, Money, RequiredText,
    TripFields, TripSchema, validate_date_coverage,
)

MAX_GENERATION_DAYS = 30


class ItineraryDurationError(AIInputError):
    pass


class OfflineDestinationError(AIInputError):
    pass


class NewItinerary(TripSchema):
    trip: TripFields


class RegenerateItinerary(TripSchema):
    trip_id: UUID
    revision: Annotated[int, Field(strict=True, ge=1, le=MAX_REVISION - 1)]


class ItineraryPreview(TripSchema):
    itinerary: Itinerary
    budget_summary: TripBudget


class GeneratedActivity(Activity):
    attraction: SkipJsonSchema[None] = Field(default=None, exclude=True)
    description: RequiredText


class GeneratedExpenses(DailyExpenses):
    accommodation: Money
    food: Money
    transport: Money
    activity: Money
    other: Money


ActivityBlock = Annotated[list[GeneratedActivity], Field(min_length=1, max_length=3)]


class GeneratedDay(ItineraryDay):
    morning: ActivityBlock
    afternoon: ActivityBlock
    evening: ActivityBlock
    expenses: GeneratedExpenses

    @model_validator(mode="after")
    def validate_suggestions(self) -> Self:
        categories = {activity.category for activity in self.morning + self.afternoon + self.evening}
        missing = {"attraction", "transport", "dining"} - categories
        if missing:
            raise PydanticCustomError(
                "missing_daily_categories", "Include daily attraction, dining, and transportation suggestions",
                {"missing_categories": sorted(missing)},
            )
        return self


class GeneratedItinerary(TripSchema):
    version: Annotated[int, Field(strict=True, ge=1, le=1)]
    days: Annotated[list[GeneratedDay], Field(min_length=1, max_length=MAX_GENERATION_DAYS)]

    @model_validator(mode="after")
    def validate_dates(self, info: ValidationInfo) -> Self:
        if info.context:
            try:
                validate_date_coverage(self.days, info.context["start"], info.context["end"])
            except ValueError:
                raise PydanticCustomError(
                    "itinerary_date_coverage", "Provide exactly one itinerary day per travel date in chronological order",
                ) from None
        return self


def fake_itinerary(trip: TripFields) -> GeneratedItinerary:
    destination = offline_destination(trip.destination)
    if destination is None:
        raise OfflineDestinationError("The offline demo supports London, Paris, Kyoto, Dubai, and Abu Dhabi.")

    days = (trip.end_date - trip.start_date).days + 1
    interests = (trip.interests or "").casefold()
    lodging = (trip.lodging or "").casefold()
    transport = (trip.transportation or "").casefold()
    accommodation = 25 if "hostel" in lodging else 70 if "hotel" in lodging else 40
    food = Decimal(f"{12 * trip.travelers}.01")
    transit_cost = 0 if "walk" in transport else 15 if "taxi" in transport else 5
    transit = destination.transit
    if "walk" in transport:
        transit = "Walking in public areas"
    elif "taxi" in transport:
        transit = "Local taxis"
    budget_per_day = trip.budget / days
    paid_cost = 15 * trip.travelers
    can_include_paid = budget_per_day >= accommodation + food + transit_cost + paid_cost

    groups = [
        (destination.history, "Explore the public exterior or surroundings and look for local architectural details."),
        (destination.museums, "Look for exhibits or public displays that illuminate local culture. Check admission."),
        (destination.outdoors, "Explore the outdoor setting and check public access before visiting."),
    ]
    if any(term in interests for term in ("museum", "art", "exhibit")):
        groups.insert(0, groups.pop(1))
    elif any(term in interests for term in ("park", "garden", "nature", "outdoor")):
        groups.insert(0, groups.pop(2))

    # Visit each listed place before revisiting, and include the paid rotation only within budget.
    choices = [(name, description, False) for names, description in groups for name in names]
    if can_include_paid:
        paid = [(name, "Explore its architecture or collections and check admission independently.", True)
                for name in destination.paid]
        for index, place in enumerate(paid):
            choices.insert(index * 3 + 1, place)

    itinerary_days = []
    for index, (name, description, paid) in zip(range(days), cycle(choices)):
        description = ATTRACTION_HIGHLIGHTS.get(name, description)
        if index >= len(choices):
            description = "Optional revisit for a closer look. " + description
        itinerary_days.append(GeneratedDay(
            date=date.fromordinal(trip.start_date.toordinal() + index),
            morning=[GeneratedActivity(title=name, category="attraction", description=description)],
            afternoon=[GeneratedActivity(title=transit, category="transport",
                                         description="Check local options for the entire group.")],
            evening=[GeneratedActivity(title=destination.cuisine, category="dining",
                                       description="Look for a casual venue serving these local dishes.")],
            expenses=GeneratedExpenses(accommodation=str(accommodation), food=food, transport=str(transit_cost),
                                       activity=str(paid_cost if paid else 3), other="0.00"),
        ))
    return GeneratedItinerary(version=1, days=itinerary_days)


def prepare_itinerary(trip: TripFields, settings: Settings) -> tuple[AIRequest[GeneratedItinerary], FakeProvider | None]:
    days = (trip.end_date - trip.start_date).days + 1
    if not 1 <= days <= MAX_GENERATION_DAYS:
        raise ItineraryDurationError(f"AI itineraries support 1 to {MAX_GENERATION_DAYS} inclusive days.")
    request = AIRequest(
        Operation.ITINERARY, itinerary_prompt(trip), GeneratedItinerary,
        validation_context={"start": trip.start_date, "end": trip.end_date},
        provider_schema=compact_provider_schema(GeneratedItinerary.model_json_schema()) if settings.ai_provider == "gemini" else None,
    )
    fake = FakeProvider(ProviderResponse(fake_itinerary(trip).model_dump_json())) if settings.ai_provider == "fake" else None
    return request, fake
