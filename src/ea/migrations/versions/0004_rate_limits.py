"""Rate-limit events the launcher reported, with window and reset time.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create rate_limits."""
    op.create_table(
        "rate_limits",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("observed_at", sa.String(), nullable=False),
        sa.Column("window", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("resets_at", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Drop rate_limits."""
    op.drop_table("rate_limits")
