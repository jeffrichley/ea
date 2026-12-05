"""The ledger's routes: `/agent/tasks` for agents, and `/tasks` for the principal.

The principal reads the ledger and closes their own tasks (`POST /tasks/{id}/done`).

Who may do what is decided here: the assignee finishes or blocks a task, the requester
or assignee depends, cancels, and the requester, assignee or Assistant reassigns. Every
change that could start work kicks the worker manager.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ea.api_common import refuse
from ea.ledger import ASK_KINDS, ASSISTANT, PRINCIPAL, Ledger, NewTask, Run, Task
from ea.store import make_gist
from ea.tokens import AgentSession
from ea.workers import WorkerManager

PRINCIPAL_DONE = "done by the principal"


class TaskOut(BaseModel):
    """A task on the ledger."""

    id: str
    name: str
    kind: str
    assignee: str
    requester: str
    status: str
    brief: str
    due: str | None
    thread_id: str | None
    parent_id: str | None
    result_gist: str | None
    result_refs: list[str]
    block_reason: str | None
    max_turns: int | None
    max_seconds: float | None
    model: str | None
    routine_id: str | None
    cause_routine_id: str | None
    signal_depth: int
    quiet: bool
    created_at: str
    updated_at: str
    blocked_by: list[str]


class RunOut(BaseModel):
    """One run of a task."""

    id: str
    task_id: str | None
    agent: str
    kind: str
    trigger: str
    model: str | None
    started_at: str
    ended_at: str | None
    turns: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    outcome: str
    error_gist: str | None
    session_id: str | None
    transcript: str | None


class Blocker(BaseModel):
    """A task this one waits for, and whether it is still open."""

    id: str
    name: str
    status: str


class TaskDetail(TaskOut):
    """A task with its runs and its blockers' names and states."""

    runs: list[RunOut]
    blockers: list[Blocker]


class NewTaskBody(BaseModel):
    """What `ea task create` sends."""

    name: str
    assignee: str | None = None
    kind: str = "task"
    brief: str = ""
    thread_id: str | None = None
    due: str | None = None
    not_before: str | None = None  # refused; kept so an old caller is told where to go
    parent: str | None = None
    blocked_by: list[str] = Field(default_factory=list)
    max_turns: int | None = None
    max_seconds: float | None = None
    model: str | None = None


class DoneBody(BaseModel):
    """The result a task is closed with."""

    gist: str
    refs: list[str] = Field(default_factory=list)
    quiet: bool = False


class PrincipalDoneBody(BaseModel):
    """The optional note the principal closes their own task with."""

    note: str | None = None


class BlockBody(BaseModel):
    """Why a task stops, and optionally the task it waits for."""

    reason: str
    on: str | None = None


class DependBody(BaseModel):
    """The task another task waits for."""

    on: str


class AssignBody(BaseModel):
    """Who a task goes to, and its due date if it goes to the principal."""

    assignee: str
    due: str | None = None


def parse_time(text: str | None, flag: str) -> datetime | None:
    """Read an ISO 8601 time (UTC if it names no zone), or refuse."""
    if text is None:
        return None
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        raise refuse(
            422, f"{flag} is not a time: write it like 2026-12-05T09:00Z"
        ) from None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def task_out(task: Task) -> TaskOut:
    """A task as the API carries it."""
    return TaskOut(**{**task.__dict__, "blocked_by": list(task.blocked_by)})


def run_out(run: Run) -> RunOut:
    """A run as the API carries it."""
    return RunOut(**run.__dict__)


def _detail(ledger: Ledger, task: Task, runs: list[RunOut] | None = None) -> TaskDetail:
    if runs is None:
        runs = [run_out(r) for r in ledger.list_runs(task.id)]
    blockers = [
        Blocker(id=b.id, name=b.name, status=b.status)
        for b in map(ledger.require, task.blocked_by)
    ]
    return TaskDetail(**task_out(task).model_dump(), runs=runs, blockers=blockers)


def _refuse_ask_kind(kind: str) -> None:
    if kind in ASK_KINDS:
        raise refuse(
            403, f"a {kind} is filed with `ea ask {kind}`, not `ea task create`"
        )


def _refuse_ask_cancel(task: Task) -> None:
    if task.kind in ASK_KINDS:
        raise refuse(403, f"withdraw {task.name} with `ea ask withdraw {task.name}`")


def _require_party(task: Task, session: AgentSession, who: tuple[str, ...]) -> None:
    if session.agent not in who:
        raise refuse(
            403,
            f"{session.agent} may not change {task.name}: "
            f"it is {task.requester}'s task for {task.assignee}, "
            f"see `ea task show {task.name}`",
        )


def _require_assignee(task: Task, session: AgentSession) -> None:
    if task.assignee == PRINCIPAL:
        raise refuse(
            403,
            f"{task.name} is the principal's: only the principal closes it, "
            f"`ea task cancel {task.name}` withdraws it",
        )
    if session.agent != task.assignee:
        raise refuse(
            403,
            f"{task.name} is {task.assignee}'s, not {session.agent}'s: "
            f"ask them, or `ea task assign {task.name} {session.agent}`",
        )


