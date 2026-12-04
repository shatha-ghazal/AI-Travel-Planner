"""Add optional personal profile fields to accounts."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for field, length in (("name", 100), ("interests", 500), ("currency", 3), ("lodging", 200), ("transportation", 200)):
        op.add_column("users", sa.Column(field, sa.String(length), nullable=True))


def downgrade() -> None:
    for field in ("transportation", "lodging", "currency", "interests", "name"):
        op.drop_column("users", field)
