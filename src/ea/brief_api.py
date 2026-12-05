"""The Home brief: what needs the principal, what is moving, what got done.

`GET /brief` lays the ledger, the asks waiting in threads and the unthreaded notices out
for Home; `GET /brief/stream` says `changed` whenever the store is written, so Home
asks again. Read-only for the principal, except that a notice can be marked seen.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator
from datetime import timedelta

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ea.api_common import ItemOut, refuse
from ea.ledger import ASK_KINDS, BLOCKED, DONE, OPEN, PRINCIPAL, RUNNING, Ledger
from ea.push import Presence
from ea.sessions import item_data
from ea.store import Store
from ea.task_api import TaskOut, task_out
from ea.wake import WakeSummaries
from ea.workers import FAILURES

DONE_SHOWN = 20
HANDLED_WINDOW = timedelta(hours=24)  # what the headline's "handled" counts
_SEEN = "failure_seen:"  # settings key prefix: the run whose failure was dismissed
POLL_SECONDS = 0.25
KEEPALIVE_POLLS = 60


class FailureOut(BaseModel):
    """A task stopped by a run that went wrong."""

    task: TaskOut
    run_id: str
    outcome: str
    what: str
    at: str


class HomeNoticeOut(BaseModel):
    """A notice tied to no thread."""

    id: str
    gist: str
    urgent: bool
    created_at: str
    routine_id: str | None = None
    count: int = 1


class WakeOut(BaseModel):
    """One wake after sleep: what the routines did about the fires it missed."""

    at: str
    gist: str
    ran: int
    skipped: int
    failed: int
    kind: str


class BriefOut(BaseModel):
    """Everything Home shows."""

    asks: list[ItemOut]
    held: list[TaskOut]
    failures: list[FailureOut]
    notices: list[HomeNoticeOut]
    moving: list[TaskOut]
    done: list[TaskOut]
    handled: int
    wakes: list[WakeOut]


class Seen(BaseModel):
    """A notice or a failure marked seen: the id of what was."""

    id: str


def _failures(ledger: Ledger) -> list[FailureOut]:
    """Blocked tasks whose last run failed or hit a cap, naming what happened."""
    failed = []
    for task in ledger.tasks(status=BLOCKED):
        if task.routine_id is not None:
            continue  # a routine's failures reach Home as its routine's one card
        runs = [r for r in ledger.list_runs(task.id) if r.ended_at is not None]
        last = runs[-1] if runs else None
        if last is None or last.outcome not in FAILURES:
            continue
        failed.append(
            FailureOut(
                task=task_out(task),
                run_id=last.id,
                outcome=last.outcome,
                what=last.error_gist or task.block_reason or FAILURES[last.outcome],
                at=last.ended_at or task.updated_at,
            )
        )
    return failed


def _held(store: Store, ledger: Ledger) -> list[TaskOut]:
    """Open tasks for the principal that no item or held ask carries."""
    return [
        task_out(t)
        for t in ledger.tasks(assignee=PRINCIPAL, status=OPEN)
        if t.kind not in ASK_KINDS
        or (store.find_ask(t.id) is None and store.get_held_ask(t.id) is None)
    ]


def brief_router(
    store: Store, ledger: Ledger, presence: Presence | None = None
) -> APIRouter:
    """Routes for the principal's Home, under `/brief`."""
    router = APIRouter(prefix="/brief")

    @router.get("", response_model=BriefOut)
    def show() -> BriefOut:
        every = _failures(ledger)
        failed = {f.task.id for f in every}
        failures = [f for f in every if store.setting(_SEEN + f.task.id) != f.run_id]
        agents = [
            t
            for t in ledger.tasks()
            if t.assignee != PRINCIPAL and t.kind not in ASK_KINDS
        ]
        done = sorted(
            (t for t in agents if t.status == DONE),
            key=lambda t: t.updated_at,
            reverse=True,
        )
        since = (store.now() - HANDLED_WINDOW).isoformat()
        return BriefOut(
            asks=[
                ItemOut(**item_data(i))
                for i in (*store.waiting_asks(), *store.waiting_held_asks())
            ],
            held=_held(store, ledger),
            failures=failures,
            notices=[
                HomeNoticeOut(
                    id=n.id,
                    gist=n.gist,
                    urgent=n.urgent,
                    created_at=n.created_at,
                    routine_id=n.routine_id,
                    count=n.count,
                )
                for n in ledger.home_notices()
                if n.task_id not in failed
            ],
            moving=[task_out(t) for t in agents if t.status in (RUNNING, OPEN)],
            done=[task_out(t) for t in done[:DONE_SHOWN]],
            handled=sum(1 for t in done if t.updated_at >= since),
            wakes=[
                WakeOut(
                    at=w.at,
                    gist=w.gist,
                    ran=w.ran,
                    skipped=w.skipped,
                    failed=w.failed,
                    kind=w.kind,
                )
                for w in WakeSummaries(store).recent(store.now() - HANDLED_WINDOW)
            ],
        )

    @router.post("/notices/{notice_id}/seen", response_model=Seen)
    def seen(notice_id: str) -> Seen:
        ledger.mark_seen(notice_id)
        return Seen(id=notice_id)

    @router.post("/failures/{task_id}/seen", response_model=Seen)
    def failure_seen(task_id: str) -> Seen:
        """Stop showing a task's failure on Home; the task itself is untouched."""
        failure = next((f for f in _failures(ledger) if f.task.id == task_id), None)
        if failure is None:
            raise refuse(404, f"no failure to dismiss for task {task_id}")
        store.set_setting(_SEEN + task_id, failure.run_id)
        return Seen(id=task_id)

    @router.get("/stream", response_class=StreamingResponse)
    async def stream() -> StreamingResponse:
        """Server-sent events: `hello` on opening, then `changed` after each write."""
        return StreamingResponse(
            _changes(store, presence),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    return router


async def _changes(store: Store, presence: Presence | None) -> AsyncIterator[str]:
    with presence.attend() if presence else contextlib.nullcontext():
        async for frame in _frames(store):
            yield frame


async def _frames(store: Store) -> AsyncIterator[str]:
    seen = store.revision
    yield "event: hello\ndata: {}\n\n"
    idle = 0
    while True:
        await asyncio.sleep(POLL_SECONDS)
        if store.revision != seen:
            seen = store.revision
            idle = 0
            yield "event: changed\ndata: {}\n\n"
        else:
            idle += 1
            if idle >= KEEPALIVE_POLLS:
                idle = 0
                yield ": keepalive\n\n"
