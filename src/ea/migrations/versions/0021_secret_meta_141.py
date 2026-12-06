"""When each secret was first stored.

Revision ID: 0021
Revises: 0020
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create secret_meta."""
    op.create_table(
        "secret_meta",
        sa.Column("secret", sa.String(), nullable=False),
        sa.Column("set_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("secret"),
    )


def downgrade() -> None:
    """Drop what upgrade added."""
    op.drop_table("secret_meta")
