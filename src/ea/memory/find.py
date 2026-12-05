"""`ea find` and `ea timeline`, level 3: search a Store, or read it by date.

`ea find` is a plain keyword search over names, gists, titles and bodies, ranked with
`bm25()`. `match` is the one seam for how a query meets the index: the recall-matching
ticket (aliases, stems, typos, dates) replaces its body and nothing else here changes.
Both verbs name `ea show` as the next level.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from ea.memory.errors import Unusable
from ea.memory.store import MemoryStore
from ea.memory.text import index_text
from ea.memory.write import resolve_entity

HIT_MAX = 10
HIT_CHARS = 150
TIMELINE_DEFAULT = 50

# A record is "current" unless it has ended or has been superseded. One small private
# predicate so the Store's own definition of current can replace it at merge.
_CURRENT = (
    "(r.valid_to IS NULL OR r.valid_to > :now)"
    " AND NOT EXISTS (SELECT 1 FROM links l WHERE l.from_kind = 'record'"
    " AND l.from_id = r.id AND l.type = 'superseded_by')"
)


@dataclass(frozen=True)
class Hit:
    """One search result: what it is and the words around the match."""

    ref: str
    type: str
    kind: str
    name: str
    snippet: str
    score: float

    @property
    def text(self) -> str:
        """The hit as one line of at most `HIT_CHARS` characters."""
        line = f"{self.ref} {self.kind}: {self.name}"
        if self.snippet:
            line += f" - {self.snippet}"
        line = " ".join(line.split())
        return line if len(line) <= HIT_CHARS else line[: HIT_CHARS - 1] + "…"


def _fts_query(query: str) -> str:
    """The words of `query` as an FTS5 query: each quoted, all required."""
    words = index_text(query).split()
    if not words:
        raise Unusable("missing query: `ea find <words>`")
    return " ".join(f'"{w}"' for w in words)


def match(store: MemoryStore, query: str, *, history: bool) -> list[Hit]:
    """Every hit for `query`, best first. THE seam #118 replaces (aliases, stems, ...)."""
    fts = _fts_query(query)
    now = store.now()
    entities = store.db.execute(
        "SELECT 'e' || e.id, e.kind, e.name,"
        " snippet(entities_fts, 1, '[', ']', '...', 12), bm25(entities_fts)"
        " FROM entities_fts JOIN entities e ON e.id = entities_fts.rowid"
        " WHERE entities_fts MATCH ? ORDER BY 5 LIMIT ?",
        (fts, HIT_MAX),
    ).fetchall()
    records = store.db.execute(
        "SELECT 'r' || r.id, r.kind, r.title,"
        " snippet(records_fts, 1, '[', ']', '...', 12), bm25(records_fts)"
        " FROM records_fts JOIN records r ON r.id = records_fts.rowid"
        f" WHERE records_fts MATCH :fts {'' if history else 'AND ' + _CURRENT}"
        " ORDER BY 5 LIMIT :limit",
        {"fts": fts, "now": now, "limit": HIT_MAX},
    ).fetchall()
    hits = [Hit(r[0], "entity", r[1], r[2], r[3], r[4]) for r in entities] + [
        Hit(r[0], "record", r[1], r[2], r[3], r[4]) for r in records
    ]
    return sorted(hits, key=lambda h: h.score)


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
