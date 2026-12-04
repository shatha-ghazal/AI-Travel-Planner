from uuid import UUID, uuid4

from sqlalchemy import Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models import Base


class Destination(Base):
    __tablename__ = "destinations"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200))
    recommendation: Mapped[str] = mapped_column(String(500))


Index("uq_destinations_name_ci", func.lower(Destination.name), unique=True)
