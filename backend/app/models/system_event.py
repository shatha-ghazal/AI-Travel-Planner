from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, SmallInteger, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base


class SystemEvent(Base):
    __tablename__ = "system_events"
    __table_args__ = (CheckConstraint("http_status BETWEEN 500 AND 599", name="ck_system_events_http_status"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    component: Mapped[str] = mapped_column(String(24))
    code: Mapped[str] = mapped_column(String(32))
    http_status: Mapped[int] = mapped_column(SmallInteger)