def task_router(
    ledger: Ledger,
    workers: WorkerManager,
    current_session: Callable[..., AgentSession],
) -> APIRouter:
    """Routes for agents to work the ledger, under `/agent/tasks`."""
    router = APIRouter(prefix="/agent/tasks")
    acting = Annotated[AgentSession, Depends(current_session)]

    @router.post("", response_model=TaskOut, status_code=201)
    async def create(body: NewTaskBody, session: acting) -> TaskOut:
        _refuse_ask_kind(body.kind)
        if body.not_before is not None:
            raise refuse(
                422,
                "a task does not wait for a time: for work later, "
                "`ea routine add --at <time>`",
            )
        new = NewTask(
            name=body.name,
            assignee=body.assignee or session.agent,
            requester=session.agent,
            kind=body.kind,
            brief=body.brief,
            thread_id=body.thread_id or session.thread_id,
            due=parse_time(body.due, "--due"),
            parent_id=ledger.resolve(body.parent).id if body.parent else None,
            blocked_by=[ledger.resolve(b).id for b in body.blocked_by],
            max_turns=body.max_turns,
            max_seconds=body.max_seconds,
            model=body.model,
        )
        task = ledger.create(new)
        workers.kick()
        return task_out(task)

    @router.get(
        "", response_model=list[TaskOut], dependencies=[Depends(current_session)]
    )
    async def list_tasks(
        assignee: str | None = None,
        status: str | None = None,
        thread: str | None = None,
    ) -> list[TaskOut]:
        return [task_out(t) for t in ledger.tasks(assignee, status, thread)]

    @router.get(
        "/{ref}", response_model=TaskDetail, dependencies=[Depends(current_session)]
    )
    async def show(ref: str) -> TaskDetail:
        return _detail(ledger, ledger.resolve(ref))

    @router.post("/{ref}/done", response_model=TaskOut)
    async def done(ref: str, body: DoneBody, session: acting) -> TaskOut:
        task = ledger.resolve(ref)
        _require_assignee(task, session)
        closed = ledger.done(task, body.gist, body.refs, quiet=body.quiet)
        workers.kick()
        return task_out(closed)

    @router.post("/{ref}/block", response_model=TaskOut)
    async def block(ref: str, body: BlockBody, session: acting) -> TaskOut:
        task = ledger.resolve(ref)
        _require_assignee(task, session)
        on = ledger.resolve(body.on) if body.on else None
        stopped = ledger.block(task, body.reason, on)
        workers.kick()
        return task_out(stopped)

    @router.post("/{ref}/depend", response_model=TaskOut)
    async def depend(ref: str, body: DependBody, session: acting) -> TaskOut:
        task = ledger.resolve(ref)
        _require_party(task, session, (task.requester, task.assignee))
        return task_out(ledger.add_blocker(task.id, ledger.resolve(body.on).id))

    @router.post("/{ref}/assign", response_model=TaskOut)
    async def assign(ref: str, body: AssignBody, session: acting) -> TaskOut:
        task = ledger.resolve(ref)
        _require_party(task, session, (task.requester, task.assignee, ASSISTANT))
        moved = ledger.assign(task, body.assignee, parse_time(body.due, "--due"))
        workers.kick()
        return task_out(moved)

    @router.post("/{ref}/cancel", response_model=TaskOut)
    async def cancel(ref: str, session: acting) -> TaskOut:
        task = ledger.resolve(ref)
        _refuse_ask_cancel(task)
        _require_party(task, session, (task.requester, task.assignee))
        cancelled = ledger.cancel(task)
        workers.kick()
        return task_out(cancelled)

    return router


def _require_principals(task: Task) -> None:
    if task.assignee != PRINCIPAL:
        raise refuse(
            403,
            f"{task.name} is {task.assignee}'s, not yours to close: "
            f"`ea task cancel {task.name}` withdraws it",
        )


def principal_router(ledger: Ledger, workers: WorkerManager) -> APIRouter:
    """Routes for the principal: the ledger, one task, and closing their own task."""
    router = APIRouter(prefix="/tasks")

    @router.get("", response_model=list[TaskDetail])
    def list_tasks(
        assignee: str | None = None,
        status: str | None = None,
        thread: str | None = None,
    ) -> list[TaskDetail]:
        runs: dict[str, list[RunOut]] = {}
        for run in ledger.list_runs():
            if run.task_id is not None:
                runs.setdefault(run.task_id, []).append(run_out(run))
        return [
            _detail(ledger, t, runs.get(t.id, []))
            for t in ledger.tasks(assignee, status, thread)
        ]

    @router.get("/{task_id}", response_model=TaskDetail)
    def show(task_id: str) -> TaskDetail:
        return _detail(ledger, ledger.require(task_id))

    @router.post("/{task_id}/done", response_model=TaskOut)
    async def done(task_id: str, body: PrincipalDoneBody) -> TaskOut:
        task = ledger.require(task_id)
        _require_principals(task)
        note = (body.note or "").strip()
        closed = ledger.done(task, make_gist(note) if note else PRINCIPAL_DONE, [])
        if task.requester != PRINCIPAL:
            # The way a worker's blocked task reaches its requester: a notice.
            ledger.add_notice(
                task.requester,
                make_gist(
                    f"{task.name} is done: {note}" if note else f"{task.name} is done"
                ),
                urgent=False,
                thread_id=task.thread_id,
                task_id=task.id,
            )
        workers.kick()
        return task_out(closed)

    return router
