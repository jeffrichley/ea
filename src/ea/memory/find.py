"""`ea find` and `ea timeline`, level 3: search a Store, or read it by date.

`ea find` matches the way people ask (`ea.memory.recall`: names and aliases, stems,
typos on names, dates, ambiguity). `match` is the one seam for how a query meets the
index. Both verbs name `ea show` as the next level.
"""

from datetime import date
from typing import Any

from ea.memory.errors import Unusable
from ea.memory.hit import HIT_MAX, Hit
from ea.memory.recall import Context, recall
from ea.memory.store import MemoryStore, current_record_sql
from ea.memory.write import resolve_entity

TIMELINE_DEFAULT = 50

_CURRENT = current_record_sql("r")  # the Store's one definition of current


def match(
    store: MemoryStore,
    query: str,
    *,
    history: bool,
    context: Context = Context(),  # noqa: B008 -- frozen, so shared safely
    limit: int = HIT_MAX,
) -> list[Hit]:
    """Every hit for `query`, best first: the recall matcher (`ea.memory.recall`)."""
    return recall(store, query, history=history, context=context, limit=limit)


def find(
    store: MemoryStore, query: str, *, history: bool = False
) -> list[dict[str, Any]]:
    """Up to `HIT_MAX` hits for `query` as dicts; superseded and ended only if `history`."""
    return [
        {
            "ref": h.ref,
            "type": h.type,
            "kind": h.kind,
            "name": h.name,
            "snippet": h.snippet,
            "text": h.text,
        }
        for h in match(store, query, history=history)[:HIT_MAX]
    ]


def _day(value: str | None, flag: str) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise Unusable(f"{flag} wants a date like 2026-03-01, not '{value}'") from None


def timeline(  # noqa: PLR0913 -- the filters are the verb's flags
    store: MemoryStore,
    *,
    about: str | None = None,
    since: str | None = None,
    until: str | None = None,
    history: bool = False,
    limit: int = TIMELINE_DEFAULT,
) -> list[dict[str, Any]]:
    """Records in date order (`valid_from`, else when written), oldest first.

    `about` is an entity ref or name; `since` and `until` are inclusive dates. Only the
    latest `limit` are kept. Superseded and ended records only if `history`.
    """
    first, last = _day(since, "--since"), _day(until, "--until")
    when = "substr(coalesce(r.valid_from, r.created_at), 1, 10)"
    where, args = [], {"now": store.now(), "limit": limit}
    if not history:
        where.append(_CURRENT)
    if about is not None:
        where.append(
            "EXISTS (SELECT 1 FROM links l WHERE l.from_kind = 'record'"
            " AND l.from_id = r.id AND l.to_kind = 'entity' AND l.to_id = :about)"
        )
        args["about"] = resolve_entity(store, about).id
    if first:
        where.append(f"{when} >= :first")
        args["first"] = first
    if last:
        where.append(f"{when} <= :last")
        args["last"] = last
    rows = store.db.execute(
        "SELECT * FROM (SELECT r.id, r.kind, r.title,"
        f" coalesce(r.valid_from, r.created_at), r.valid_to FROM records r"
        f" {'WHERE ' + ' AND '.join(where) if where else ''}"
        " ORDER BY 4 DESC, 1 DESC LIMIT :limit) ORDER BY 4, 1",
        args,
    ).fetchall()
    return [
        {"ref": f"r{i}", "type": "record", "kind": k, "title": t, "date": d, "ended": v}
        for i, k, t, d, v in rows
    ]


def render_hits(hits: list[dict[str, Any]]) -> str:
    """Hit lines, ending on the next command."""
    lines = [h["text"] for h in hits]
    lines.append(
        f"next: `ea show {hits[0]['ref']}`" if hits else "no match: try other words"
    )
    return "\n".join(lines)


def render_timeline(rows: list[dict[str, Any]]) -> str:
    """One line per record, ending on the next command."""
    lines = [f"{r['date'][:10]} {r['ref']} {r['kind']}: {r['title']}" for r in rows]
    lines.append(f"next: `ea show {rows[-1]['ref']}`" if rows else "no records")
    return "\n".join(lines)
