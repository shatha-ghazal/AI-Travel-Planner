from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base


class Trip(Base):
    __tablename__ = "trips"
    __table_args__ = (
        CheckConstraint("length(btrim(destination)) > 0", name="ck_trips_destination"),
        CheckConstraint("end_date - start_date BETWEEN 0 AND 365", name="ck_trips_dates"),
        CheckConstraint("travelers BETWEEN 1 AND 100", name="ck_trips_travelers"),
        CheckConstraint("budget BETWEEN 0 AND 9999999999.99", name="ck_trips_budget"),
        CheckConstraint(
            "currency IN ('AED', 'AUD', 'CAD', 'CHF', 'CNY', 'EUR', 'GBP', 'INR', 'JPY', 'NZD', 'SAR', 'SGD', 'USD')",
            name="ck_trips_currency",
        ),
        CheckConstraint("revision >= 1", name="ck_trips_revision"),
        CheckConstraint(
            "(jsonb_typeof(itinerary) = 'object' AND itinerary -> 'version' = '1'::jsonb "
            "AND CASE WHEN jsonb_typeof(itinerary -> 'days') = 'array' "
            "THEN jsonb_array_length(itinerary -> 'days') = end_date - start_date + 1 ELSE FALSE END) IS TRUE",
            name="ck_trips_itinerary",
        ),
        Index("ix_trips_owner_start_id", "owner_id", "start_date", "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", name="fk_trips_owner_id", ondelete="CASCADE"))
    destination: Mapped[str] = mapped_column(String(200))
    start_date: Mapped[date]
    end_date: Mapped[date]
    travelers: Mapped[int]
    budget: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3))
    interests: Mapped[str | None] = mapped_column(String(500))
    lodging: Mapped[str | None] = mapped_column(String(200))
    transportation: Mapped[str | None] = mapped_column(String(200))
    itinerary: Mapped[dict] = mapped_column(JSONB)
    revision: Mapped[int] = mapped_column(BigInteger, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
