"""The recall log: every auto-recall and the `ea find`s that followed it.

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create recall_log and recall_followups."""
    op.create_table(
        "recall_log",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("agent", sa.String(), nullable=False),
        sa.Column("session", sa.String(), nullable=False),
        sa.Column("message", sa.String(), nullable=False),
        sa.Column("injected", sa.JSON(), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False),
        sa.Column("at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_recall_log_agent", "recall_log", ["agent"])
    op.create_index("ix_recall_log_session", "recall_log", ["session"])
    op.create_index("ix_recall_log_at", "recall_log", ["at"])
    op.create_table(
        "recall_followups",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("recall_id", sa.Integer(), nullable=False),
        sa.Column("query", sa.String(), nullable=False),
        sa.Column("at", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["recall_id"], ["recall_log.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_recall_followups_recall_id", "recall_followups", ["recall_id"])


def downgrade() -> None:
    """Drop what upgrade added."""
    op.drop_table("recall_followups")
    op.drop_table("recall_log")
