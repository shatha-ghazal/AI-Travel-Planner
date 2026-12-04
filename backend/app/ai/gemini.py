import httpx2
from google import genai
from google.genai import errors, types
from google.genai.client import DebugConfig
from pydantic import SecretStr
from typing import Literal

from app.ai.contracts import Outcome, ProviderResponse, TokenUsage
from app.ai.errors import AIProviderError


def token_count(value: object) -> int | None:
    if type(value) is int and 0 <= value <= 2**63 - 1:
        return value
    return None


def extract_usage(metadata: types.GenerateContentResponseUsageMetadata | None) -> TokenUsage:
    if metadata is None:
        return TokenUsage()
    return TokenUsage(
        input_tokens=token_count(metadata.prompt_token_count),
        output_tokens=token_count(metadata.candidates_token_count),
        thought_tokens=token_count(metadata.thoughts_token_count),
        cached_input_tokens=token_count(metadata.cached_content_token_count),
        tool_input_tokens=token_count(metadata.tool_use_prompt_token_count),
        total_tokens=token_count(metadata.total_token_count),
    )


def classify_api_error(error: errors.APIError) -> Outcome:
    if error.code == 429 or error.status == "RESOURCE_EXHAUSTED":
        return Outcome.PROVIDER_QUOTA
    if error.code in (408, 504) or error.status == "DEADLINE_EXCEEDED":
        return Outcome.TIMEOUT
    envelope = error.details.get("error") if isinstance(error.details, dict) else None
    details = envelope.get("details", []) if isinstance(envelope, dict) else []
    if error.code in (401, 403) or (
        isinstance(details, list) and any(isinstance(item, dict) and item.get("reason") == "API_KEY_INVALID" for item in details)
    ):
        return Outcome.CREDENTIALS
    if error.code in (400, 422):
        return Outcome.REQUEST_REJECTED
    return Outcome.PROVIDER_ERROR


SAFE_API_STATUSES = frozenset({
    "ABORTED", "DEADLINE_EXCEEDED", "FAILED_PRECONDITION", "INTERNAL", "INVALID_ARGUMENT",
    "NOT_FOUND", "PERMISSION_DENIED", "RESOURCE_EXHAUSTED", "UNAUTHENTICATED",
    "UNAVAILABLE", "UNIMPLEMENTED", "UNKNOWN",
})


class GeminiFailure(AIProviderError):
    def __init__(
        self, outcome: Outcome,
        phase: Literal["upstream_api", "transport", "sdk", "response_extraction"],
        *, http_status: int | None = None, api_status: str | None = None,
    ):
        self.phase = phase
        self.http_status = http_status if type(http_status) is int and 100 <= http_status <= 599 else None
        self.api_status = api_status if isinstance(api_status, str) and api_status in SAFE_API_STATUSES else None
        super().__init__(outcome)


class GeminiProvider:
    name = "gemini"

    def __init__(
        self, model: str, api_key: SecretStr, timeout_ms: int, transport: httpx2.BaseTransport | None = None,
        *, server_deadline_seconds: int | None = None,
    ):
        self.model = model
        self._api_key = api_key
        self._http_options = types.HttpOptions(
            base_url="https://generativelanguage.googleapis.com", api_version="v1", timeout=timeout_ms,
            headers={"X-Server-Timeout": str(server_deadline_seconds)} if server_deadline_seconds is not None else None,
            retry_options=types.HttpRetryOptions(attempts=1),
            client_args={"trust_env": False, "follow_redirects": False,
                         **({"transport": transport} if transport is not None else {})},
        )

    def generate(self, prompt: str, schema: dict, max_output_tokens: int) -> ProviderResponse:
        try:
            with genai.Client(
                vertexai=False, api_key=self._api_key.get_secret_value(), http_options=self._http_options,
                debug_config=DebugConfig(client_mode=None, replays_directory=None, replay_id=None),
            ) as client:
                response = client.models.generate_content(
                    model=self.model, contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json", response_json_schema=schema,
                        max_output_tokens=max_output_tokens, candidate_count=1,
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL),
                    ),
                )
        except httpx2.TimeoutException:
            raise GeminiFailure(Outcome.TIMEOUT, "transport") from None
        except httpx2.TransportError:
            raise GeminiFailure(Outcome.CONNECTION, "transport") from None
        except errors.APIError as error:
            raise GeminiFailure(classify_api_error(error), "upstream_api",
                                http_status=error.code, api_status=error.status) from None
        except Exception:
            raise GeminiFailure(Outcome.SDK_ERROR, "sdk") from None

        try:
            usage = extract_usage(response.usage_metadata)
            if response.prompt_feedback and response.prompt_feedback.block_reason not in (None, "BLOCK_REASON_UNSPECIFIED"):
                raise AIProviderError(Outcome.REFUSED, usage)
            if not response.candidates:
                raise AIProviderError(Outcome.EMPTY, usage)
            candidate = response.candidates[0]
            if candidate.finish_reason == "MAX_TOKENS":
                raise AIProviderError(Outcome.TRUNCATED_OUTPUT, usage)
            if candidate.finish_reason not in (None, "STOP", "FINISH_REASON_UNSPECIFIED"):
                raise AIProviderError(Outcome.REFUSED, usage)
            parts = candidate.content.parts if candidate.content and candidate.content.parts else []
            return ProviderResponse("".join(part.text for part in parts if part.text and not part.thought), usage)
        except AIProviderError:
            raise
        except Exception:
            raise GeminiFailure(Outcome.PROVIDER_ERROR, "response_extraction") from None
