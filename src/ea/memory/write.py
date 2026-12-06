"""Making entities and records: `ea add` and `ea write`.

Each function checks what it can say a better refusal for (naming the next command),
then lets the DB's own constraints have the last word: a write that skipped these checks
still cannot leave an orphan or a sourceless row.
"""

import re
from datetime import date

from ea.memory.due import PRINCIPAL, due_fields
from ea.memory.errors import NeedsDecision, UnknownThing, Unusable
from ea.memory.models import (
    GIST_MAX,
    TITLE_MAX,
    Action,
    Entity,
)
from ea.memory.similar import similar_records
from ea.memory.store import MemoryStore
from ea.memory.text import index_text

REF = re.compile(r"^([er])(\d+)$")


def require_source(source: str | None) -> str:
    """The trimmed source, or a refusal naming `--source`."""
    if source is None or not source.strip():
        raise Unusable(
            "missing --source: say where this came from, e.g. `--source chat`"
        )
    return source.strip()


def _require_kind(store: MemoryStore, kind: str, applies_to: str) -> None:
    row = store.db.execute(
        "SELECT applies_to FROM kinds WHERE name = ?", (kind,)
    ).fetchone()
    if row is None or row[0] != applies_to:
        raise UnknownThing(
            f"no {applies_to} kind '{kind}': `ea {'add' if applies_to == 'entity' else 'write'} --help` lists them"
        )


def require_record(store: MemoryStore, record_id: int) -> int:
    """`record_id` if the Store holds that record; else the one refusal for a missing one."""
    if store.db.execute("SELECT 1 FROM records WHERE id = ?", (record_id,)).fetchone():
        return record_id
    raise UnknownThing(
        f"no record r{record_id}: `ea show <name>` lists an entity's records"
    )


def record_id(store: MemoryStore, ref: str) -> int:
    """The id of the record `ref` (`r12`) names; refuses a ref that names none."""
    found = REF.match(ref)
    if not found or found[1] != "r":
        raise Unusable(f"'{ref}' is not a record id: a record is like r12")
    return require_record(store, int(found[2]))


def check_supersedable(store: MemoryStore, ref: str) -> int:
    """The id of the record `ref` names, if it is not already superseded."""
    old_id = record_id(store, ref)
    newer = store.db.execute(
        "SELECT to_id FROM links WHERE from_kind = 'record' AND from_id = ?"
        " AND type = 'superseded_by'",
        (old_id,),
    ).fetchone()
    if newer:
        raise NeedsDecision(
            f"r{old_id} is already superseded by r{newer[0]}: supersede r{newer[0]} instead"
        )
    return old_id


def link_supersedes(
    store: MemoryStore, new_id: int, old_id: int, actor: str, now: str
) -> None:
    """Link `new_id` over `old_id` both ways; call inside the write's `txn()`."""
    for from_id, to_id, link_type in (
        (new_id, old_id, "supersedes"),
        (old_id, new_id, "superseded_by"),
    ):
        store.db.execute(
            "INSERT INTO links(from_kind, from_id, to_kind, to_id, type, created_at)"
            " VALUES ('record', ?, 'record', ?, ?, ?)",
            (from_id, to_id, link_type, now),
        )
    store.log(Action.SUPERSEDE, "record", old_id, actor, superseded_by=new_id)


def _entity(row: tuple[object, ...]) -> Entity:
    return Entity(*row)  # type: ignore[arg-type]  # the column order of ENTITY_COLUMNS


ENTITY_COLUMNS = "id, kind, name, gist, source, path, created_at, last_confirmed"


def require_entity(store: MemoryStore, ref: str) -> Entity:
    """The entity `ref` names: its id (`e12`) or its exact name, ignoring case.

    Refuses naming `ea add` when there is none, and asks for an id when a name is
    shared by several.
    """
    found = REF.match(ref)
    if found and found[1] == "e":
        rows = store.db.execute(
            f"SELECT {ENTITY_COLUMNS} FROM entities WHERE id = ?", (int(found[2]),)
        ).fetchall()
    else:
        rows = store.db.execute(
            f"SELECT {ENTITY_COLUMNS} FROM entities WHERE name = ? COLLATE NOCASE",
            (ref,),
        ).fetchall()
    if not rows:
        raise UnknownThing(
            f"no entity '{ref}': add it first with `ea add <kind> {ref} --gist ... --source ...`"
        )
    if len(rows) > 1:
        ids = ", ".join(f"e{row[0]}" for row in rows)
        raise NeedsDecision(f"'{ref}' names several entities: use an id ({ids})")
    return _entity(rows[0])


