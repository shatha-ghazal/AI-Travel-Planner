"""Add append-only AI request reservations and sanitized usage accounting."""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_usage_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid()),
        sa.Column("quota_date", sa.Date(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("operation", sa.String(32), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("duration_ms", sa.BigInteger()),
        sa.Column("input_tokens", sa.BigInteger()),
        sa.Column("output_tokens", sa.BigInteger()),
        sa.Column("thought_tokens", sa.BigInteger()),
        sa.Column("cached_input_tokens", sa.BigInteger()),
        sa.Column("tool_input_tokens", sa.BigInteger()),
        sa.Column("total_tokens", sa.BigInteger()),
        sa.Column("usage_known", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("estimated_paid_usd", sa.Numeric(20, 8)),
        sa.Column("pricing_reference", sa.String(100)),
        sa.ForeignKeyConstraint(["account_id"], ["users.id"], name="fk_ai_usage_account", ondelete="SET NULL"),
        sa.CheckConstraint("duration_ms >= 0", name="ck_ai_usage_duration"),
        sa.CheckConstraint("estimated_paid_usd >= 0", name="ck_ai_usage_cost"),
    )
    op.create_index("ix_ai_usage_quota_date_account", "ai_usage_events", ["quota_date", "account_id"])


def downgrade() -> None:
    op.drop_table("ai_usage_events")
