"""Let a running progress item be updated in place.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Items stay append-only, except a progress item still running: its gist and body."""
    op.execute("DROP TRIGGER items_no_update")
    op.execute(
        "CREATE TRIGGER items_no_update BEFORE UPDATE ON items "
        "WHEN OLD.type <> 'progress' "
        "OR json_extract(OLD.body, '$.state') <> 'running' "
        "OR NEW.seq <> OLD.seq OR NEW.id <> OLD.id OR NEW.type <> OLD.type "
        "OR NEW.thread_id <> OLD.thread_id OR NEW.author <> OLD.author "
        "OR NEW.created_at <> OLD.created_at "
        "BEGIN SELECT RAISE(ABORT, 'items are append-only'); END"
    )


def downgrade() -> None:
    """Make every item append-only again."""
    op.execute("DROP TRIGGER items_no_update")
    op.execute(
        "CREATE TRIGGER items_no_update BEFORE UPDATE ON items "
        "BEGIN SELECT RAISE(ABORT, 'items are append-only'); END"
    )
