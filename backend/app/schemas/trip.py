import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, computed_field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.schemas.attractions import AttractionDetails
from app.schemas.budget import TripBudget
from app.schemas.profile import SUPPORTED_CURRENCIES
from app.services.budget import calculate_budget

MONEY_PATTERN = r"^[0-9]{1,10}(\.[0-9]{1,2})?$"
DATE_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
CENT = Decimal("0.01")
MAX_MONEY = Decimal("9999999999.99")
MAX_REVISION = 2**63 - 1


def validate_money(value: object) -> Decimal:
    if isinstance(value, str) and re.fullmatch(MONEY_PATTERN, value):
        value = Decimal(value)
    if isinstance(value, Decimal) and value.is_finite() and 0 <= value <= MAX_MONEY:
        rounded = value.quantize(CENT)
        if rounded == value:
            return rounded
    code = "money_format" if isinstance(value, (str, Decimal)) else "money_string_required"
    raise PydanticCustomError(code, "Use a nonnegative decimal string with at most two fractional digits")


def validate_date(value: object) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and re.fullmatch(DATE_PATTERN, value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise PydanticCustomError("invalid_calendar_date", "Use an existing calendar date") from None
    raise PydanticCustomError("invalid_date_format", "Use an ISO calendar date (YYYY-MM-DD)")


def clean_text(value: object) -> object:
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError("Remove null characters")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise ValueError("Use valid Unicode text") from None
        return value.strip()
    return value


MoneyText = Annotated[str, StringConstraints(pattern=MONEY_PATTERN)]
DateText = Annotated[str, StringConstraints(pattern=DATE_PATTERN)]
Money = Annotated[Decimal, BeforeValidator(validate_money, json_schema_input_type=MoneyText)]
TripDate = Annotated[date, BeforeValidator(validate_date, json_schema_input_type=DateText)]
RequiredText = Annotated[str, StringConstraints(min_length=1, max_length=200), BeforeValidator(clean_text)]
OptionalNote = Annotated[str, StringConstraints(max_length=200), BeforeValidator(clean_text)]


class TripSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ActivityContent(TripSchema):
    title: RequiredText
    category: Literal["attraction", "activity", "dining", "transport"]
    description: Annotated[str, StringConstraints(max_length=500), BeforeValidator(clean_text)] | None = None


class Activity(ActivityContent):
    attraction: AttractionDetails | None = Field(default=None, exclude_if=lambda value: value is None)


class DailyExpenses(TripSchema):
    accommodation: Money = Decimal("0.00")
    food: Money = Decimal("0.00")
    transport: Money = Decimal("0.00")
    activity: Money = Decimal("0.00")
    other: Money = Decimal("0.00")


class ItineraryDay(TripSchema):
    date: TripDate
    morning: Annotated[list[Activity], Field(max_length=8)]
    afternoon: Annotated[list[Activity], Field(max_length=8)]
    evening: Annotated[list[Activity], Field(max_length=8)]
    expenses: DailyExpenses = Field(default_factory=DailyExpenses)


class Itinerary(TripSchema):
    version: Annotated[int, Field(strict=True, ge=1, le=1)]
    days: Annotated[list[ItineraryDay], Field(min_length=1, max_length=366)]
    generation_source: Literal["fake", "gemini"] | None = None


class TripFields(TripSchema):
    destination: RequiredText
    start_date: TripDate
    end_date: TripDate
    travelers: Annotated[int, Field(strict=True, ge=1, le=100)]
    budget: Money
    currency: Annotated[str, StringConstraints(min_length=3, max_length=3), BeforeValidator(clean_text)]
    interests: Annotated[str, StringConstraints(max_length=500), BeforeValidator(clean_text)] | None = None
    lodging: OptionalNote | None = None
    transportation: OptionalNote | None = None

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        if value.upper() not in SUPPORTED_CURRENCIES:
            raise ValueError("Choose a supported currency")
        return value.upper()

    @model_validator(mode="after")
    def validate_travel_dates(self) -> Self:
        if not 0 <= (self.end_date - self.start_date).days <= 365:
            raise ValueError("Travel dates must span 1–366 inclusive days")
        return self


class TripCreate(TripFields):
    itinerary: Itinerary

    @model_validator(mode="after")
    def validate_itinerary_dates(self) -> Self:
        validate_date_coverage(self.itinerary.days, self.start_date, self.end_date)
        return self


def validate_date_coverage(days: list[ItineraryDay], start: date, end: date) -> None:
    if [day.date.toordinal() for day in days] != list(range(start.toordinal(), end.toordinal() + 1)):
        raise ValueError("Provide exactly one itinerary day per travel date in chronological order")


class TripUpdate(TripCreate):
    revision: Annotated[int, Field(strict=True, ge=1, le=MAX_REVISION - 1)]


class TripSummary(TripFields):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    revision: int
    created_at: datetime
    updated_at: datetime


class TripDetail(TripSummary):
    itinerary: Itinerary

    @computed_field
    @property
    def budget_summary(self) -> TripBudget:
        return calculate_budget(self.currency, self.budget, self.itinerary, self.travelers)


class TripPage(TripSchema):
    limit: Annotated[int, Field(ge=1, le=100)] = 20
    offset: Annotated[int, Field(ge=0, le=MAX_REVISION)] = 0


class DeleteRevision(TripSchema):
    revision: Annotated[int, Field(ge=1, le=MAX_REVISION)]
