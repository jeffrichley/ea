"""The weekly hygiene of a Store: the deterministic work, no model.

`run_hygiene` merges exact duplicates, flags stale records (flag only, never delete) and
maintains the database, then returns the judgement calls as review items. The worker
session that runs it files each item with `ea ask choice`; every option's detail names the
`ea` verb that carries it out, so the session that carries on with the principal's pick
just runs it. An overdue commitment is only ever asked about: nothing here closes one.
A merge is a supersede (the kept record over the dropped one) plus a `merge` change-log
row.
"""

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from ea.memory.errors import NeedsDecision, Unusable
from ea.memory.models import Action
from ea.memory.similar import similar_records
from ea.memory.store import MemoryStore, current_record_sql
from ea.memory.write import link_supersedes, record_id

STALE_DAYS = 90
REVIEW_MAX = 8  # per category and run: the rest are asked about next week
_CURRENT = current_record_sql("r")
_NOT_SUPERSEDED = (
    "NOT EXISTS (SELECT 1 FROM links sup WHERE sup.from_kind = 'record'"
    " AND sup.from_id = r.id AND sup.type = 'superseded_by')"
)


def due_date_sql(alias: str = "r") -> str:
    """A commitment's due date (`YYYY-MM-DD`) as SQL: the one place that knows where it lives.

    Today it is the record's `valid_from`; if it moves to a field, change only this.
    """
    return f"substr({alias}.valid_from, 1, 10)"


def _words(text: str) -> str:
    return " ".join(text.lower().split())


def _about(store: MemoryStore, ref: int) -> frozenset[int]:
    rows = store.db.execute(
        "SELECT to_id FROM links WHERE from_kind = 'record' AND from_id = ?"
        " AND type = 'about' AND to_kind = 'entity'",
        (ref,),
    )
    return frozenset(row[0] for row in rows)


def merge_records(
    store: MemoryStore, keep: int, drop: int, actor: str, reason: str
) -> None:
    """Fold record `drop` into `keep`: `keep` supersedes it and takes its entities.

    Both must be current and different. Writes the supersede and a `merge` change-log
    row in one transaction.
    """
    if keep == drop:
        raise Unusable("a record cannot be merged with itself")
    current = store.current_record_ids()
    for item in (keep, drop):
        if item not in current:
            raise NeedsDecision(f"r{item} is not a current record: nothing to merge")
    now = store.now()
    with store.txn():
        for entity_id in _about(store, drop):
            store.db.execute(
                "INSERT OR IGNORE INTO links(from_kind, from_id, to_kind, to_id, type,"
                " created_at) VALUES ('record', ?, 'entity', ?, 'about', ?)",
                (keep, entity_id, now),
            )
        link_supersedes(store, keep, drop, actor, now)
        store.log(Action.MERGE, "record", drop, actor, reason, kept=f"r{keep}")


def merge_refs(store: MemoryStore, keep: str, drop: str, actor: str) -> None:
    """`merge_records` for two record refs (`r3`, `r4`), as the principal picked."""
    merge_records(
        store,
        record_id(store, keep),
        record_id(store, drop),
        actor,
        "merged on the principal's review",
    )


def merge_exact_duplicates(store: MemoryStore, actor: str) -> list[dict[str, str]]:
    """Merge current records of one kind, text and entities into the oldest of them."""
    groups: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    rows = store.db.execute(
        f"SELECT r.id, r.kind, r.title, r.body FROM records r WHERE {_CURRENT}"
        " ORDER BY r.id",
        {"now": store.now()},
    ).fetchall()
    for rid, kind, title, body in rows:
        groups[(kind, _words(title), _words(body), _about(store, rid))].append(rid)
    merged = []
    for ids in groups.values():
        for dropped in ids[1:]:
            merge_records(store, ids[0], dropped, actor, "exact duplicate")
            merged.append({"kept": f"r{ids[0]}", "dropped": f"r{dropped}"})
    return merged


def _cutoff(store: MemoryStore) -> str:
    return (
        datetime.fromisoformat(store.now()) - timedelta(days=STALE_DAYS)
    ).isoformat()


