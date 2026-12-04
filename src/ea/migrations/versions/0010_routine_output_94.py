"""A run records whether its result was delivered to the routine's output.

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add runs.delivery and runs.delivery_error."""
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("delivery", sa.String(), nullable=True))
        batch.add_column(sa.Column("delivery_error", sa.String(), nullable=True))


def downgrade() -> None:
    """Drop runs.delivery and runs.delivery_error."""
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("delivery_error")
        batch.drop_column("delivery")
