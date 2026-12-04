from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Text = Annotated[str, StringConstraints(min_length=1, max_length=300)]
URL = Annotated[str, StringConstraints(min_length=1, max_length=1500)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
RateValue = Annotated[Decimal, Field(gt=0, le=1_000_000, allow_inf_nan=False)]
Amount = Annotated[Decimal, Field(ge=0, le=100_000_000, allow_inf_nan=False)]


def safe_https(value: str, allowed_hosts: set[str] | None = None) -> str:
    if not isinstance(value, str) or any(
        char.isspace() or ord(char) < 32 or ord(char) == 127 or char in "\\<>" for char in value
    ):
        raise ValueError("Invalid source URL")
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.port is not None or url.netloc.endswith(":")
            or (allowed_hosts is not None and url.hostname not in allowed_hosts)):
        raise ValueError("Invalid source URL")
    return value


class Metadata(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class AttractionPhoto(Metadata):
    url: URL
    source_url: URL
    artist: Text
    license: Text
    license_url: URL

    @field_validator("url")
    @classmethod
    def image_host(cls, value: str) -> str:
        return safe_https(value, {"upload.wikimedia.org", "thumb.wikimedia.org"})

    @field_validator("source_url")
    @classmethod
    def commons_host(cls, value: str) -> str:
        return safe_https(value, {"commons.wikimedia.org"})

    @field_validator("license_url")
    @classmethod
    def license_host(cls, value: str) -> str:
        return safe_https(value, {"creativecommons.org", "www.creativecommons.org"})


class ExchangeRate(Metadata):
    currency: Currency
    rate: RateValue
    source: Literal["ECB via Frankfurter", "Same currency", "Free admission"]
    rate_date: date | None = None
    converted_on: date


class Admission(Metadata):
    status: Literal["fixed", "free", "starting", "variable", "unknown"]
    source_url: URL | None = None
    verified_on: date | None = None
    category: Text | None = None
    conditions: Text | None = None
    original_currency: Currency | None = None
    original_amount: Amount | None = None
    usd_per_person: Amount | None = None
    usd_group_total: Annotated[Decimal, Field(ge=0, le=10_000_000_000, allow_inf_nan=False)] | None = None
    group_travelers: Annotated[int, Field(ge=1, le=100)] | None = None
    usd_rate: ExchangeRate | None = None
    budget_rate: ExchangeRate | None = None

    @field_validator("source_url")
    @classmethod
    def official_link(cls, value: str | None) -> str | None:
        return safe_https(value) if value is not None else None


class AttractionDetails(Metadata):
    identity: Text
    photo: AttractionPhoto | None = None
    admission: Admission
    seal: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
