"""Relating and naming things: typed links, aliases and pins.

`ea link`/`unlink` move edges between entities and records; `about` (made by `ea write`)
and `supersedes` (made by `ea supersede`) belong to other verbs and are refused here.
"""

from ea.memory.errors import UnknownThing, Unusable
from ea.memory.models import Action
from ea.memory.store import MemoryStore
from ea.memory.write import REF, resolve_entity

RESERVED_TYPES = ("about", "supersedes", "superseded_by")


def resolve_node(store: MemoryStore, ref: str) -> tuple[str, int]:
    """The `(kind, id)` of the entity or record `ref` names (`e1`, `r2` or a name)."""
    found = REF.match(ref)
    if found and found[1] == "r":
        record_id = int(found[2])
        if store.db.execute(
            "SELECT 1 FROM records WHERE id = ?", (record_id,)
        ).fetchone():
            return "record", record_id
        raise UnknownThing(f"no record r{record_id}: `ea show <name>` shows an entity")
    return "entity", resolve_entity(store, ref).id


def _edge(
    store: MemoryStore, source: str, link_type: str, target: str
) -> tuple[tuple[str, int], tuple[str, int], str]:
    link_type = link_type.strip()
    if not link_type:
        raise Unusable("missing link type: a few words, e.g. `works at`")
    if link_type.lower() in RESERVED_TYPES:
        raise Unusable(
            f"'{link_type}' is made by its own verb (`ea write --about`, `ea supersede`)"
        )
    return resolve_node(store, source), resolve_node(store, target), link_type


def link(
    store: MemoryStore, *, source: str, link_type: str, target: str, actor: str
) -> None:
    """Add a typed edge from `source` to `target`; adding it again changes nothing."""
    (from_kind, from_id), (to_kind, to_id), link_type = _edge(
        store, source, link_type, target
    )
    with store.txn():
        added = store.db.execute(
            "INSERT OR IGNORE INTO links(from_kind, from_id, to_kind, to_id, type,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (from_kind, from_id, to_kind, to_id, link_type, store.now()),
        ).rowcount
        if added:
            store.log(
                Action.LINK,
                from_kind,
                from_id,
                actor,
                type=link_type,
                to=f"{to_kind[0]}{to_id}",
            )


def unlink(
    store: MemoryStore, *, source: str, link_type: str, target: str, actor: str
) -> None:
    """Remove that edge; refuses when there is none."""
    (from_kind, from_id), (to_kind, to_id), link_type = _edge(
        store, source, link_type, target
    )
    with store.txn():
        removed = store.db.execute(
            "DELETE FROM links WHERE from_kind = ? AND from_id = ? AND to_kind = ?"
            " AND to_id = ? AND type = ?",
            (from_kind, from_id, to_kind, to_id, link_type),
        ).rowcount
        if not removed:
            raise UnknownThing(
                f"no '{link_type}' link from {source} to {target}: `ea show {source}` lists its links"
            )
        store.log(
            Action.UNLINK,
            from_kind,
            from_id,
            actor,
            type=link_type,
            to=f"{to_kind[0]}{to_id}",
        )


def add_alias(store: MemoryStore, *, ref: str, alias: str, actor: str) -> str | None:
    """Give an entity another name; returns a warning when a bare alias is taken.

    A bare alias another entity already has (as a name or a non-strict alias) is still
    added; the warning names the holder and suggests a qualified alias.
    """
    entity = resolve_entity(store, ref)
    alias = alias.strip()
    if not alias:
        raise Unusable("missing alias: the other name to give it")
    holders = store.db.execute(
        "SELECT 'e' || id FROM entities WHERE name = ?1 COLLATE NOCASE AND id != ?2"
        " UNION SELECT 'e' || entity_id FROM aliases WHERE alias = ?1 COLLATE NOCASE"
        " AND strict = 0 AND entity_id != ?2",
        (alias, entity.id),
    ).fetchall()
    with store.txn():
        added = store.db.execute(
            "INSERT OR IGNORE INTO aliases(entity_id, alias) VALUES (?, ?)",
            (entity.id, alias),
        ).rowcount
        if added:
            store.log(Action.ALIAS_ADD, "entity", entity.id, actor, alias=alias)
    if not holders:
        return None
    who = ", ".join(sorted(row[0] for row in holders))
    return (
        f"warning: '{alias}' already names {who}; "
        f"try a qualified alias such as '{alias} {entity.name}'"
    )


def _alias_row(store: MemoryStore, ref: str, alias: str) -> tuple[int, int]:
    entity = resolve_entity(store, ref)
    row = store.db.execute(
        "SELECT id FROM aliases WHERE entity_id = ? AND alias = ? COLLATE NOCASE",
        (entity.id, alias.strip()),
    ).fetchone()
    if row is None:
        raise UnknownThing(
            f"{entity.ref} has no alias '{alias}': `ea show {entity.ref}` lists them"
        )
    return entity.id, int(row[0])


def make_alias_strict(
    store: MemoryStore, *, ref: str, alias: str, reason: str | None, actor: str
) -> None:
    """Make an alias match only within a longer name; logs who, when and why."""
    if reason is None or not reason.strip():
        raise Unusable("missing --reason: say why this alias must be strict")
    entity_id, alias_id = _alias_row(store, ref, alias)
    with store.txn():
        store.db.execute("UPDATE aliases SET strict = 1 WHERE id = ?", (alias_id,))
        store.log(
            Action.ALIAS_STRICT,
            "entity",
            entity_id,
            actor,
            reason.strip(),
            alias=alias.strip(),
        )


def remove_alias(store: MemoryStore, *, ref: str, alias: str, actor: str) -> None:
    """Take an alias off an entity."""
    entity_id, alias_id = _alias_row(store, ref, alias)
    with store.txn():
        store.db.execute("DELETE FROM aliases WHERE id = ?", (alias_id,))
        store.log(Action.ALIAS_RM, "entity", entity_id, actor, alias=alias.strip())


def set_pin(store: MemoryStore, *, ref: str, pinned: bool, actor: str) -> None:
    """Keep an entity at the top of the agent's index, or stop."""
    entity = resolve_entity(store, ref)
    with store.txn():
        store.db.execute(
            "UPDATE entities SET pin = ? WHERE id = ?", (int(pinned), entity.id)
        )
        store.log(Action.PIN if pinned else Action.UNPIN, "entity", entity.id, actor)
