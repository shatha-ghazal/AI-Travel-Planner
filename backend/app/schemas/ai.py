from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.profile import SUPPORTED_CURRENCIES
from app.schemas.trip import Money, OptionalNote, RequiredText, TripDate, clean_text


class ExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)
    text: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class ExtractedFields(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    destination: RequiredText | None = None
    start_date: TripDate | None = None
    end_date: TripDate | None = None
    duration_days: Annotated[int, Field(ge=1, le=366)] | None = None
    travelers: Annotated[int, Field(ge=1, le=100)] | None = None
    budget: Money | None = None
    currency: str | None = None
    interests: Annotated[str, StringConstraints(min_length=1, max_length=500), BeforeValidator(clean_text)] | None = None
    lodging: OptionalNote | None = None
    transportation: OptionalNote | None = None

    @model_validator(mode="after")
    def validate_trip(self):
        if self.currency is not None and self.currency not in SUPPORTED_CURRENCIES:
            raise ValueError("Unsupported currency")
        if self.start_date and self.end_date and not 0 <= (self.end_date - self.start_date).days <= 365:
            raise ValueError("Invalid date range")
        return self


class ExtractResponse(BaseModel):
    fields: ExtractedFields
    ambiguous_fields: list[str]