def flag_stale(store: MemoryStore) -> list[str]:
    """Set `stale_at` on records untouched for 90 days or past `valid_to`; clear the rest.

    Superseded records are history and are left alone. Returns the refs newly flagged.
    """
    now = store.now()
    stale = (
        f"{_NOT_SUPERSEDED} AND (r.last_confirmed < :cutoff"
        " OR (r.valid_to IS NOT NULL AND r.valid_to <= :now))"
    )
    params = {"cutoff": _cutoff(store), "now": now}
    with store.txn():
        newly = [
            f"r{row[0]}"
            for row in store.db.execute(
                f"SELECT r.id FROM records r WHERE r.stale_at IS NULL AND {stale}"
                " ORDER BY r.id",
                params,
            )
        ]
        store.db.execute(
            f"UPDATE records AS r SET stale_at = :now WHERE r.stale_at IS NULL AND {stale}",
            params,
        )
        store.db.execute(
            f"UPDATE records AS r SET stale_at = NULL WHERE r.stale_at IS NOT NULL AND NOT ({stale})",
            params,
        )
    return newly


def maintain(store: MemoryStore) -> dict[str, str]:
    """Keep the file healthy: check it, compact the search indexes, checkpoint the WAL."""
    integrity = str(store.db.execute("PRAGMA integrity_check").fetchone()[0])
    for table in ("entities_fts", "records_fts"):
        store.db.execute(f"INSERT INTO {table}({table}) VALUES ('optimize')")
    store.db.execute("PRAGMA optimize")
    store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return {"integrity": integrity}


def drop_kind(store: MemoryStore, name: str, actor: str) -> None:
    """Remove an agent-made kind nothing uses; a built-in or a kind in use is refused."""
    row = store.db.execute(
        "SELECT builtin FROM kinds WHERE name = ?", (name,)
    ).fetchone()
    if row is None:
        raise Unusable(f"no kind '{name}': `ea kind list` shows them")
    if row[0]:
        raise Unusable(f"'{name}' is built in and stays")
    if _kind_uses(store, name):
        raise NeedsDecision(f"'{name}' is in use: end or move its records first")
    with store.txn():
        store.db.execute("DELETE FROM kinds WHERE name = ?", (name,))
        store.log(Action.KIND_DROP, "kind", name, actor, "unused")


def _kind_uses(store: MemoryStore, name: str) -> int:
    return int(
        store.db.execute(
            "SELECT (SELECT count(*) FROM records WHERE kind = ?)"
            " + (SELECT count(*) FROM entities WHERE kind = ?)",
            (name, name),
        ).fetchone()[0]
    )


