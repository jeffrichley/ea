"""Routines, and the link from a task to the routine that made it.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create routines and add tasks.routine_id."""
    op.create_table(
        "routines",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("owner", sa.String(), nullable=False),
        sa.Column("thread_id", sa.String(), nullable=True),
        sa.Column("trigger", sa.JSON(), nullable=False),
        sa.Column("job", sa.JSON(), nullable=False),
        sa.Column("output", sa.JSON(), nullable=False),
        sa.Column("check_script", sa.String(), nullable=True),
        sa.Column("catchup", sa.JSON(), nullable=True),
        sa.Column("active_hours", sa.JSON(), nullable=True),
        sa.Column("check_state", sa.JSON(), nullable=True),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("pause_reason", sa.String(), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        sa.Column("next_fire_at", sa.String(), nullable=True),
        sa.Column("last_fired_at", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["thread_id"], ["threads.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_routines_owner", "routines", ["owner"])
    op.create_index("ix_routines_next_fire_at", "routines", ["next_fire_at"])
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("routine_id", sa.String(), nullable=True))
        batch.create_foreign_key(
            "fk_tasks_routine_id",
            "routines",
            ["routine_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    """Drop tasks.routine_id and routines."""
    with op.batch_alter_table("tasks") as batch:
        batch.drop_constraint("fk_tasks_routine_id", type_="foreignkey")
        batch.drop_column("routine_id")
    op.drop_table("routines")
