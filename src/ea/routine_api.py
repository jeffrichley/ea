"""The routines' routes, `/agent/routines`: add, list, show and remove, for agents.

A routine belongs to the agent that adds it. Anyone may read; the owner or the
Assistant removes. Adding or removing wakes the daemon's loop so it re-reads the
earliest fire time.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ea.api_common import refuse
from ea.ledger import ASSISTANT
from ea.routine_loop import RoutineLoop
from ea.routines import (
    AtTrigger,
    NewRoutine,
    OnSignal,
    Routine,
    Routines,
    RunJob,
    Trigger,
)
from ea.signals import parse_filter
from ea.task_api import parse_time
from ea.tokens import AgentSession


class RoutineOut(BaseModel):
    """A routine."""

    id: str
    name: str
    owner: str
    thread_id: str | None
    trigger: dict[str, Any]
    job: dict[str, Any]
    output: dict[str, Any]
    state: str
    pause_reason: str | None
    consecutive_failures: int
    next_fire_at: str | None
    last_fired_at: str | None
    created_at: str
    updated_at: str


class NewRoutineBody(BaseModel):
    """What `ea routine add` sends: a trigger (`at`, or `on` with a `filter`) and a prompt."""

    at: str | None = None
    on: str | None = None
    filter: list[str] = []
    prompt: str
    name: str | None = None


def _trigger(body: NewRoutineBody) -> Trigger:
    """The trigger the body asks for: exactly one of `at` and `on`, or refuse."""
    if (body.at is None) == (body.on is None):
        raise refuse(422, "pass one trigger: `--at <time>` or `--on <signal>`")
    if body.on is not None:
        return OnSignal(on=body.on, filter=parse_filter(body.filter))
    when = parse_time(body.at, "--at")
    assert when is not None  # `at` was given
    return AtTrigger(at=when)


def routine_out(routine: Routine) -> RoutineOut:
    """A routine as the API carries it."""
    return RoutineOut(
        id=routine.id,
        name=routine.name,
        owner=routine.owner,
        thread_id=routine.thread_id,
        trigger=routine.trigger.model_dump(mode="json"),
        job=routine.job.model_dump(mode="json"),
        output=routine.output.model_dump(mode="json"),
        state=routine.state,
        pause_reason=routine.pause_reason,
        consecutive_failures=routine.consecutive_failures,
        next_fire_at=routine.next_fire_at,
        last_fired_at=routine.last_fired_at,
        created_at=routine.created_at,
        updated_at=routine.updated_at,
    )


def routine_router(
    routines: Routines,
    loop: RoutineLoop,
    current_session: Callable[..., AgentSession],
) -> APIRouter:
    """Routes for agents to manage routines, under `/agent/routines`."""
    router = APIRouter(prefix="/agent/routines")
    acting = Annotated[AgentSession, Depends(current_session)]

    @router.post("", response_model=RoutineOut, status_code=201)
    async def add(body: NewRoutineBody, session: acting) -> RoutineOut:
        routine = routines.create(
            NewRoutine(
                owner=session.agent,
                trigger=_trigger(body),
                job=RunJob(prompt=body.prompt),
                thread_id=session.thread_id,
                name=body.name,
            )
        )
        loop.wake()
        return routine_out(routine)

    @router.get(
        "", response_model=list[RoutineOut], dependencies=[Depends(current_session)]
    )
    async def list_routines(owner: str | None = None) -> list[RoutineOut]:
        return [routine_out(r) for r in routines.list_all(owner)]

    @router.get(
        "/{ref}", response_model=RoutineOut, dependencies=[Depends(current_session)]
    )
    async def show(ref: str) -> RoutineOut:
        return routine_out(routines.resolve(ref))

    @router.delete("/{ref}", response_model=RoutineOut)
    async def remove(ref: str, session: acting) -> RoutineOut:
        routine = routines.resolve(ref)
        if session.agent not in (routine.owner, ASSISTANT):
            raise refuse(
                403,
                f"{routine.name} is {routine.owner}'s: "
                f"ask them, or ask the {ASSISTANT} to run `ea routine rm {routine.id}`",
            )
        routines.remove(routine)
        loop.wake()
        return routine_out(routine)

    return router