def _cut(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _item(
    category: str, question: str, options: list[str], recommend: int
) -> dict[str, Any]:
    return {
        "category": category,
        "question": question,
        "options": options,
        "recommend": recommend,
    }


def _overdue(store: MemoryStore) -> list[dict[str, Any]]:
    today = datetime.fromisoformat(store.now()).date().isoformat()
    rows = store.db.execute(
        f"SELECT r.id, r.title, {due_date_sql()} FROM records r"
        f" WHERE r.kind = 'commitment' AND r.valid_from IS NOT NULL AND {_CURRENT}"
        f" AND {due_date_sql()} < :today ORDER BY r.valid_from, r.id LIMIT :limit",
        {"now": store.now(), "today": today, "limit": REVIEW_MAX},
    ).fetchall()
    return [
        _item(
            "overdue-commitment",
            f"r{rid} was due {due}: {_cut(title)}. What now?",
            [
                f"Done | `ea end r{rid} --reason done`",
                f"Dropped | `ea end r{rid} --reason dropped`",
                "Still open | leave it; it is asked about again next week",
            ],
            3,
        )
        for rid, title, due in rows
    ]


def _fuzzy(store: MemoryStore) -> list[dict[str, Any]]:
    rows = store.db.execute(
        f"SELECT r.id, r.kind, r.title, r.body FROM records r WHERE {_CURRENT}"
        " ORDER BY r.id",
        {"now": store.now()},
    ).fetchall()
    titles = {rid: title for rid, _kind, title, _body in rows}
    seen: set[tuple[int, int]] = set()
    items = []
    for rid, kind, title, body in rows:
        for other, _title in similar_records(
            store,
            kind=kind,
            text=f"{title} {body}",
            entity_ids=list(_about(store, rid)),
        ):
            pair = (min(rid, other), max(rid, other))
            if other == rid or pair in seen:
                continue
            seen.add(pair)
            keep, drop = pair
            items.append(
                _item(
                    "fuzzy-merge",
                    f"r{keep} '{_cut(titles[keep], 40)}' and r{drop}"
                    f" '{_cut(titles[drop], 40)}' look alike: merge them?",
                    [
                        f"Merge | `ea hygiene merge r{keep} r{drop}`",
                        "Keep both | they are different things; nothing to do",
                    ],
                    1,
                )
            )
    return items[:REVIEW_MAX]


def _stale_records(store: MemoryStore) -> list[dict[str, Any]]:
    rows = store.db.execute(
        f"SELECT r.id, r.title FROM records r WHERE r.stale_at IS NOT NULL AND {_CURRENT}"
        f" AND NOT (r.kind = 'commitment' AND r.valid_from IS NOT NULL"
        f"  AND {due_date_sql()} < :today) ORDER BY r.last_confirmed, r.id LIMIT :limit",
        {
            "now": store.now(),
            "today": datetime.fromisoformat(store.now()).date().isoformat(),
            "limit": REVIEW_MAX,
        },
    ).fetchall()
    return [
        _item(
            "stale-record",
            f"r{rid} is untouched for {STALE_DAYS} days: {_cut(title)}. Keep or drop?",
            [
                f"Keep | `ea confirm r{rid} --source principal`",
                f"Drop | `ea end r{rid} --reason 'stale, dropped on review'`",
            ],
            1,
        )
        for rid, title in rows
    ]


def _unused_kinds(store: MemoryStore) -> list[dict[str, Any]]:
    names = [
        row[0]
        for row in store.db.execute(
            "SELECT name FROM kinds WHERE builtin = 0 ORDER BY name"
        )
    ]
    return [
        _item(
            "unused-kind",
            f"{name} is a kind nothing uses. Remove it?",
            [
                f"Remove | `ea hygiene drop-kind {name}`",
                "Keep | leave it for later",
            ],
            1,
        )
        for name in names
        if not _kind_uses(store, name)
    ][:REVIEW_MAX]


def _stale_gists(store: MemoryStore) -> list[dict[str, Any]]:
    rows = store.db.execute(
        "SELECT id, name, gist FROM entities WHERE gist != '' AND last_confirmed < ?"
        " ORDER BY last_confirmed, id LIMIT ?",
        (_cutoff(store), REVIEW_MAX),
    ).fetchall()
    return [
        _item(
            "stale-gist",
            f"{name} has a gist not confirmed for {STALE_DAYS} days: '{_cut(gist)}'."
            " Still right?",
            [
                f"Still right | `ea confirm e{eid} --source principal`",
                "Out of date | leave it; tell the agent what changed",
            ],
            1,
        )
        for eid, name, gist in rows
    ]


def review_items(
    store: MemoryStore, asked: frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    """The judgement calls, as `ea ask choice` items: question, options, recommended one.

    A question in `asked` (an ask still open on the ledger) is not offered again.
    """
    items = [
        *_overdue(store),
        *_fuzzy(store),
        *_stale_records(store),
        *_unused_kinds(store),
        *_stale_gists(store),
    ]
    return [item for item in items if item["question"] not in asked]


def run_hygiene(
    store: MemoryStore, actor: str, asked: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """Do the deterministic work and report it with the review items still to ask.

    `asked` holds the questions already open as asks, so a week's run does not file them
    twice.
    """
    merged = merge_exact_duplicates(store, actor)
    flagged = flag_stale(store)
    return {
        "merged": merged,
        "flagged": flagged,
        "maintenance": maintain(store),
        "review": review_items(store, asked),
    }
