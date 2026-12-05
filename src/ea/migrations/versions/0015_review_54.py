"""A task can be marked quiet and carries the routine whose run caused it; a run names its routine.

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add tasks.quiet, tasks.cause_routine_id and runs.routine_id."""
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(
            sa.Column("quiet", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(sa.Column("cause_routine_id", sa.String(), nullable=True))
    with op.batch_alter_table("runs") as batch:
        batch.add_column(sa.Column("routine_id", sa.String(), nullable=True))
        batch.create_index("ix_runs_routine_id", ["routine_id"])


def downgrade() -> None:
    """Drop what upgrade added."""
    with op.batch_alter_table("runs") as batch:
        batch.drop_index("ix_runs_routine_id")
        batch.drop_column("routine_id")
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("cause_routine_id")
        batch.drop_column("quiet")
