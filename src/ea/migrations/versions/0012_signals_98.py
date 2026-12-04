"""Signals, the inbox routines gather them from, and a task's signal depth.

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
    """Create signals and signal_inbox; add tasks.signal_depth."""
    op.create_table(
        "signals",
        sa.Column("seq", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("subject", sa.JSON(), nullable=False),
        sa.Column("gist", sa.String(), nullable=False),
        sa.Column("cause_routine_id", sa.String(), nullable=True),
        sa.Column("depth", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("seq"),
        sa.UniqueConstraint("id"),
    )
    op.create_index("ix_signals_type", "signals", ["type"])
    op.create_index("ix_signals_created_at", "signals", ["created_at"])
    op.create_table(
        "signal_inbox",
        sa.Column("routine_id", sa.String(), nullable=False),
        sa.Column("signal_seq", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["routine_id"], ["routines.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["signal_seq"], ["signals.seq"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("routine_id", "signal_seq"),
    )
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(
            sa.Column("signal_depth", sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    """Drop tasks.signal_depth, signal_inbox and signals."""
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("signal_depth")
    op.drop_table("signal_inbox")
    op.drop_index("ix_signals_created_at", table_name="signals")
    op.drop_index("ix_signals_type", table_name="signals")
    op.drop_table("signals")
