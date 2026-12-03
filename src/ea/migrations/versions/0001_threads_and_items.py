"""Threads, items and chat sessions.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the three tables and the append-only triggers."""
    op.create_table(
        "threads",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("holder", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "items",
        sa.Column("seq", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("thread_id", sa.String(), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("gist", sa.String(), nullable=False),
        sa.Column("author", sa.String(), nullable=False),
        sa.Column("body", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.CheckConstraint("length(trim(gist)) > 0", name="ck_items_gist_not_blank"),
        sa.ForeignKeyConstraint(["thread_id"], ["threads.id"]),
        sa.PrimaryKeyConstraint("seq"),
        sa.UniqueConstraint("id"),
    )
    op.create_index("ix_items_thread_id", "items", ["thread_id"])
    op.create_table(
        "chat_sessions",
        sa.Column("thread_id", sa.String(), nullable=False),
        sa.Column("holder", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["thread_id"], ["threads.id"]),
        sa.PrimaryKeyConstraint("thread_id", "holder"),
    )
    op.execute(
        "CREATE TRIGGER items_no_update BEFORE UPDATE ON items "
        "BEGIN SELECT RAISE(ABORT, 'items are append-only'); END"
    )
    op.execute(
        "CREATE TRIGGER items_no_delete BEFORE DELETE ON items "
        "BEGIN SELECT RAISE(ABORT, 'items are append-only'); END"
    )


def downgrade() -> None:
    """Drop what upgrade made."""
    op.execute("DROP TRIGGER items_no_delete")
    op.execute("DROP TRIGGER items_no_update")
    op.drop_table("chat_sessions")
    op.drop_index("ix_items_thread_id", table_name="items")
    op.drop_table("items")
    op.drop_table("threads")
