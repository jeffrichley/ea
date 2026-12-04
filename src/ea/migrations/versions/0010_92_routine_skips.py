"""A routine's log of skipped fires (a fire while its last run was going).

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
    """Add routines.skips."""
    with op.batch_alter_table("routines") as batch:
        batch.add_column(sa.Column("skips", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Drop routines.skips."""
    with op.batch_alter_table("routines") as batch:
        batch.drop_column("skips")
