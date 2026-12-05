"""A notice can be a routine's failure card, with a count kept in place.

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add notices.routine_id and notices.count."""
    with op.batch_alter_table("notices") as batch:
        batch.add_column(sa.Column("routine_id", sa.String(), nullable=True))
        batch.add_column(
            sa.Column("count", sa.Integer(), nullable=False, server_default="1")
        )
        batch.add_column(
            sa.Column("kind", sa.String(), nullable=False, server_default="failure")
        )


def downgrade() -> None:
    """Drop notices.routine_id and notices.count."""
    with op.batch_alter_table("notices") as batch:
        batch.drop_column("kind")
        batch.drop_column("count")
        batch.drop_column("routine_id")
