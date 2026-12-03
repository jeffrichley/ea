"""Let an approval request or choice change until it is answered or withdrawn.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Items stay append-only, except a running progress item and an open ask's body."""
    op.execute("DROP TRIGGER items_no_update")
    op.execute(
        "CREATE TRIGGER items_no_update BEFORE UPDATE ON items "
        "WHEN NOT ((OLD.type = 'progress' "
        "AND json_extract(OLD.body, '$.state') = 'running') "
        "OR (OLD.type IN ('approval_request', 'choice') "
        "AND json_extract(OLD.body, '$.state') IN ('open', 'overdue'))) "
        "OR NEW.seq <> OLD.seq OR NEW.id <> OLD.id OR NEW.type <> OLD.type "
        "OR NEW.thread_id <> OLD.thread_id OR NEW.author <> OLD.author "
        "OR NEW.created_at <> OLD.created_at "
        "BEGIN SELECT RAISE(ABORT, 'items are append-only'); END"
    )


def downgrade() -> None:
    """Back to progress-only updates."""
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
