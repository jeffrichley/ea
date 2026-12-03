"""A per-task model override.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add tasks.model."""
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("model", sa.String(), nullable=True))


def downgrade() -> None:
    """Drop tasks.model."""
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("model")
