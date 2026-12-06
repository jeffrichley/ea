"""`ea forget`: the principal's hard delete.

Everything about the thing goes: the row, its links, aliases, confirmations, its change
log and its full-text rows (the sync triggers). Forgetting an entity forgets the records
about nothing else; one also about another entity is re-pointed to it and stays. One content-free
`forget` row stays in the change log, saying who forgot which id and when.
"""

from collections.abc import Callable

from ea.memory.due import principal_item
from ea.memory.models import Action
from ea.memory.store import MemoryStore
from ea.memory.write import REF, require_entity, require_record


def _drop_record(store: MemoryStore, record_id: int, items: list[int] | None) -> None:
    if items is not None and principal_item(store, record_id):
        items.append(record_id)
    _drop_edges(store, "record", record_id)
    store.db.execute("DELETE FROM records WHERE id = ?", (record_id,))


def _drop_edges(store: MemoryStore, kind: str, item_id: int) -> None:
    store.db.execute(
        "DELETE FROM links WHERE (from_kind = ? AND from_id = ?)"
        " OR (to_kind = ? AND to_id = ?)",
        (kind, item_id, kind, item_id),
    )
    store.db.execute(
        "DELETE FROM confirmations WHERE subject_kind = ? AND subject_id = ?",
        (kind, item_id),
    )
    store.db.execute(
        "DELETE FROM change_log WHERE subject_kind = ? AND subject_id = ?",
        (kind, str(item_id)),
    )


def forget(
    store: MemoryStore,
    ref: str,
    actor: str,
    before_commit: Callable[[list[int]], None] | None = None,
) -> str:
    """Hard-delete the record or entity `ref` names; returns its id.

    `before_commit` is given the ids of the deleted commitments the principal owed by a
    date, to cancel their ledger items; if it raises, nothing is deleted.
    """
    items: list[int] = []
    found = REF.match(ref)
    with store.txn():
        if found and found[1] == "r":
            record_id = require_record(store, int(found[2]))
            subject, subject_id = "record", record_id
            store.db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('forgetting', '1')"
            )
            _drop_record(store, record_id, items)
        else:
            entity = require_entity(store, ref)
            subject, subject_id = "entity", entity.id
            store.db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('forgetting', '1')"
            )
            for (record_id,) in store.db.execute(
                "SELECT id FROM records WHERE about_entity_id = ?", (entity.id,)
            ).fetchall():
                other = store.db.execute(
                    "SELECT to_id FROM links WHERE from_kind = 'record'"
                    " AND from_id = ? AND type = 'about' AND to_kind = 'entity'"
                    " AND to_id != ? ORDER BY to_id LIMIT 1",
                    (record_id, entity.id),
                ).fetchone()
                if other is None:
                    _drop_record(store, record_id, items)
                else:  # still about something else: it stays, about that
                    store.db.execute(
                        "UPDATE records SET about_entity_id = ? WHERE id = ?",
                        (other[0], record_id),
                    )
            _drop_edges(store, "entity", entity.id)
            store.db.execute("DELETE FROM aliases WHERE entity_id = ?", (entity.id,))
            store.db.execute("DELETE FROM entities WHERE id = ?", (entity.id,))
        store.db.execute("DELETE FROM meta WHERE key = 'forgetting'")
        if before_commit is not None:
            before_commit(items)
        store.log(Action.FORGET, subject, subject_id, actor)
    return f"{subject[0]}{subject_id}"
