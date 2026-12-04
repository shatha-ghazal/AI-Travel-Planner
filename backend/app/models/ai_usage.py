from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base


class AIUsageEvent(Base):
    __tablename__ = "ai_usage_events"
    __table_args__ = (
        Index("ix_ai_usage_quota_date_account", "quota_date", "account_id"),
        CheckConstraint("duration_ms >= 0", name="ck_ai_usage_duration"),
        CheckConstraint("estimated_paid_usd >= 0", name="ck_ai_usage_cost"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", name="fk_ai_usage_account", ondelete="SET NULL")
    )
    quota_date: Mapped[date]
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(100))
    operation: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(32))
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    thought_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cached_input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    tool_input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    total_tokens: Mapped[int | None] = mapped_column(BigInteger)
    usage_known: Mapped[bool] = mapped_column(server_default=false())
    estimated_paid_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    pricing_reference: Mapped[str | None] = mapped_column(String(100))
