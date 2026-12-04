import json
import logging
from time import monotonic_ns
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.ai.contracts import AIProvider, AIRequest, AIResult, Operation, Outcome, T, TokenUsage
from app.ai.errors import AIConfigurationError, AIError, AIInputError, AIProviderError
from app.ai.fake import FakeProvider
from app.ai.gemini import GeminiFailure, GeminiProvider
from app.core.config import Settings
from app.services.ai_usage import UsageAccounting

logger = logging.getLogger(__name__)

ITINERARY_DIAGNOSTIC_FIELDS = frozenset({
    "version", "days", "date", "morning", "afternoon", "evening", "title", "category",
    "description", "expenses", "accommodation", "food", "transport", "activity", "other",
})
ITINERARY_DIAGNOSTIC_CATEGORIES = frozenset({"attraction", "activity", "dining", "transport"})
DIAGNOSTIC_RULES = frozenset({
    "missing", "extra_forbidden", "literal_error", "greater_than_equal", "less_than_equal",
    "string_type", "string_too_short", "string_too_long", "list_type", "too_short", "too_long",
    "model_type", "int_type", "json_invalid", "itinerary_date_coverage", "money_string_required",
    "money_format", "invalid_calendar_date", "invalid_date_format",
})


ASSISTANT_DIAGNOSTIC_FIELDS = ITINERARY_DIAGNOSTIC_FIELDS - {"version", "days"} | {"text", "proposal"}
ASSISTANT_PROPOSAL_RULES = frozenset({
    "proposal_without_selected_day", "proposal_date_mismatch",
    "empty_proposal_changes", "empty_proposal_expenses",
})


def assistant_validation_diagnostics(error: ValidationError) -> tuple[str, str]:
    reasons = set()
    fields = set()
    for issue in error.errors(include_input=False, include_context=False, include_url=False)[:8]:
        kind, path = issue["type"], issue["loc"]
        if kind in ASSISTANT_PROPOSAL_RULES:
            reason = kind
            if not path:
                path = ("proposal",)
        elif kind == "json_invalid":
            reason = "malformed_json"
        elif kind == "missing":
            reason = "required_field_missing"
        elif kind == "extra_forbidden":
            reason = "unexpected_property"
            path = path[:-1]
        elif path == ("text",) and kind == "string_too_long":
            reason = "text_too_long"
        elif path[:2] == ("proposal", "expenses"):
            reason = "invalid_expense_format"
        elif path[:2] == ("proposal", "date"):
            reason = "invalid_proposal_date"
        elif len(path) >= 2 and path[0] == "proposal" and path[1] in ("morning", "afternoon", "evening"):
            reason = "invalid_activity_structure"
        else:
            reason = "invalid_structure"
        field = ".".join(
            str(part) if type(part) is int and 0 <= part < 8 else
            part if isinstance(part, str) and part in ASSISTANT_DIAGNOSTIC_FIELDS else "*"
            for part in path[:6]
        ) or "$"
        reasons.add(reason)
        fields.add(f"{field}:{reason}")
    return ",".join(sorted(reasons)), ",".join(sorted(fields)) or "-"


def output_validation_diagnostics(error: ValidationError, operation: Operation) -> tuple[str, str]:
    if operation == Operation.ASSISTANT:
        return assistant_validation_diagnostics(error)
    reasons = set()
    details = set()
    for index, issue in enumerate(error.errors(include_input=False, include_url=False)):
        kind, path = issue["type"], issue["loc"]
        if (operation == Operation.ITINERARY and kind == "missing_daily_categories"
                and len(path) == 2 and path[0] == "days" and type(path[1]) is int and 0 <= path[1] < 30):
            categories = "+".join(part for part in sorted(ITINERARY_DIAGNOSTIC_CATEGORIES)
                                  if part in issue.get("ctx", {}).get("missing_categories", ()))
            reasons.add(kind)
            details.add(f"days.{path[1]}:{kind}[{categories}]")
            continue
        if index >= 8:
            continue
        if kind == "json_invalid":
            reason = "malformed_json"
        elif kind == "itinerary_date_coverage":
            reason = "date_coverage"
        elif kind == "missing":
            reason = "required_field_missing"
        elif operation == Operation.ITINERARY and len(path) >= 3 and path[0] == "days":
            reason = {"date": "invalid_date", "expenses": "invalid_expenses"}.get(path[2], "invalid_day")
        else:
            reason = "invalid_structure"
        reasons.add(reason)
        if operation == Operation.ITINERARY:
            if kind == "extra_forbidden":
                path = path[:-1]
            field = ".".join(
                str(part) if type(part) is int and 0 <= part < 366 else
                part if isinstance(part, str) and part in ITINERARY_DIAGNOSTIC_FIELDS else "*"
                for part in path[:6]
            ) or "$"
            rule = kind if kind in DIAGNOSTIC_RULES else reason
            details.add(f"{field}:{rule}")
    return ",".join(sorted(reasons)), ",".join(sorted(details)) or "-"


