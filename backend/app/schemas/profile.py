from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

SUPPORTED_CURRENCIES = frozenset("AED AUD CAD CHF CNY EUR GBP INR JPY NZD SAR SGD USD".split())


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    name: Annotated[str, StringConstraints(max_length=100)] | None = None
    interests: Annotated[str, StringConstraints(max_length=500)] | None = None
    currency: Annotated[str, StringConstraints(max_length=3)] | None = None
    lodging: Annotated[str, StringConstraints(max_length=200)] | None = None
    transportation: Annotated[str, StringConstraints(max_length=200)] | None = None

    @field_validator("name", "interests", "currency", "lodging", "transportation", mode="before")
    @classmethod
    def normalize(cls, value: object) -> object:
        if isinstance(value, str):
            if "\x00" in value:
                raise ValueError("Remove null characters")
            return value.strip() or None
        return value

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if value.upper() not in SUPPORTED_CURRENCIES:
            raise ValueError("Choose a supported currency")
        return value.upper()


class Profile(ProfileUpdate):
    model_config = ConfigDict(from_attributes=True)
