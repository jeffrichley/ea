"""A small made-up Store for the recall eval's own label set (`docs/recall-eval/`).

Everything here is invented. Ids are stable because the order below is fixed: the
labels in `docs/recall-eval/synthetic-labels.jsonl` name them. The Store's clock stands
at `AS_OF` when the records are written (each on its own day), and the labels' relative
dates are asked as of `AS_OF`.
"""

from datetime import UTC, datetime
from pathlib import Path

from ea.memory.language import adopt_language
from ea.memory.store import MemoryStore
from ea.memory.write import add_entity, write_record

AS_OF = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
SOURCE = "synthetic eval set"

ENTITIES = (  # e1.. in this order
    ("person", "Dana Reyes", "my dentist"),
    ("person", "Dana Whitfield", "my accountant"),
    ("organization", "Acme", "a client of the studio"),
    ("person", "Mira Okafor", "my landlord"),
    ("place", "Pine Street apartment", "where I live"),
    ("organization", "Lumen Labs", "an electronics supplier"),
    ("project", "Project Heron", "the website rebuild"),
    ("person", "Tom Hadley", "the plumber"),
    ("organization", "Harbor Credit Union", "my bank"),
)

# (day, kind, title, about, body): r1.. in this order, each written on its day.
RECORDS = (
    ("2026-05-12", "note", "Dentist cleaning booked", "Dana Reyes", "Thursday at 9."),
    ("2026-05-20", "fact", "Tax return filed", "Dana Whitfield", "Refund expected."),
    ("2026-06-02", "note", "Acme wants a redesign", "Acme", "Budget is tight."),
    (
        "2026-06-03",
        "note",
        "Rent is due on the first",
        "Mira Okafor",
        "Pay by transfer.",
    ),
    ("2026-06-09", "note", "Sink leaks again", "Tom Hadley", "Replace the gasket."),
    (
        "2026-06-10",
        "note",
        "Sample boards ordered",
        "Lumen Labs",
        "Ships in two weeks.",
    ),
    ("2026-06-11", "note", "Heron launch moved", "Project Heron", "Now early July."),
    ("2026-06-12", "fact", "Account fee waived", "Harbor Credit Union", "For a year."),
)


def build(path: Path) -> MemoryStore:
    """Write the synthetic Store at `path` (which must not exist) and return it open."""
    now = [AS_OF]
    store = MemoryStore.open(path, lambda: now[0])
    adopt_language(store, "en")
    for kind, name, gist in ENTITIES:
        add_entity(store, kind=kind, name=name, gist=gist, source=SOURCE, actor="eval")
    for day, kind, title, about, body in RECORDS:
        now[0] = datetime.fromisoformat(day).replace(hour=9, tzinfo=UTC)
        write_record(
            store,
            kind=kind,
            title=title,
            about=[about],
            source=SOURCE,
            actor="eval",
            body=body,
            new=True,
        )
    return store