def configured_provider(
    settings: Settings, *, timeout_ms: int | None = None, server_deadline_seconds: int | None = None,
) -> AIProvider:
    if settings.ai_provider == "fake":
        return FakeProvider()
    if not settings.ai_gemini_api_key or not settings.ai_gemini_api_key.get_secret_value().strip():
        raise AIConfigurationError("Gemini credentials are not configured.")
    if not settings.ai_gemini_free_tier_confirmed:
        raise AIConfigurationError("Confirm that the Gemini project is on the free tier first.")
    return GeminiProvider(settings.ai_gemini_model, settings.ai_gemini_api_key,
                          timeout_ms or settings.ai_timeout_ms, server_deadline_seconds=server_deadline_seconds)


class AIService:
    def __init__(self, settings: Settings, sessions: sessionmaker[Session], provider: AIProvider | None = None):
        self.settings = settings
        self.provider = provider
        self.accounting = UsageAccounting(sessions, settings.ai_account_daily_limit, settings.ai_app_daily_limit)

    def run(self, account_id: UUID, request: AIRequest[T]) -> AIResult[T]:
        itinerary = request.operation == Operation.ITINERARY
        settings = self.settings
        assistant = request.operation == Operation.ASSISTANT
        timeout = settings.ai_itinerary_timeout_ms if itinerary else settings.ai_timeout_ms
        server_deadline = None
        if assistant:
            timeout = settings.ai_assistant_timeout_ms
            server_deadline = settings.ai_assistant_server_deadline_seconds
        output_tokens = settings.ai_itinerary_max_output_tokens if itinerary else settings.ai_max_output_tokens
        output_bytes = settings.ai_itinerary_max_output_bytes if itinerary else settings.ai_max_output_bytes
        provider = self.provider if self.provider is not None else configured_provider(
            settings, timeout_ms=timeout, server_deadline_seconds=server_deadline,
        )
        schema = request.provider_schema if request.provider_schema is not None else request.schema.model_json_schema()
        try:
            size = len(request.prompt.encode("utf-8")) + len(json.dumps(schema, ensure_ascii=False).encode("utf-8"))
        except UnicodeEncodeError:
            raise AIInputError("The AI request contains invalid Unicode.") from None
        if not request.prompt.strip() or size > self.settings.ai_max_input_bytes:
            raise AIInputError("The AI request is empty or exceeds the input limit.")
        try:
            request_id = self.accounting.reserve(account_id, provider.name, provider.model, request.operation)
        except SQLAlchemyError:
            raise AIError("AI quota accounting is unavailable.") from None

        started = monotonic_ns()
        outcome = Outcome.INTERRUPTED
        usage = TokenUsage()
        phase = "provider_call"
        validation_reason, validation_fields = None, "-"
        try:
            response = provider.generate(request.prompt, schema, output_tokens)
            phase = "validation"
            usage = response.usage
            if not response.text.strip():
                raise AIProviderError(Outcome.EMPTY, usage)
            try:
                if len(response.text.encode("utf-8")) > output_bytes:
                    validation_reason = "response_too_large"
                    raise AIProviderError(Outcome.INVALID_OUTPUT, usage)
                content = request.schema.model_validate_json(
                    response.text, strict=True, context=request.validation_context,
                )
            except UnicodeEncodeError:
                validation_reason = "invalid_unicode"
                raise AIProviderError(Outcome.INVALID_OUTPUT, usage) from None
            except ValidationError as error:
                validation_reason, validation_fields = output_validation_diagnostics(error, request.operation)
                raise AIProviderError(Outcome.INVALID_OUTPUT, usage) from None
            outcome = Outcome.SUCCESS
            return AIResult(request_id=request_id, content=content, usage=usage)
        except AIProviderError as error:
            outcome, usage = error.outcome, error.usage
            provenance = error if isinstance(error, GeminiFailure) else None
            logger.warning(
                "%s request_id=%s operation=%s outcome=%s phase=%s upstream_http=%s upstream_status=%s reason=%s fields=%s",
                "AI output rejected" if validation_reason else "AI request failed",
                request_id, request.operation.value, outcome.value, provenance.phase if provenance else phase,
                provenance.http_status if provenance and provenance.http_status is not None else "-",
                provenance.api_status if provenance and provenance.api_status else "-",
                validation_reason or "-", validation_fields,
            )
            raise
        except Exception:
            outcome = Outcome.PROVIDER_ERROR
            logger.warning("AI request failed request_id=%s operation=%s outcome=%s phase=service_exception step=%s",
                           request_id, request.operation.value, outcome.value, phase)
            raise AIProviderError(outcome, usage) from None
        finally:
            try:
                self.accounting.finish(request_id, outcome, (monotonic_ns() - started) // 1000000, usage)
            except (RuntimeError, SQLAlchemyError):
                raise AIError("AI usage accounting is unavailable.") from None
