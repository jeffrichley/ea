"""Agent-defined kinds, and the guard that keeps them from multiplying.

The guard is plain code, no model call: a new kind is refused when its name normalizes
to an existing kind's, is a few edits from one, or shares most of its fields with one.
`--override` with a reason gets past it, and the reason goes in the change log.
"""

import json
import re

from ea.memory.errors import NeedsDecision, Unusable
from ea.memory.models import Action
from ea.memory.store import MemoryStore

FIELD_OVERLAP_PERCENT = 70
SHORT_NAME = 6  # normalized names shorter than this tolerate one edit, not two
SHORT_DISTANCE = 1
LONG_DISTANCE = 2


def normalize_name(name: str) -> str:
    """Lower-case letters and digits only, with a plural `s` dropped."""
    squashed = re.sub(r"[^a-z0-9]", "", name.lower())
    return squashed[:-1] if squashed.endswith("s") and len(squashed) > 1 else squashed


def _distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(
                min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb))
            )
        previous = current
    return previous[-1]


def _normalize_field(field: str) -> str:
    return " ".join(field.lower().split())


def similar_kinds(
    name: str, new_fields: list[str], existing: list[tuple[str, list[str]]]
) -> list[str]:
    """Names of the existing kinds `name` and its fields are too close to."""
    norm = normalize_name(name)
    mine = {_normalize_field(f) for f in new_fields}
    found = []
    for other, other_fields in existing:
        other_norm = normalize_name(other)
        shortest = min(len(norm), len(other_norm))
        limit = SHORT_DISTANCE if shortest < SHORT_NAME else LONG_DISTANCE
        theirs = {_normalize_field(f) for f in other_fields}
        union = len(mine | theirs)
        overlapping = (
            bool(mine & theirs)
            and len(mine & theirs) * 100 >= FIELD_OVERLAP_PERCENT * union
        )
        if norm == other_norm or _distance(norm, other_norm) <= limit or overlapping:
            found.append(other)
    return found


def list_kinds(store: MemoryStore) -> list[dict[str, object]]:
    """Every kind, built-in first: name, scope, description, fields."""
    rows = store.db.execute(
        "SELECT name, applies_to, description, fields, builtin FROM kinds"
        " ORDER BY builtin DESC, applies_to, name"
    ).fetchall()
    return [
        {
            "name": name,
            "applies_to": applies_to,
            "description": description,
            "fields": json.loads(fields) if fields else [],
            "builtin": bool(builtin),
        }
        for name, applies_to, description, fields, builtin in rows
    ]


def create_kind(  # noqa: PLR0913 -- the verb's own flags
    store: MemoryStore,
    *,
    name: str,
    applies_to: str,
    description: str | None,
    fields: list[str],
    actor: str,
    override: bool = False,
    reason: str | None = None,
) -> str:
    """Make a kind; returns its stored name. Refuses a close one unless overridden."""
    name = " ".join(name.lower().split())
    if not name:
        raise Unusable("missing kind name")
    if applies_to not in ("entity", "record"):
        raise Unusable("--applies-to is `entity` or `record`")
    if description is None or not description.strip():
        raise Unusable("missing --description: one line saying what the kind holds")
    if override and (reason is None or not reason.strip()):
        raise Unusable("--override needs --reason: say why this kind is different")
    cleaned = [_normalize_field(f) for f in fields if f.strip()]
    existing = [
        (row[0], json.loads(row[1]) if row[1] else [])
        for row in store.db.execute("SELECT name, fields FROM kinds")
    ]
    similar = similar_kinds(name, cleaned, existing)
    if similar and not override:
        raise NeedsDecision(
            f"kind '{name}' is too close to {', '.join(similar)}: use that kind. "
            'Re-run with `--override --reason "..."` only when this is a genuinely '
            "different grouping (overriding is right); wrong when it is the same "
            "thing under a new name"
        )
    with store.txn():
        store.db.execute(
            "INSERT INTO kinds(name, applies_to, description, fields, builtin)"
            " VALUES (?, ?, ?, ?, 0)",
            (name, applies_to, description.strip(), json.dumps(cleaned)),
        )
        store.log(Action.KIND_CREATE, "kind", name, actor, applies_to=applies_to)
        if similar:
            store.log(
                Action.KIND_OVERRIDE, "kind", name, actor, reason, similar=similar
            )
    return name
