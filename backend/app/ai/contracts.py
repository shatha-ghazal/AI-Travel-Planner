from dataclasses import dataclass, field
from enum import StrEnum
from typing import Generic, Protocol, TypeVar
from uuid import UUID

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class Operation(StrEnum):
    EXTRACT = "extract"
    ITINERARY = "itinerary"
    ASSISTANT = "assistant"
    SMOKE = "smoke"


class Outcome(StrEnum):
    RESERVED = "reserved"
    SUCCESS = "success"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    PROVIDER_QUOTA = "provider_quota"
    CREDENTIALS = "credentials"
    REFUSED = "refused"
    EMPTY = "empty"
    INVALID_OUTPUT = "invalid_output"
    TRUNCATED_OUTPUT = "truncated_output"
    REQUEST_REJECTED = "request_rejected"
    SDK_ERROR = "sdk_error"
    PROVIDER_ERROR = "provider_error"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    thought_tokens: int | None = None
    cached_input_tokens: int | None = None
    tool_input_tokens: int | None = None
    total_tokens: int | None = None

    @property
    def known(self) -> bool:
        return self.input_tokens is not None and self.output_tokens is not None


@dataclass(frozen=True)
class AIRequest(Generic[T]):
    operation: Operation
    prompt: str = field(repr=False)
    schema: type[T]
    validation_context: dict | None = field(default=None, repr=False)
    provider_schema: dict | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ProviderResponse:
    text: str = field(repr=False)
    usage: TokenUsage = TokenUsage()


@dataclass(frozen=True)
class AIResult(Generic[T]):
    request_id: UUID
    content: T = field(repr=False)
    usage: TokenUsage


class AIProvider(Protocol):
    name: str
    model: str

    def generate(self, prompt: str, schema: dict, max_output_tokens: int) -> ProviderResponse: ...
