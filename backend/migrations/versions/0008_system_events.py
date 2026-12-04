"""Persist sanitized system events for administrator activity."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "system_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("component", sa.String(24), nullable=False),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("http_status", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("http_status BETWEEN 500 AND 599", name="ck_system_events_http_status"),
    )
    op.create_index("ix_system_events_occurred_at", "system_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_table("system_events")
