"""`ea show`, level 2: one entity or record in full.

It shows its source, links and the age since it was last confirmed.
"""

from datetime import datetime
from typing import Any

from ea.memory.due import due_sql
from ea.memory.store import MemoryStore
from ea.memory.write import REF, require_entity, require_record

BODY_BUDGET = 4000
LISTED = 50
MIRRORED = ("supersedes", "superseded_by")  # stored both ways; shown once each


def _age_days(store: MemoryStore, since: str) -> int:
    return (store.moment() - datetime.fromisoformat(since)).days


def _label(store: MemoryStore, kind: str, item_id: int) -> dict[str, Any]:
    """What one end of a link is: its ref, kind and name (a record's title is its name)."""
    column, table = ("name", "entities") if kind == "entity" else ("title", "records")
    row = store.db.execute(
        f"SELECT kind, {column} FROM {table} WHERE id = ?", (item_id,)
    ).fetchone()
    return {"ref": f"{kind[0]}{item_id}", "kind": row[0], "name": row[1]}


def _edges(store: MemoryStore, kind: str, item_id: int) -> list[dict[str, Any]]:
    rows = store.db.execute(
        "SELECT from_kind, from_id, to_kind, to_id, type FROM links"
        " WHERE (from_kind = ? AND from_id = ?) OR (to_kind = ? AND to_id = ?)"
        " ORDER BY id",
        (kind, item_id, kind, item_id),
    ).fetchall()
    edges = []
    for from_kind, from_id, to_kind, to_id, link_type in rows:
        outgoing = (from_kind, from_id) == (kind, item_id)
        if not outgoing and link_type in MIRRORED:
            continue  # the other end of a pair already shown from this end
        other = (
            _label(store, to_kind, to_id)
            if outgoing
            else _label(store, from_kind, from_id)
        )
        edges.append(
            {**other, "type": link_type, "direction": "out" if outgoing else "in"}
        )
    return edges


def show(store: MemoryStore, ref: str) -> dict[str, Any]:
    """The L2 view of `ref` (an id like `e1`/`r2`, or an entity's name) as a dict.

    A record's body is cut at `BODY_BUDGET` characters, `body_cut` saying so.
    """
    found = REF.match(ref)
    if found and found[1] == "r":
        return _record(store, int(found[2]))
    return _entity(store, ref)


def _entity(store: MemoryStore, ref: str) -> dict[str, Any]:
    entity = require_entity(store, ref)
    edges = _edges(store, "entity", entity.id)
    about = [e for e in edges if e["direction"] == "in" and e["type"] == "about"]
    others = [e for e in edges if e not in about]
    aliases = [
        row[0]
        for row in store.db.execute(
            "SELECT alias FROM aliases WHERE entity_id = ? ORDER BY id", (entity.id,)
        )
    ]
    return {
        "ref": entity.ref,
        "type": "entity",
        "kind": entity.kind,
        "name": entity.name,
        "gist": entity.gist,
        "source": entity.source,
        "path": entity.path,
        "aliases": aliases,
        "last_confirmed": entity.last_confirmed,
        "age_days": _age_days(store, entity.last_confirmed),
        "records": about[:LISTED],
        "links": others[:LISTED],
    }


def _record(store: MemoryStore, record_id: int) -> dict[str, Any]:
    require_record(store, record_id)
    row = store.db.execute(
        "SELECT kind, title, body, source, last_confirmed, valid_from, valid_to,"
        f" {due_sql()} FROM records r WHERE id = ?",
        (record_id,),
    ).fetchone()
    kind, title, body, source, last_confirmed, valid_from, valid_to, due = row
    return {
        "ref": f"r{record_id}",
        "type": "record",
        "kind": kind,
        "title": title,
        "body": body[:BODY_BUDGET],
        "body_cut": len(body) > BODY_BUDGET,
        "source": source,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "due": due,
        "last_confirmed": last_confirmed,
        "age_days": _age_days(store, last_confirmed),
        "links": _edges(store, "record", record_id)[:LISTED],
    }


def render(view: dict[str, Any]) -> str:
    """The human text of a `show` view: one fact per line, ending on the next command."""
    entity = view["type"] == "entity"
    lines = [
        f"{view['ref']} {view['kind']}: {view['name'] if entity else view['title']}"
    ]
    if entity:
        lines.append(f"gist: {view['gist']}")
        if view["path"]:
            lines.append(f"path: {view['path']}")
        if view["aliases"]:
            lines.append("aliases: " + ", ".join(view["aliases"]))
    elif view["body"]:
        lines.append(view["body"])
        if view["body_cut"]:
            lines.append("[the body is longer than this view]")
    if view.get("due"):
        lines.append(f"due {view['due']}")
    if view.get("valid_to"):
        lines.append(f"ended {view['valid_to']}")
    lines.append(f"source: {view['source']}")
    lines.append(f"last confirmed {view['age_days']} days ago")
    edges = [("record", e) for e in view.get("records", [])]
    edges += [("link", e) for e in view["links"]]
    lines += [
        f"{what} {e['type']} {e['ref']} {e['kind']}: {e['name']}" for what, e in edges
    ]
    if entity:
        lines.append(
            f"next: `ea write <kind> --title ... --about {view['ref']} --source ...`"
        )
    return "\n".join(lines)
