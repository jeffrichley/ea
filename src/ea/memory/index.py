"""`ea index` (L0) and `ea about` (L1): what an agent knows, computed at read time.

Nothing is generated on write and no model runs. L0 is ~3,000 characters with a hard cap
of 4,000 (a constant, tested for any store size): the next commands, commitments due in
7 days, kinds with counts and the top entities. L1 is one entity's card, ~1,500. Each
level names the next (`ea about`, then `ea show` / `ea find`). Output is deterministic
for a store's state. When over budget, the last rows of the least important section go
first and whole rows only; the header never does.

An entity ranks by `ln(1 + sum(age_days ** -0.5))` over its last ~10 write and confirm
days (its own and its records'), plus `links * ln(1 + live links)`, a due boost for an
open commitment due soon or overdue, and the pin weight. Reads never count. A
commitment's due date is its `valid_from`.
"""

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from ea.memory.settings import IndexSettings
from ea.memory.store import MemoryStore, current_record_sql
from ea.memory.write import resolve_entity

HARD_CAP = 4000  # a limit, never a setting
L0_BUDGET = 3000
L1_BUDGET = 1500
DUE_DAYS = 7
ROW_NAME = 40
ROW_GIST = 60
COMMITMENTS_MAX = 8
KINDS_MAX = 12
ENTITIES_MAX = 15

NEXT_L0 = (
    "Next: `ea about <entity>` for its card, `ea find <words>` to search,"
    " `ea show <id>` for one in full, `ea timeline` for what happened when."
)
_CURRENT = current_record_sql("r")


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _day(store: MemoryStore) -> date:
    return datetime.fromisoformat(store.now()).date()


@dataclass(frozen=True)
class Ranked:
    """An entity and the score that puts it where it is."""

    id: int
    kind: str
    name: str
    gist: str
    score: float


def _activity(store: MemoryStore, days: int) -> dict[int, list[date]]:
    """Each entity's latest `days` distinct write and confirm days (its own, its records')."""
    rows = store.db.execute(
        "WITH acts AS ("
        " SELECT subject_id AS eid, substr(at, 1, 10) AS day FROM confirmations"
        "  WHERE subject_kind = 'entity'"
        " UNION"
        " SELECT l.to_id, substr(c.at, 1, 10) FROM confirmations c JOIN links l"
        "  ON l.type = 'about' AND l.from_kind = 'record' AND l.from_id = c.subject_id"
        "  AND l.to_kind = 'entity' WHERE c.subject_kind = 'record'),"
        " ranked AS (SELECT eid, day,"
        "  row_number() OVER (PARTITION BY eid ORDER BY day DESC) AS n FROM acts)"
        " SELECT eid, day FROM ranked WHERE n <= ?",
        (days,),
    )
    out: dict[int, list[date]] = defaultdict(list)
    for entity_id, day in rows:
        out[entity_id].append(date.fromisoformat(day))
    return out


def _degrees(store: MemoryStore) -> dict[int, int]:
    """Live links at each entity: a link to or from a non-current record is not live."""
    rows = store.db.execute(
        "SELECT e.id, count(*) FROM links l"
        " LEFT JOIN records r ON l.from_kind = 'record' AND r.id = l.from_id"
        " LEFT JOIN records t ON l.to_kind = 'record' AND t.id = l.to_id"
        " JOIN entities e ON (l.from_kind = 'entity' AND l.from_id = e.id)"
        "  OR (l.to_kind = 'entity' AND l.to_id = e.id)"
        f" WHERE (r.id IS NULL OR ({_CURRENT}))"
        f" AND (t.id IS NULL OR ({current_record_sql('t')}))"
        " GROUP BY e.id",
        {"now": store.now()},
    )
    return dict(rows)


def _due_entities(store: MemoryStore, within: int) -> set[int]:
    """Entities with an open commitment due in `within` days or already overdue."""
    horizon = (_day(store) + timedelta(days=within)).isoformat()
    rows = store.db.execute(
        "SELECT DISTINCT l.to_id FROM records r JOIN links l ON l.type = 'about'"
        " AND l.from_kind = 'record' AND l.from_id = r.id AND l.to_kind = 'entity'"
        f" WHERE r.kind = 'commitment' AND r.valid_from IS NOT NULL AND ({_CURRENT})"
        " AND substr(r.valid_from, 1, 10) <= :horizon",
        {"now": store.now(), "horizon": horizon},
    )
    return {row[0] for row in rows}


