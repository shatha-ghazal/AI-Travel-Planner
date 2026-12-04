from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV,
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr | None = None
    database_connection_mode: Literal["local", "neon_pooled", "neon_direct"] = "local"
    auth_jwt_secret: SecretStr | None = None
    auth_origins: tuple[str, ...] = ("http://127.0.0.1:5173", "http://127.0.0.1:8000")
    auth_cookie_secure: bool = False
    attraction_lookups_enabled: bool = True
    wikimedia_contact: str | None = Field(default=None, pattern=r"^[!-~]{3,180}$")
    ai_provider: Literal["fake", "gemini"] = "fake"
    ai_gemini_model: Literal["gemini-3.1-flash-lite"] = "gemini-3.1-flash-lite"
    ai_gemini_api_key: SecretStr | None = None
    ai_gemini_free_tier_confirmed: bool = False
    ai_timeout_ms: int = Field(default=15000, ge=100, le=60000)
    ai_assistant_server_deadline_seconds: int = Field(default=25, ge=1, lt=60)
    ai_assistant_timeout_ms: int = Field(default=30000, ge=100, le=60000)
    ai_max_input_bytes: int = Field(default=24000, ge=256, le=1000000)
    ai_max_output_bytes: int = Field(default=32000, ge=256, le=1000000)
    ai_max_output_tokens: int = Field(default=2048, ge=1, le=65536)
    ai_itinerary_timeout_ms: int = Field(default=60000, ge=100, le=60000)
    ai_itinerary_max_output_bytes: int = Field(default=128000, ge=64000, le=1000000)
    ai_itinerary_max_output_tokens: int = Field(default=16384, ge=12000, le=65536)
    ai_account_daily_limit: int = Field(default=50, ge=1, le=1000000)
    ai_app_daily_limit: int = Field(default=300, ge=1, le=1000000)

    @model_validator(mode="after")
    def validate_assistant_timeouts(self) -> "Settings":
        if self.ai_assistant_timeout_ms <= self.ai_assistant_server_deadline_seconds * 1000:
            raise ValueError("The assistant transport timeout must exceed its server deadline")
        return self

    @field_validator("auth_jwt_secret")
    @classmethod
    def validate_signing_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value().encode()) < 32:
            raise ValueError("Use a randomly generated signing secret of at least 32 bytes")
        return value

    @model_validator(mode="after")
    def validate_auth_origins(self) -> "Settings":
        for origin in self.auth_origins:
            url = urlsplit(origin)
            expected_scheme = "https" if self.auth_cookie_secure else "http"
            if (
                url.scheme != expected_scheme or not url.hostname or url.username is not None
                or origin != f"{url.scheme}://{url.netloc}"
                or (not self.auth_cookie_secure and url.hostname not in {"localhost", "127.0.0.1", "::1"})
            ):
                raise ValueError("Configure exact HTTPS origins with secure cookies, or HTTP loopback origins for local development")
        if not self.auth_origins:
            raise ValueError("Configure at least one allowed authentication origin")
        return self

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            try:
                url = make_url(value.get_secret_value())
                if url.drivername in {"postgresql", "postgresql+psycopg"} and url.database:
                    return value
            except (ArgumentError, ValueError):
                pass
            raise ValueError("Specify a PostgreSQL URL with a database name")
        return value

    @model_validator(mode="after")
    def validate_cloud_database(self) -> "Settings":
        if self.database_connection_mode == "local":
            return self
        url = self.sqlalchemy_url()
        host = url.host if url is not None else None
        pooled = self.database_connection_mode == "neon_pooled"
        if (
            not url or not host or not host.endswith(".neon.tech")
            or host.split(".", 1)[0].endswith("-pooler") != pooled
            or url.port not in (None, 5432) or not url.username or not url.password
            or not set(url.query) <= {"sslmode", "sslrootcert", "channel_binding"}
            or url.query.get("sslmode") != "verify-full"
            or url.query.get("sslrootcert") != "system"
            or url.query.get("channel_binding", "require") != "require"
        ):
            raise ValueError("Use the configured Neon endpoint type with verified TLS and the system trust store")
        return self

    def sqlalchemy_url(self) -> URL | None:
        if self.database_url is None:
            return None
        return make_url(self.database_url.get_secret_value()).set(drivername="postgresql+psycopg")