def add_entity(  # noqa: PLR0913 -- the verb's own flags
    store: MemoryStore,
    *,
    kind: str,
    name: str,
    gist: str | None,
    source: str | None,
    actor: str,
    path: str | None = None,
) -> Entity:
    """Make an entity.

    Refuses a missing source or gist, an unknown kind, a document with no path, or a
    name this kind already has.
    """
    source = require_source(source)
    if gist is None or not gist.strip():
        raise Unusable("missing --gist: one line saying what this is")
    if len(gist) > GIST_MAX:
        raise Unusable(f"the gist is {len(gist)} characters: shorten it to {GIST_MAX}")
    _require_kind(store, kind, "entity")
    if kind == "document" and not (path and path.strip()):
        raise Unusable("a document needs its location: add `--path <where it lives>`")
    clash = store.db.execute(
        "SELECT id FROM entities WHERE kind = ? AND name = ? COLLATE NOCASE",
        (kind, name),
    ).fetchone()
    if clash:
        raise NeedsDecision(
            f"{kind} '{name}' already exists as e{clash[0]}: `ea show e{clash[0]}`"
        )
    now = store.now()
    with store.txn():
        cursor = store.db.execute(
            "INSERT INTO entities(kind, name, gist, source, path, stems, created_at,"
            " last_confirmed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                kind,
                name,
                gist,
                source,
                path,
                index_text(f"{name} {gist}", store.language),
                now,
                now,
            ),
        )
        entity_id = int(cursor.lastrowid or 0)
        store.db.execute(
            "INSERT INTO confirmations(subject_kind, subject_id, at, source, actor)"
            " VALUES ('entity', ?, ?, ?, ?)",
            (entity_id, now, source, actor),
        )
        store.log(Action.ADD, "entity", entity_id, actor, kind=kind)
    return require_entity(store, f"e{entity_id}")


def _due_date(kind: str, due: str | None) -> str | None:
    """A commitment's due date as `YYYY-MM-DD` (kept in its `due` field); None if not given."""
    if due is None:
        return None
    if kind != "commitment":
        raise Unusable("--due is for a commitment: drop it, or write a commitment")
    try:
        return date.fromisoformat(due).isoformat()
    except ValueError:
        raise Unusable(f"'{due}' is not a date: use YYYY-MM-DD") from None


def _owed_by(kind: str, owed_by: str | None) -> str | None:
    """`principal` (the only debtor kept) for a commitment; None if not given."""
    if owed_by is None:
        return None
    if kind != "commitment":
        raise Unusable("--owed-by is for a commitment: drop it, or write a commitment")
    if owed_by != PRINCIPAL:
        raise Unusable(f"--owed-by takes `{PRINCIPAL}`: leave it out for anyone else")
    return owed_by


def write_record(  # noqa: PLR0913 -- the verb's own flags
    store: MemoryStore,
    *,
    kind: str,
    title: str | None,
    about: list[str],
    source: str | None,
    actor: str,
    body: str = "",
    supersedes: str | None = None,
    new: bool = False,
    due: str | None = None,
    owed_by: str | None = None,
) -> int:
    """Make a record about existing entities; returns its id.

    Refuses a missing title, source or `--about`, an `--about` naming no entity (nothing
    is created for it) and a title over the limit. With similar current records on the
    same entities it refuses (exit 3) listing them, unless `supersedes` names the one it
    replaces (linked both ways) or `new` says it is a different thing.
    """
    source = require_source(source)
    if title is None or not title.strip():
        raise Unusable("missing --title: a few words saying what this is")
    if len(title) > TITLE_MAX:
        raise Unusable(
            f"the title is {len(title)} characters: shorten it to {TITLE_MAX}"
        )
    if not about:
        raise Unusable(
            "missing --about: name the entity this is about (`ea add` makes one)"
        )
    _require_kind(store, kind, "record")
    due = _due_date(kind, due)
    owed_by = _owed_by(kind, owed_by)
    entities = [require_entity(store, ref) for ref in about]
    if supersedes and new:
        raise Unusable("--supersedes and --new contradict: it replaces a record or not")
    old_id = check_supersedable(store, supersedes) if supersedes else None
    if old_id is None and not new:
        found = similar_records(
            store,
            kind=kind,
            text=f"{title} {body}",
            entity_ids=[entity.id for entity in entities],
        )
        if found:
            listed = "; ".join(f"r{rid} {name}" for rid, name in found)
            raise NeedsDecision(
                f"similar current records on these entities: {listed}."
                " Replace one with `--supersedes <id>`, or write anyway with `--new`"
            )
    now = store.now()
    with store.txn():
        cursor = store.db.execute(
            "INSERT INTO records(kind, title, body, source, about_entity_id, stems,"
            " created_at, last_confirmed, fields) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                kind,
                title,
                body,
                source,
                entities[0].id,
                index_text(f"{title} {body}", store.language),
                now,
                now,
                due_fields(due, owed_by),
            ),
        )
        record_id = int(cursor.lastrowid or 0)
        for entity in entities[1:]:
            store.db.execute(
                "INSERT OR IGNORE INTO links(from_kind, from_id, to_kind, to_id, type,"
                " created_at) VALUES ('record', ?, 'entity', ?, 'about', ?)",
                (record_id, entity.id, now),
            )
        store.db.execute(
            "INSERT INTO confirmations(subject_kind, subject_id, at, source, actor)"
            " VALUES ('record', ?, ?, ?, ?)",
            (record_id, now, source, actor),
        )
        if old_id is not None:
            link_supersedes(store, record_id, old_id, actor, now)
        store.log(Action.WRITE, "record", record_id, actor, kind=kind)
    return record_id
