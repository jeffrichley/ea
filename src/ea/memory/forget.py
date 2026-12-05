"""`ea forget`: the principal's hard delete.

Everything about the thing goes: the row, its links, aliases, confirmations, its change
log and its full-text rows (the sync triggers). Forgetting an entity forgets the records
about it too, since a record cannot outlive the entity it is about. One content-free
`forget` row stays in the change log, saying who forgot which id and when.
"""

from ea.memory.errors import UnknownThing
from ea.memory.models import Action
from ea.memory.store import MemoryStore
from ea.memory.write import REF, resolve_entity


def _drop_record(store: MemoryStore, record_id: int) -> None:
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


def forget(store: MemoryStore, ref: str, actor: str) -> str:
    """Hard-delete the record or entity `ref` names; returns its id."""
    found = REF.match(ref)
    with store.txn():
        if found and found[1] == "r":
            record_id = int(found[2])
            if not store.db.execute(
                "SELECT 1 FROM records WHERE id = ?", (record_id,)
            ).fetchone():
                raise UnknownThing(f"no record r{record_id}: `ea find` lists them")
            subject, subject_id = "record", record_id
            store.db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('forgetting', '1')"
            )
            _drop_record(store, record_id)
        else:
            entity = resolve_entity(store, ref)
            subject, subject_id = "entity", entity.id
            store.db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('forgetting', '1')"
            )
            for (record_id,) in store.db.execute(
                "SELECT id FROM records WHERE about_entity_id = ?", (entity.id,)
            ).fetchall():
                _drop_record(store, record_id)
            _drop_edges(store, "entity", entity.id)
            store.db.execute("DELETE FROM aliases WHERE entity_id = ?", (entity.id,))
            store.db.execute("DELETE FROM entities WHERE id = ?", (entity.id,))
        store.db.execute("DELETE FROM meta WHERE key = 'forgetting'")
        store.log(Action.FORGET, subject, subject_id, actor)
    return f"{subject[0]}{subject_id}"
