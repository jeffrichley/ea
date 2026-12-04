"""A silence routine keeps when its current window of silence began.

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add routines.silent_since."""
    with op.batch_alter_table("routines") as batch:
        batch.add_column(sa.Column("silent_since", sa.String(), nullable=True))


def downgrade() -> None:
    """Drop routines.silent_since."""
    with op.batch_alter_table("routines") as batch:
        batch.drop_column("silent_since")