def rank(store: MemoryStore, settings: IndexSettings) -> list[Ranked]:
    """Every entity, best first; ties go to the lower id."""
    today = _day(store)
    activity = _activity(store, settings.days)
    degrees = _degrees(store)
    due = _due_entities(store, settings.due_days)
    ranked = []
    for entity_id, kind, name, gist, pin in store.db.execute(
        "SELECT id, kind, name, gist, pin FROM entities"
    ).fetchall():
        recency = sum(
            max((today - day).days, 1) ** -0.5 for day in activity.get(entity_id, [])
        )
        score = (
            math.log(1 + recency)
            + settings.links * math.log(1 + degrees.get(entity_id, 0))
            + (settings.due if entity_id in due else 0.0)
            + (settings.pin if pin else 0.0)
        )
        ranked.append(Ranked(entity_id, kind, name, gist, score))
    return sorted(ranked, key=lambda r: (-r.score, r.id))


def _commitments(store: MemoryStore) -> tuple[list[dict[str, Any]], int]:
    """Open commitments due within a week or overdue, soonest first, and how many."""
    horizon = (_day(store) + timedelta(days=DUE_DAYS)).isoformat()
    rows = store.db.execute(
        "SELECT r.id, substr(r.valid_from, 1, 10), r.title FROM records r"
        f" WHERE r.kind = 'commitment' AND r.valid_from IS NOT NULL AND ({_CURRENT})"
        " AND substr(r.valid_from, 1, 10) <= :horizon ORDER BY r.valid_from, r.id",
        {"now": store.now(), "horizon": horizon},
    ).fetchall()
    items = [{"ref": f"r{i}", "due": due, "title": title} for i, due, title in rows]
    return items, len(items)


def _kinds(store: MemoryStore) -> list[dict[str, Any]]:
    """Kinds in use with counts (current records, all entities), biggest first."""
    rows = store.db.execute(
        "SELECT kind, 'entity', count(*) FROM entities GROUP BY kind"
        " UNION ALL SELECT r.kind, 'record', count(*) FROM records r"
        f" WHERE ({_CURRENT}) GROUP BY r.kind",
        {"now": store.now()},
    ).fetchall()
    return [
        {"kind": kind, "applies_to": applies, "count": count}
        for kind, applies, count in sorted(rows, key=lambda r: (-r[2], r[0]))
    ]


def index(store: MemoryStore, settings: IndexSettings) -> dict[str, Any]:
    """The L0 view as a dict: `text` is what is shown and injected, within the cap."""
    commitments, due_total = _commitments(store)
    kinds = _kinds(store)
    top = rank(store, settings)[:ENTITIES_MAX]
    sections = {
        "commitments": [
            f"{c['ref']} due {c['due']}: {_cut(c['title'], 80)}"
            for c in commitments[:COMMITMENTS_MAX]
        ],
        "kinds": [f"{_cut(k['kind'], 30)} ({k['count']})" for k in kinds[:KINDS_MAX]],
        "entities": [
            f"e{r.id} {_cut(r.kind, 20)}: {_cut(r.name, ROW_NAME)}"
            + (f" - {_cut(r.gist, ROW_GIST)}" if r.gist else "")
            for r in top
        ],
    }
    more = max(0, due_total - COMMITMENTS_MAX)
    text = _fit(sections, more)
    return {
        "text": text,
        "commitments": commitments[:COMMITMENTS_MAX],
        "commitments_more": more,
        "kinds": kinds[:KINDS_MAX],
        "entities": [
            {"ref": f"e{r.id}", "kind": r.kind, "name": r.name, "score": r.score}
            for r in top
        ],
    }


# Least important first, and the rows each keeps while it can: (section, floor).
_DROP_ORDER = (("entities", 5), ("kinds", 4), ("commitments", 3), ("entities", 0))


def _render(sections: dict[str, list[str]], more: int) -> str:
    lines = ["ea index (your Store)", NEXT_L0]
    commitments = sections["commitments"]
    if commitments:
        lines.append("Commitments due within 7 days:")
        lines += [f"  {row}" for row in commitments]
        if more:
            lines.append(f"  +{more} more: `ea timeline`")
    if sections["kinds"]:
        lines.append("Kinds (count):")
        lines.append("  " + ", ".join(sections["kinds"]))
    lines.append(
        "Top entities:" if sections["entities"] else "No entities yet: `ea add`."
    )
    lines += [f"  {row}" for row in sections["entities"]]
    return "\n".join(lines)


