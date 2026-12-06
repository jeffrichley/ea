"""A Home card has its own key, apart from a routine's id.

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add notices.card_key, and move the reconnect cards' key into it."""
    with op.batch_alter_table("notices") as batch:
        batch.add_column(sa.Column("card_key", sa.String(), nullable=True))
    op.execute(
        "UPDATE notices SET card_key = routine_id, routine_id = NULL"
        " WHERE kind = 'reconnect'"
    )


def downgrade() -> None:
    """Drop notices.card_key, putting the reconnect cards' key back."""
    op.execute("UPDATE notices SET routine_id = card_key WHERE kind = 'reconnect'")
    with op.batch_alter_table("notices") as batch:
        batch.drop_column("card_key")
