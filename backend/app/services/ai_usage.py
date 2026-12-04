from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.ai.contracts import Operation, Outcome, TokenUsage
from app.ai.errors import AIAccountError, AIQuotaError
from app.db.models import User
from app.models.ai_usage import AIUsageEvent

APP_LOCK_NAMESPACE = 71349025
PRICE_REFERENCE = "gemini-3.1-flash-lite-standard-text-2026-11-27"


def paid_equivalent(provider: str, model: str, usage: TokenUsage) -> Decimal | None:
    if provider != "gemini" or model != "gemini-3.1-flash-lite":
        return None
    input_tokens, output_tokens, thoughts = usage.input_tokens, usage.output_tokens, usage.thought_tokens
    if input_tokens is None or output_tokens is None or thoughts is None:
        return None
    if usage.cached_input_tokens != 0 or usage.tool_input_tokens != 0:
        return None
    return (Decimal(input_tokens) * Decimal("0.25") + Decimal(output_tokens + thoughts) * Decimal("1.50")) / Decimal(1000000)


def utc_now(db: Session) -> datetime:
    return db.execute(select(func.clock_timestamp())).scalar_one().astimezone(UTC)


class UsageAccounting:
    def __init__(self, sessions: sessionmaker[Session], account_limit: int, app_limit: int):
        self.sessions = sessions
        self.account_limit = account_limit
        self.app_limit = app_limit

    def reserve(self, account_id: UUID, provider: str, model: str, operation: Operation) -> UUID:
        with self.sessions.begin() as db:
            now = utc_now(db)
            day = now.date()
            # Every worker serializes quota admission for this UTC day only.
            db.execute(select(func.pg_advisory_xact_lock(APP_LOCK_NAMESPACE, day.toordinal())))
            account = db.scalar(select(User.id).where(User.id == account_id, User.is_active.is_(True)).with_for_update(read=True))
            if account is None:
                raise AIAccountError("An active account is required for AI requests.")
            total, personal = db.execute(
                select(func.count(), func.count().filter(AIUsageEvent.account_id == account_id))
                .where(AIUsageEvent.quota_date == day)
            ).one()
            if personal >= self.account_limit:
                raise AIQuotaError("account")
            if total >= self.app_limit:
                raise AIQuotaError("application")
            event = AIUsageEvent(
                account_id=account_id, provider=provider, model=model, operation=operation.value,
                requested_at=now, quota_date=day, outcome=Outcome.RESERVED.value,
            )
            db.add(event)
            db.flush()
            return event.id

    def finish(self, request_id: UUID, outcome: Outcome, duration_ms: int, usage: TokenUsage) -> None:
        with self.sessions.begin() as db:
            event = db.get(AIUsageEvent, request_id)
            if event is None or event.outcome != Outcome.RESERVED:
                raise RuntimeError("AI quota reservation is unavailable.")
            estimate = paid_equivalent(event.provider, event.model, usage)
            db.execute(
                update(AIUsageEvent).where(AIUsageEvent.id == request_id, AIUsageEvent.outcome == Outcome.RESERVED)
                .values(
                    **asdict(usage), outcome=outcome.value, duration_ms=duration_ms, usage_known=usage.known,
                    estimated_paid_usd=estimate, pricing_reference=PRICE_REFERENCE if estimate is not None else None,
                )
            )
