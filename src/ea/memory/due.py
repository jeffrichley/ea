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


PRINCIPAL = "principal"


def due_fields(due: str | None, owed_by: str | None = None) -> str | None:
    """The `fields` JSON for a record with this due date and debtor; None for no fields."""
    fields = {
        key: value for key, value in (("due", due), ("owed_by", owed_by)) if value
    }
    return json.dumps(fields) if fields else None


def principal_item(store: MemoryStore, record_id: int) -> tuple[str, str] | None:
    """(title, due date) of a commitment the principal owes by a date, else None.

    Such a commitment has an item on the ledger (`ea.commitment_tasks`).
    """
    row = store.db.execute(
        "SELECT title, json_extract(fields, '$.owed_by'), "
        f"{due_sql('records')} FROM records WHERE id = ? AND kind = 'commitment'",
        (record_id,),
    ).fetchone()
    if row is None or row[1] != PRINCIPAL or row[2] is None:
        return None
    return row[0], row[2]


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
