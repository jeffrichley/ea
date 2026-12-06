"""One Store as a graph: its entities and records as nodes, its links as edges.

The PWA's graph view reads this through `GET /memory/graph`. A node carries its card
(what `ea show` gives, shortened) so selecting it needs no second request.
"""

from typing import Any

from ea.memory.show import BODY_BUDGET
from ea.memory.store import MemoryStore

MIRRORED = "superseded_by"  # the other half of `supersedes`; one edge draws the pair


def _node(  # noqa: PLR0913 -- one node's own fields
    agent: str,
    ref: str,
    *,
    node_type: str,
    kind: str,
    label: str,
    current: bool,
    card: dict[str, Any],
) -> dict[str, Any]:
    return {
        "id": f"{agent}/{ref}",
        "agent": agent,
        "ref": ref,
        "type": node_type,
        "kind": kind,
        "label": label,
        "current": current,
        "card": card,
    }


def store_graph(store: MemoryStore, agent: str) -> dict[str, list[dict[str, Any]]]:
    """`agent`'s Store as `{nodes, edges}`; node ids are `<agent>/<ref>`."""
    current = store.current_record_ids()
    nodes = [
        _node(
            agent,
            f"e{row[0]}",
            node_type="entity",
            kind=row[1],
            label=row[2],
            current=True,
            card={"text": row[3], "source": row[4], "last_confirmed": row[5]},
        )
        for row in store.db.execute(
            "SELECT id, kind, name, gist, source, last_confirmed FROM entities"
            " ORDER BY id"
        )
    ]
    nodes += [
        _node(
            agent,
            f"r{row[0]}",
            node_type="record",
            kind=row[1],
            label=row[2],
            current=row[0] in current,
            card={
                "text": row[3][:BODY_BUDGET],
                "source": row[4],
                "last_confirmed": row[5],
                "valid_to": row[6],
            },
        )
        for row in store.db.execute(
            "SELECT id, kind, title, body, source, last_confirmed, valid_to"
            " FROM records ORDER BY id"
        )
    ]
    edges = [
        {
            "from": f"{agent}/{from_kind[0]}{from_id}",
            "to": f"{agent}/{to_kind[0]}{to_id}",
            "type": link_type,
        }
        for from_kind, from_id, to_kind, to_id, link_type in store.db.execute(
            "SELECT from_kind, from_id, to_kind, to_id, type FROM links"
            " WHERE type != ? ORDER BY id",
            (MIRRORED,),
        )
    ]
    return {"nodes": nodes, "edges": edges}
