"""The graph of the agents' Stores, for the PWA's graph view.

`GET /memory/graph` is read-only for the principal. With `agent` it is that agent's
Store; without, every Store's, merged (the Assistant's view spans the team).
"""

import re
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from ea.api_common import refuse
from ea.memory.graph import store_graph
from ea.memory.stores import MemoryStores

_NAME = re.compile(r"[A-Za-z0-9_-]+")


class CardOut(BaseModel):
    """What a node's card shows."""

    text: str
    source: str
    last_confirmed: str
    valid_to: str | None = None


class NodeOut(BaseModel):
    """An entity or a record."""

    id: str
    agent: str
    ref: str
    type: str
    kind: str
    label: str
    current: bool
    card: CardOut


class EdgeOut(BaseModel):
    """A link, between node ids."""

    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    type: str


class GraphOut(BaseModel):
    """Stores as a graph; `agents` lists every Store there is, whatever was asked."""

    agents: list[str]
    nodes: list[NodeOut]
    edges: list[EdgeOut]


def graph_router() -> APIRouter:
    """The principal's graph route."""
    router = APIRouter(prefix="/memory")

    @router.get("/graph", response_model=GraphOut, response_model_by_alias=True)
    def graph(request: Request, agent: str | None = None) -> dict[str, Any]:
        stores: MemoryStores = request.app.state.memory
        agents = stores.agents()
        if agent is not None and (not _NAME.fullmatch(agent) or agent not in agents):
            raise refuse(404, f"no Store for {agent}: `ea status` lists the agents")
        merged: dict[str, Any] = {"agents": agents, "nodes": [], "edges": []}
        for name in [agent] if agent is not None else agents:
            store = stores.open(name)
            try:
                part = store_graph(store, name)
            finally:
                store.close()
            merged["nodes"] += part["nodes"]
            merged["edges"] += part["edges"]
        return merged

    return router
