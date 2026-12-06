"""Let an open secret request change until it is answered or withdrawn.

Revision ID: 0019
Revises: 0018
"""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

_TRIGGER = (
    "CREATE TRIGGER items_no_update BEFORE UPDATE ON items "
    "WHEN NOT ((OLD.type = 'progress' "
    "AND json_extract(OLD.body, '$.state') = 'running') "
    "OR (OLD.type IN ({types}) "
    "AND json_extract(OLD.body, '$.state') IN ('open', 'overdue'))) "
    "OR NEW.seq <> OLD.seq OR NEW.id <> OLD.id OR NEW.type <> OLD.type "
    "OR NEW.thread_id <> OLD.thread_id OR NEW.author <> OLD.author "
    "OR NEW.created_at <> OLD.created_at "
    "BEGIN SELECT RAISE(ABORT, 'items are append-only'); END"
)


def upgrade() -> None:
    """A secret request changes in place like the other asks."""
    op.execute("DROP TRIGGER items_no_update")
    op.execute(_TRIGGER.format(types="'approval_request', 'choice', 'secret_request'"))


def downgrade() -> None:
    """Back to approval requests and choices."""
    op.execute("DROP TRIGGER items_no_update")
    op.execute(_TRIGGER.format(types="'approval_request', 'choice'"))
