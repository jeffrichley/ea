"""Where a commitment's due date lives, and the one query for the open ones.

The date (`YYYY-MM-DD`) is the record's `due` field, in `records.fields`, so it is only
what the commitment says about itself and never what the record is valid from.
`due_sql` is the one place that knows that; `open_commitments_due_by` is the one
query `ea index` and `ea hygiene` both use.
"""

import json
from dataclasses import dataclass

from ea.memory.store import MemoryStore, current_record_sql


def due_sql(alias: str = "r") -> str:
    """A record's due date as SQL (`YYYY-MM-DD`, NULL when it has none)."""
    return f"substr(json_extract({alias}.fields, '$.due'), 1, 10)"


def due_fields(due: str | None) -> str | None:
    """The `fields` JSON for a record with this due date; None for no fields."""
    return None if due is None else json.dumps({"due": due})


@dataclass(frozen=True)
class DueCommitment:
    """An open commitment that has a due date."""

    id: int
    due: str
    title: str


def open_commitments_due_by(
    store: MemoryStore, horizon: str, *, before: bool = False
) -> list[DueCommitment]:
    """Current commitments due on or before `horizon` (strictly before, with `before`).

    Soonest first, then by id.
    """
    operator = "<" if before else "<="
    rows = store.db.execute(
        f"SELECT r.id, {due_sql()}, r.title FROM records r"
        f" WHERE r.kind = 'commitment' AND {due_sql()} IS NOT NULL"
        f" AND ({current_record_sql('r')}) AND {due_sql()} {operator} :horizon"
        " ORDER BY 2, r.id",
        {"now": store.now(), "horizon": horizon},
    ).fetchall()
    return [DueCommitment(*row) for row in rows]
