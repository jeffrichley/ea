"""Finding the current records a new write would duplicate."""

from ea.memory.store import MemoryStore, current_record_sql
from ea.memory.text import index_text

SIMILAR = 0.5  # shared words over all words (Jaccard) at which two records are alike


def similar_records(
    store: MemoryStore, *, kind: str, text: str, entity_ids: list[int]
) -> list[tuple[int, str]]:
    """The current records of `kind` about any of `entity_ids` whose words match `text`.

    Returns `(id, title)` pairs, the likeliest first.
    """
    words = set(index_text(text, store.language).split())
    if not words or not entity_ids:
        return []
    params: dict[str, object] = {"kind": kind, "now": store.now()}
    names = []
    for number, entity_id in enumerate(entity_ids):
        params[f"e{number}"] = entity_id
        names.append(f":e{number}")
    rows = store.db.execute(
        "SELECT DISTINCT records.id, records.title, records.stems FROM records"
        " JOIN links ON links.from_kind = 'record' AND links.from_id = records.id"
        " AND links.type = 'about' AND links.to_kind = 'entity'"
        f" WHERE records.kind = :kind AND links.to_id IN ({', '.join(names)})"
        f" AND {current_record_sql()}",
        params,
    ).fetchall()
    scored = []
    for record_id, title, stems in rows:
        other = set(stems.split())
        score = len(words & other) / len(words | other) if other else 0.0
        if score >= SIMILAR:
            scored.append((score, record_id, title))
    return [(rid, title) for _score, rid, title in sorted(scored, reverse=True)]
