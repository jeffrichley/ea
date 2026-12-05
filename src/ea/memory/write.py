"""Making entities and records: `ea add` and `ea write`.

Each function checks what it can say a better refusal for (naming the next command),
then lets the DB's own constraints have the last word: a write that skipped these checks
still cannot leave an orphan or a sourceless row.
"""

import re

from ea.memory.errors import NeedsDecision, UnknownThing, Unusable
from ea.memory.models import (
    GIST_MAX,
    TITLE_MAX,
    Action,
    Entity,
)
from ea.memory.store import MemoryStore
from ea.memory.text import index_text

REF = re.compile(r"^([er])(\d+)$")


def _require_source(source: str | None) -> str:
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


def _entity(row: tuple[object, ...]) -> Entity:
    return Entity(*row)  # type: ignore[arg-type]  # the column order of ENTITY_COLUMNS


ENTITY_COLUMNS = "id, kind, name, gist, source, path, created_at, last_confirmed"


def resolve_entity(store: MemoryStore, ref: str) -> Entity:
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
    source = _require_source(source)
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
            (kind, name, gist, source, path, index_text(f"{name} {gist}"), now, now),
        )
        entity_id = int(cursor.lastrowid or 0)
        store.db.execute(
            "INSERT INTO confirmations(subject_kind, subject_id, at, source, actor)"
            " VALUES ('entity', ?, ?, ?, ?)",
            (entity_id, now, source, actor),
        )
        store.log(Action.ADD, "entity", entity_id, actor, kind=kind)
    return resolve_entity(store, f"e{entity_id}")


def write_record(  # noqa: PLR0913 -- the verb's own flags
    store: MemoryStore,
    *,
    kind: str,
    title: str | None,
    about: list[str],
    source: str | None,
    actor: str,
    body: str = "",
) -> int:
    """Make a record about existing entities; returns its id.

    Refuses a missing title, source or `--about`, an `--about` naming no entity (nothing
    is created for it) and a title over the limit.
    """
    source = _require_source(source)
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
    entities = [resolve_entity(store, ref) for ref in about]
    now = store.now()
    with store.txn():
        cursor = store.db.execute(
            "INSERT INTO records(kind, title, body, source, about_entity_id, stems,"
            " created_at, last_confirmed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                kind,
                title,
                body,
                source,
                entities[0].id,
                index_text(f"{title} {body}"),
                now,
                now,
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
        store.log(Action.WRITE, "record", record_id, actor, kind=kind)
    return record_id