def _fit(sections: dict[str, list[str]], more: int) -> str:
    """Render, dropping the last rows of the least important sections to fit."""
    sections = {k: list(v) for k, v in sections.items()}
    text = _render(sections, more)
    for name, floor in _DROP_ORDER:
        while len(text) > L0_BUDGET and len(sections[name]) > floor:
            sections[name].pop()
            if name == "commitments":
                more += 1
            text = _render(sections, more)
    if len(text) > HARD_CAP:  # only reachable with absurd names; the header stays
        text = text[: HARD_CAP - 1].rsplit("\n", 1)[0]
    return text


def render_index(view: dict[str, Any]) -> str:
    """The L0 view as text."""
    return str(view["text"])


def about(store: MemoryStore, ref: str) -> dict[str, Any]:
    """The L1 card of an entity (an id like `e3` or its name): within `L1_BUDGET`."""
    entity = resolve_entity(store, ref)
    aliases = [
        row[0]
        for row in store.db.execute(
            "SELECT alias FROM aliases WHERE entity_id = ? ORDER BY alias", (entity.id,)
        )
    ]
    pin = store.db.execute(
        "SELECT pin FROM entities WHERE id = ?", (entity.id,)
    ).fetchone()[0]
    records = store.db.execute(
        "SELECT r.id, r.kind, r.title, substr(r.valid_from, 1, 10) FROM records r"
        " JOIN links l ON l.type = 'about' AND l.from_kind = 'record'"
        "  AND l.from_id = r.id AND l.to_kind = 'entity' AND l.to_id = :id"
        f" WHERE ({_CURRENT}) ORDER BY r.created_at DESC, r.id DESC",
        {"id": entity.id, "now": store.now()},
    ).fetchall()
    related = store.db.execute(
        "SELECT DISTINCT e.id, e.kind, e.name FROM links l JOIN entities e ON"
        " (l.from_kind = 'entity' AND l.from_id = :id AND l.to_kind = 'entity'"
        "  AND e.id = l.to_id) OR (l.to_kind = 'entity' AND l.to_id = :id"
        "  AND l.from_kind = 'entity' AND e.id = l.from_id) ORDER BY e.id",
        {"id": entity.id},
    ).fetchall()
    card = {
        "ref": entity.ref,
        "kind": entity.kind,
        "name": entity.name,
        "gist": entity.gist,
        "pinned": bool(pin),
        "aliases": aliases,
        "records": [
            {"ref": f"r{i}", "kind": k, "title": t, "due": due}
            for i, k, t, due in records
        ],
        "related": [{"ref": f"e{i}", "kind": k, "name": n} for i, k, n in related],
    }
    card["text"] = _fit_card(card)
    return card


def _fit_card(card: dict[str, Any]) -> str:
    records = [
        f"{r['ref']} {_cut(r['kind'], 20)}: {_cut(r['title'], 80)}"
        + (f" (due {r['due']})" if r["kind"] == "commitment" and r["due"] else "")
        for r in card["records"]
    ]
    related = [
        f"{r['ref']} {_cut(r['kind'], 20)}: {_cut(r['name'], 40)}"
        for r in card["related"]
    ]

    def render(records_shown: int, related_shown: int) -> str:
        lines = [
            f"{card['ref']} {_cut(card['kind'], 30)}: {_cut(card['name'], 80)}"
            + (" [pinned]" if card["pinned"] else ""),
            _cut(card["gist"], 140) if card["gist"] else "(no gist)",
        ]
        if card["aliases"]:
            lines.append("Also called: " + _cut(", ".join(card["aliases"]), 150))
        if records_shown:
            lines.append("Current records:")
            lines += [f"  {row}" for row in records[:records_shown]]
        if len(records) > records_shown:
            lines.append(f"  +{len(records) - records_shown} more: `ea find`")
        if related_shown:
            lines.append("Linked to:")
            lines += [f"  {row}" for row in related[:related_shown]]
        if len(related) > related_shown:
            lines.append(
                f"  +{len(related) - related_shown} more: `ea show {card['ref']}`"
            )
        lines.append(
            f"Next: `ea show {card['ref']}` in full, `ea find <words>` to search."
        )
        return "\n".join(lines)

    shown_records, shown_related = len(records), len(related)
    text = render(shown_records, shown_related)
    while len(text) > L1_BUDGET and (shown_records or shown_related):
        if shown_related > min(shown_related, 3) or not shown_records:
            shown_related -= 1
        else:
            shown_records -= 1
        text = render(shown_records, shown_related)
    return text[:L1_BUDGET]


def render_about(card: dict[str, Any]) -> str:
    """The L1 card as text."""
    return str(card["text"])
