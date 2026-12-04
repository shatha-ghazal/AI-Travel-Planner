"""Add owner-scoped trips and versioned itineraries."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trips",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("destination", sa.String(200), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("travelers", sa.Integer(), nullable=False),
        sa.Column("budget", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("interests", sa.String(500)),
        sa.Column("lodging", sa.String(200)),
        sa.Column("transportation", sa.String(200)),
        sa.Column("itinerary", JSONB(), nullable=False),
        sa.Column("revision", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], name="fk_trips_owner_id", ondelete="CASCADE"),
        sa.CheckConstraint("length(btrim(destination)) > 0", name="ck_trips_destination"),
        sa.CheckConstraint("end_date - start_date BETWEEN 0 AND 365", name="ck_trips_dates"),
        sa.CheckConstraint("travelers BETWEEN 1 AND 100", name="ck_trips_travelers"),
        sa.CheckConstraint("budget BETWEEN 0 AND 9999999999.99", name="ck_trips_budget"),
        sa.CheckConstraint(
            "currency IN ('AED', 'AUD', 'CAD', 'CHF', 'CNY', 'EUR', 'GBP', 'INR', 'JPY', 'NZD', 'SAR', 'SGD', 'USD')",
            name="ck_trips_currency",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_trips_revision"),
        sa.CheckConstraint(
            "(jsonb_typeof(itinerary) = 'object' AND itinerary -> 'version' = '1'::jsonb "
            "AND CASE WHEN jsonb_typeof(itinerary -> 'days') = 'array' "
            "THEN jsonb_array_length(itinerary -> 'days') = end_date - start_date + 1 ELSE FALSE END) IS TRUE",
            name="ck_trips_itinerary",
        ),
    )
    op.create_index("ix_trips_owner_start_id", "trips", ["owner_id", "start_date", "id"])


def downgrade() -> None:
    op.drop_table("trips")
