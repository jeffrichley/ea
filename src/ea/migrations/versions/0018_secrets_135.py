"""Secret grants and the secret usage log.

Revision ID: 0018
Revises: 0017
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create secret_grants and secret_uses."""
    op.create_table(
        "secret_grants",
        sa.Column("secret", sa.String(), nullable=False),
        sa.Column("agent", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("secret", "agent"),
    )
    op.create_table(
        "secret_uses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("agent", sa.String(), nullable=False),
        sa.Column("secret", sa.String(), nullable=False),
        sa.Column("verb", sa.String(), nullable=False),
        sa.Column("tag", sa.String(), nullable=False),
        sa.Column("at", sa.String(), nullable=False),
        sa.Column("outcome", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_secret_uses_agent", "secret_uses", ["agent"])
    op.create_index("ix_secret_uses_secret", "secret_uses", ["secret"])


def downgrade() -> None:
    """Drop what upgrade added."""
    op.drop_table("secret_uses")
    op.drop_table("secret_grants")
