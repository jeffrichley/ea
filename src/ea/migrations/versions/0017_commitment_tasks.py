"""Which task is the ledger's item for which commitment in an agent's Store.

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create commitment_tasks."""
    op.create_table(
        "commitment_tasks",
        sa.Column("task_id", sa.String(), nullable=False),
        sa.Column("agent", sa.String(), nullable=False),
        sa.Column("record_ref", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"]),
        sa.PrimaryKeyConstraint("task_id"),
        sa.UniqueConstraint("agent", "record_ref"),
    )


def downgrade() -> None:
    """Drop what upgrade added."""
    op.drop_table("commitment_tasks")
