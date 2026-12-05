"""Routes that keep the ledger's item for a commitment in step with its record.

An agent's `ea write`, `ea end` call `/agent/commitments` after the Store write; the
principal's `ea forget` (no token) calls the `/memory/commitments` route.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ea.api_common import Text
from ea.commitment_tasks import CommitmentTasks
from ea.tokens import AgentSession
from ea.workers import WorkerManager


class PutBody(BaseModel):
    """A commitment the principal owes: its record, title, due date and what it replaces."""

    ref: Text
    title: Text
    due: Text
    replaces: str | None = None


class CloseBody(BaseModel):
    """The record whose item to cancel."""

    ref: Text


class Closed(BaseModel):
    """Whether there was a live item to cancel."""

    closed: bool


class Item(BaseModel):
    """The ledger task that is the commitment's item."""

    task_id: str


def commitment_router(
    items: CommitmentTasks,
    workers: WorkerManager,
    current_session: Callable[..., AgentSession],
) -> APIRouter:
    """The agent routes under `/agent/commitments`, and the principal's cancel."""
    router = APIRouter()
    acting = Annotated[AgentSession, Depends(current_session)]

    @router.put("/agent/commitments", response_model=Item)
    async def put(body: PutBody, session: acting) -> Item:
        task = items.put(session.agent, body.ref, body.title, body.due, body.replaces)
        workers.kick()
        return Item(task_id=task.id)

    @router.post("/agent/commitments/close", response_model=Closed)
    async def close(body: CloseBody, session: acting) -> Closed:
        return Closed(closed=items.close(session.agent, body.ref))

    @router.post("/memory/commitments/{agent}/close", response_model=Closed)
    async def principal_close(agent: str, body: CloseBody) -> Closed:
        return Closed(closed=items.close(agent, body.ref))

    return router
