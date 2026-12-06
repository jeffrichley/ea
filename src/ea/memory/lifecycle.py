"""How a record stays true: superseding, confirming and ending it.

Superseded and ended records leave the current views (`ea.memory.store.current_record_sql`)
but stay in the file, and `ea show` still shows them.
"""

from datetime import UTC, datetime

from ea.memory.errors import NeedsDecision, UnknownThing, Unusable
from ea.memory.models import Action
from ea.memory.store import MemoryStore
from ea.memory.write import REF, record_id, require_source


def confirm(store: MemoryStore, ref: str, *, source: str | None, actor: str) -> None:
    """Mark a record or entity still true: its `last_confirmed` becomes now."""
    source = require_source(source)
    found = REF.match(ref)
    if not found:
        raise Unusable(f"'{ref}' is not an id: a record is like r12, an entity e3")
    kind = "entity" if found[1] == "e" else "record"
    table = "entities" if kind == "entity" else "records"
    item_id = int(found[2])
    now = store.now()
    with store.txn():
        changed = store.db.execute(
            f"UPDATE {table} SET last_confirmed = ? WHERE id = ?", (now, item_id)
        ).rowcount
        if not changed:
            raise UnknownThing(f"no {kind} {ref}: `ea show <name>` shows what exists")
        store.db.execute(
            "INSERT INTO confirmations(subject_kind, subject_id, at, source, actor)"
            " VALUES (?, ?, ?, ?, ?)",
            (kind, item_id, now, source, actor),
        )
        store.log(Action.CONFIRM, kind, item_id, actor, source=source)


def _moment(store: MemoryStore, on: str | None) -> str:
    """When an ending takes effect: now, or the start of the day/time `on` names."""
    if on is None:
        return store.now()
    try:
        moment = datetime.fromisoformat(on)
    except ValueError:
        raise Unusable(f"'{on}' is not a date: use YYYY-MM-DD") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.isoformat()


def end_record(
    store: MemoryStore,
    ref: str,
    *,
    reason: str | None,
    on: str | None,
    actor: str,
) -> None:
    """Set a record's `valid_to` (now, or `on`), and say why in the change log."""
    if reason is None or not reason.strip():
        raise Unusable("missing --reason: say why this is no longer true")
    item_id = record_id(store, ref)
    valid_to = _moment(store, on)
    with store.txn():
        ended = store.db.execute(
            "SELECT valid_to FROM records WHERE id = ?", (item_id,)
        ).fetchone()[0]
        if ended is not None:
            raise NeedsDecision(f"r{item_id} already ended on {ended}")
        store.db.execute(
            "UPDATE records SET valid_to = ? WHERE id = ?", (valid_to, item_id)
        )
        store.log(
            Action.END, "record", item_id, actor, reason.strip(), valid_to=valid_to
        )
