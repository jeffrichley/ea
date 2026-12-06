"""The ledger: the install's one list of tasks, and the runs and notices around it.

A task has a kind, an assignee (an agent, or the principal), a requester, a status, and
edges to the tasks that block it. It is *startable* when it is open, assigned to an
agent, has no open blocker, has no run going; the worker
manager starts a session for each startable task. A task is closed when done or
cancelled and never reopens: a redo is a new task, linked as a child or a dependent.

Statuses: `open` (waiting to start, or waiting on a blocker or the principal), `running` (a worker session has it), `blocked` (stopped with a reason,
until it is reassigned or cancelled), `done`, `cancelled`. A cancelled blocker no longer
holds anything back: dependents are released as if it were done.

Every refusal is raised through `refuse`, one line naming the next command.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Row

from ea.api_common import refuse
from ea.signals import Signals
from ea.store import (
    GIST_MAX,
    Store,
    notices_table,
    runs_table,
    task_edges_table,
    tasks_table,
    threads_table,
)

ASSISTANT = "assistant"
PRINCIPAL = "principal"

KINDS = ("task", "question", "approval", "choice", "secret", "review")
ASK_KINDS = (
    "approval",
    "choice",
    "secret",
)  # filed with `ea ask`, answered by the principal
OPEN = "open"
RUNNING = "running"
BLOCKED = "blocked"
DONE = "done"
CANCELLED = "cancelled"
CLOSED = (DONE, CANCELLED)

DEFAULT_MAX_TURNS = 100
DEFAULT_MAX_SECONDS = 15 * 60.0
REDELIVERY_MARGIN = 60.0
URGENT_WITHIN_SECONDS = 24 * 60 * 60


def effective_max_seconds(task: "Task") -> float:
    """The wall-clock cap on the task's runs: its own, or the default."""
    return task.max_seconds if task.max_seconds is not None else DEFAULT_MAX_SECONDS


def effective_max_turns(task: "Task") -> int:
    """The turn cap on the task's runs: its own, or the default."""
    return task.max_turns if task.max_turns is not None else DEFAULT_MAX_TURNS


def redelivery_timeout(max_seconds: float) -> float:
    """How long a run may sit unfinished before its task is sent again.

    Always longer than the cap, so a run is never sent again while it may still be
    going.
    """
    return max_seconds + REDELIVERY_MARGIN


@dataclass(frozen=True)
class Task:
    """One task on the ledger."""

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
    created_at: str
    updated_at: str
    blocked_by: tuple[str, ...] = ()
    signal_depth: int = 0
    cause_routine_id: str | None = None
    quiet: bool = False


@dataclass(frozen=True)
class Run:
    """One run, recorded from its start to its end."""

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
    delivery: str | None = None
    delivery_error: str | None = None
    routine_id: str | None = None


@dataclass(frozen=True)
class Notice:
    """Something the daemon tells an agent at its next turn."""

    id: str
    agent: str
    thread_id: str | None
    task_id: str | None
    run_id: str | None
    gist: str
    urgent: bool
    created_at: str
    delivered_at: str | None
    routine_id: str | None = None
    count: int = 1
    kind: str = "failure"
    card_key: str | None = None


@dataclass(frozen=True)
class NewTask:
    """What `create` needs to make a task."""

    name: str
    assignee: str
    requester: str
    kind: str = "task"
    brief: str = ""
    thread_id: str | None = None
    due: datetime | None = None
    parent_id: str | None = None
    blocked_by: list[str] = field(default_factory=list)
    max_turns: int | None = None
    max_seconds: float | None = None
    model: str | None = None
    routine_id: str | None = None
    signal_depth: int = 0
    cause_routine_id: str | None = None


@dataclass(frozen=True)
class RunEnd:
    """How a run ended, for `end_run`."""

    outcome: str
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    error_gist: str | None = None
    session_id: str | None = None
    transcript: str | None = None
    model: str | None = None


def _task(row: Row[Any], blocked_by: tuple[str, ...]) -> Task:
    # the `not_before` columns outlive the feature: old rows keep them, nothing reads them
    fields = {
        k: v
        for k, v in row._mapping.items()
        if k not in ("not_before", "not_before_reason")
    }
    return Task(**fields, blocked_by=blocked_by)


class Ledger:
    """Tasks, their blocked-by edges, runs and notices, over the daemon's store."""

    def __init__(
        self,
        store: Store,
        on_change: Callable[[Task], None] | None = None,
        signals: Signals | None = None,
    ) -> None:
        """Keep tasks in `store`, stamping times from its clock.

        `on_change` hears every task after it changes. Tasks created, assigned, done
        or blocked are recorded as signals (`signals`, else one over `store`).
        """
        self.signals = signals or Signals(store)
        self._store = store
        self._engine = store.engine
        self._on_change = on_change

    def _now(self) -> str:
        return self._store.now().isoformat()

    # --- reading ---------------------------------------------------------------

    def _load(self, conn: Connection, where: sa.ColumnElement[bool]) -> list[Task]:
        rows = conn.execute(
            sa.select(tasks_table).where(where).order_by(tasks_table.c.created_at)
        ).all()
        ids = [r.id for r in rows]
        edges: dict[str, list[str]] = {i: [] for i in ids}
        for edge in conn.execute(
            sa.select(task_edges_table).where(task_edges_table.c.task_id.in_(ids))
        ):
            edges[edge.task_id].append(edge.blocker_id)
        return [_task(r, tuple(sorted(edges[r.id]))) for r in rows]

    def get(self, task_id: str) -> Task | None:
        """Return the task with this id, or None."""
        with self._engine.connect() as conn:
            found = self._load(conn, tasks_table.c.id == task_id)
        return found[0] if found else None

    def require(self, task_id: str) -> Task:
        """Return the task with this id, or refuse."""
        task = self.get(task_id)
        if task is None:
            raise refuse(404, f"no task {task_id}: `ea task list` shows the ledger")
        return task

    def resolve(self, ref: str) -> Task:
        """Find a task by id, or by name; refuse if the name fits none or several.

        A name shared by several tasks resolves to the one that is still open, if
        exactly one is.
        """
        with self._engine.connect() as conn:
            by_id = self._load(conn, tasks_table.c.id == ref)
            if by_id:
                return by_id[0]
            named = self._load(conn, tasks_table.c.name == ref)
        if not named:
            raise refuse(404, f"no task called {ref}: `ea task list` shows the ledger")
        live = [t for t in named if t.status not in CLOSED]
        if len(named) == 1:
            return named[0]
        if len(live) == 1:
            return live[0]
        raise refuse(
            422,
            f"{len(named)} tasks are called {ref}: "
            f"name one by id, from `ea task list --json`",
        )

    def tasks(
        self,
        assignee: str | None = None,
        status: str | None = None,
        thread_id: str | None = None,
    ) -> list[Task]:
        """Return tasks, oldest first, narrowed by the filters given."""
        where: sa.ColumnElement[bool] = sa.true()
        if assignee is not None:
            where = sa.and_(where, tasks_table.c.assignee == assignee)
        if status is not None:
            where = sa.and_(where, tasks_table.c.status == status)
        if thread_id is not None:
            where = sa.and_(where, tasks_table.c.thread_id == thread_id)
        with self._engine.connect() as conn:
            return self._load(conn, where)

    def routine_going(self, routine_id: str) -> bool:
        """Whether a routine has a run going: a task of its own open or running."""
        with self._engine.connect() as conn:
            return (
                conn.execute(
                    sa.select(sa.literal(1)).where(
                        tasks_table.c.routine_id == routine_id,
                        tasks_table.c.status.in_((OPEN, RUNNING)),
                    )
                ).first()
                is not None
            )

    def open_blockers(self, task_id: str) -> list[str]:
        """Return the ids of the task's blockers that are not closed."""
        stmt = (
            sa.select(task_edges_table.c.blocker_id)
            .join(tasks_table, tasks_table.c.id == task_edges_table.c.blocker_id)
            .where(
                task_edges_table.c.task_id == task_id,
                tasks_table.c.status.not_in(CLOSED),
            )
        )
        with self._engine.connect() as conn:
            return [r[0] for r in conn.execute(stmt)]

    def startable(self) -> list[Task]:
        """Return the tasks a worker session should start now, oldest first."""
        live_run = (
            sa.select(sa.literal(1))
            .where(
                runs_table.c.task_id == tasks_table.c.id,
                runs_table.c.ended_at.is_(None),
            )
            .exists()
        )
        with self._engine.connect() as conn:
            candidates = self._load(
                conn,
                sa.and_(
                    tasks_table.c.status == OPEN,
                    tasks_table.c.assignee != PRINCIPAL,
                    sa.not_(live_run),
                ),
            )
        return [t for t in candidates if not self.open_blockers(t.id)]

    # --- changing tasks -------------------------------------------------------

    def create(self, new: NewTask) -> Task:
        """Add a task, or refuse a task that breaks the rules."""
        name = new.name.strip()
        self._check_new(new, name)
        cause, depth = new.cause_routine_id, new.signal_depth
        if new.routine_id is None and cause is None:
            cause, depth = (
                self.signals.acting_origin()
            )  # made by a run: its chain goes on
        task_id = uuid.uuid4().hex
        now = self._now()
        with self._engine.begin() as conn:
            self._require_refs(conn, new)
            conn.execute(
                sa.insert(tasks_table).values(
                    id=task_id,
                    name=name,
                    kind=new.kind,
                    assignee=new.assignee,
                    requester=new.requester,
                    status=OPEN,
                    brief=new.brief,
                    due=new.due.isoformat() if new.due else None,
                    thread_id=new.thread_id,
                    parent_id=new.parent_id,
                    result_refs=[],
                    max_turns=new.max_turns,
                    max_seconds=new.max_seconds,
                    model=new.model,
                    routine_id=new.routine_id,
                    signal_depth=depth,
                    cause_routine_id=cause,
                    created_at=now,
                    updated_at=now,
                )
            )
            for blocker in new.blocked_by:
                conn.execute(
                    sa.insert(task_edges_table).values(
                        task_id=task_id, blocker_id=blocker
                    )
                )
        task = self.require(task_id)
        self.signals.task("task.created", task)
        return task

    @staticmethod
    def _check_new(new: NewTask, name: str) -> None:
        if not name:
            raise refuse(422, "a task needs a name: `ea task create <name>`")
        if new.kind not in KINDS:
            raise refuse(422, f"kind is one of {', '.join(KINDS)}")
        if not new.assignee.strip():
            raise refuse(422, "a task needs an assignee: pass `--assignee <agent>`")
        if new.assignee == PRINCIPAL and new.due is None:
            raise refuse(
                422,
                "a task for the principal needs a due date: "
                "`ea task create <name> --assignee principal --due <time>`",
            )
        for flag, value in (
            ("max-turns", new.max_turns),
            ("max-seconds", new.max_seconds),
        ):
            if value is not None and value <= 0:
                raise refuse(422, f"--{flag} must be above zero")

    @staticmethod
    def _require_refs(conn: Connection, new: NewTask) -> None:
        if (
            new.thread_id is not None
            and conn.execute(
                sa.select(threads_table.c.id).where(threads_table.c.id == new.thread_id)
            ).first()
            is None
        ):
            raise refuse(404, "no such thread: `ea whoami` shows this session's thread")
        for ref in [*([new.parent_id] if new.parent_id else []), *new.blocked_by]:
            found = conn.execute(
                sa.select(tasks_table.c.id).where(tasks_table.c.id == ref)
            ).first()
            if found is None:
                raise refuse(404, f"no task {ref}: `ea task list` shows the ledger")

    def add_blocker(self, task_id: str, blocker_id: str) -> Task:
        """Make `task_id` wait for `blocker_id`; refuse an edge that closes a cycle."""
        task = self.require(task_id)
        blocker = self.require(blocker_id)
        if task.status in CLOSED:
            raise refuse(
                403,
                f"{task.name} is {task.status}: a redo is a new task, `ea task create`",
            )
        if self._reaches(blocker.id, task.id):
            raise refuse(
                422,
                f"{task.name} cannot wait for {blocker.name}: "
                "that would make a cycle, see `ea task show`",
            )
        with self._engine.begin() as conn:
            conn.execute(
                sa.delete(task_edges_table).where(
                    task_edges_table.c.task_id == task.id,
                    task_edges_table.c.blocker_id == blocker.id,
                )
            )
            conn.execute(
                sa.insert(task_edges_table).values(
                    task_id=task.id, blocker_id=blocker.id
                )
            )
        return self.require(task.id)

    def _reaches(self, start: str, target: str) -> bool:
        """Whether `target` is `start`, or something `start` waits for, all the way."""
        seen: set[str] = set()
        stack = [start]
        with self._engine.connect() as conn:
            while stack:
                current = stack.pop()
                if current == target:
                    return True
                if current in seen:
                    continue
                seen.add(current)
                stack.extend(
                    r[0]
                    for r in conn.execute(
                        sa.select(task_edges_table.c.blocker_id).where(
                            task_edges_table.c.task_id == current
                        )
                    )
                )
        return False

    def _require_live(self, task: Task) -> None:
        if task.status in CLOSED:
            raise refuse(
                403,
                f"{task.name} is {task.status} and stays so: "
                "a redo is a new task, `ea task create --parent`",
            )

    def done(
        self, task: Task, gist: str, refs: list[str], *, quiet: bool = False
    ) -> Task:
        """Close the task with its result; the gist is required, at most 200 chars.

        `quiet` says a routine run had nothing to report: its result is not delivered.
        """
        self._require_live(task)
        gist = gist.strip()
        if not gist:
            raise refuse(
                422, "done needs a result gist: `ea task done <task> --gist <text>`"
            )
        if len(gist) > GIST_MAX:
            raise refuse(
                422,
                f"the result gist is {len(gist)} chars, at most {GIST_MAX}: shorten it",
            )
        if blockers := self.open_blockers(task.id):
            raise refuse(
                403,
                f"{task.name} still waits for {len(blockers)} open task(s): "
                "`ea task show` names them",
            )
        return self._update(
            task.id,
            status=DONE,
            result_gist=gist,
            result_refs=refs,
            block_reason=None,
            quiet=quiet,
        )

    def block(self, task: Task, reason: str, on: Task | None = None) -> Task:
        """Stop the task with a reason, or make it wait for `on` and start when it closes."""
        self._require_live(task)
        reason = reason.strip()
        if not reason:
            raise refuse(
                422, "block needs a reason: `ea task block <task> --reason <why>`"
            )
        if on is None:
            return self._update(task.id, status=BLOCKED, block_reason=reason)
        if on.status in CLOSED:
            raise refuse(
                422,
                f"{on.name} is already {on.status}: "
                "block without --on, or create the task it should wait for",
            )
        self.add_blocker(task.id, on.id)
        waiting = self._update(task.id, status=OPEN, block_reason=reason)
        self.signals.task("task.blocked", waiting)
        return waiting

    def assign(self, task: Task, assignee: str, due: datetime | None) -> Task:
        """Hand the task to another assignee; it is open again, so it may start."""
        self._require_live(task)
        if task.status == RUNNING:
            raise refuse(
                403,
                f"{task.name} is running: wait for its session, "
                "or `ea task cancel` and create it again",
            )
        if not assignee.strip():
            raise refuse(
                422, "assign needs an assignee: `ea task assign <task> <agent>`"
            )
        if assignee == PRINCIPAL and due is None and task.due is None:
            raise refuse(
                422,
                "a task for the principal needs a due date: "
                "`ea task assign <task> principal --due <time>`",
            )
        values: dict[str, Any] = {
            "assignee": assignee,
            "status": OPEN,
            "block_reason": None,
        }
        if due is not None:
            values["due"] = due.isoformat()
        moved = self._update(task.id, **values)
        self.signals.task("task.assigned", moved)
        return moved

    def edit(self, task: Task, *, name: str, brief: str, due: datetime) -> Task:
        """Rename a live task, rewrite its brief and move its due date."""
        self._require_live(task)
        name = name.strip()
        if not name:
            raise refuse(422, "a task needs a name")
        return self._update(task.id, name=name, brief=brief, due=due.isoformat())

    def cancel(self, task: Task) -> Task:
        """Close the task without a result."""
        self._require_live(task)
        return self._update(task.id, status=CANCELLED)

    def _update(self, task_id: str, **values: Any) -> Task:  # noqa: ANN401 -- column values
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(tasks_table)
                .where(tasks_table.c.id == task_id)
                .values(updated_at=self._now(), **values)
            )
        task = self.require(task_id)
        if self._on_change is not None:
            self._on_change(task)
        if task.status == DONE and values.get("status") == DONE:
            self.signals.task("task.done", task)
        elif task.status == BLOCKED and values.get("status") == BLOCKED:
            self.signals.task("task.blocked", task)
        return task

    def fail(self, task_id: str, reason: str) -> Task:
        """Stop a task whose run went wrong, unless it has already closed."""
        task = self.require(task_id)
        if task.status in CLOSED:
            return task
        return self._update(task_id, status=BLOCKED, block_reason=reason)

    # --- runs -----------------------------------------------------------------

    def begin_run(self, task: Task, trigger: str) -> Run | None:
        """Claim an open task for a new run, or None if it was not open or has a run.

        One statement claims the task, so two callers can never both start it.
        """
        now = self._now()
        live_run = (
            sa.select(sa.literal(1))
            .where(runs_table.c.task_id == task.id, runs_table.c.ended_at.is_(None))
            .exists()
        )
        run_id = uuid.uuid4().hex
        with self._engine.begin() as conn:
            claimed = conn.execute(
                sa.update(tasks_table)
                .where(
                    tasks_table.c.id == task.id,
                    tasks_table.c.status == OPEN,
                    sa.not_(live_run),
                )
                .values(status=RUNNING, updated_at=now)
            )
            if claimed.rowcount != 1:
                return None
            conn.execute(
                sa.insert(runs_table).values(
                    id=run_id,
                    task_id=task.id,
                    agent=task.assignee,
                    kind="worker",
                    trigger=trigger,
                    started_at=now,
                    turns=0,
                    input_tokens=0,
                    output_tokens=0,
                    outcome="running",
                )
            )
        return self.require_run(run_id)

    def record_reminder(self, task: Task, agent: str) -> Run:
        """Record a reminder's fire as a finished run of kind `reminder`: no model ran."""
        now = self._now()
        run_id = uuid.uuid4().hex
        with self._engine.begin() as conn:
            conn.execute(
                sa.insert(runs_table).values(
                    id=run_id,
                    task_id=task.id,
                    agent=agent,
                    kind="reminder",
                    trigger="routine",
                    started_at=now,
                    ended_at=now,
                    turns=0,
                    input_tokens=0,
                    output_tokens=0,
                    outcome="ok",
                )
            )
        return self.require_run(run_id)

    def get_run(self, run_id: str) -> Run | None:
        """Return the run, or None."""
        with self._engine.connect() as conn:
            row = conn.execute(
                sa.select(runs_table).where(runs_table.c.id == run_id)
            ).first()
        return Run(**row._mapping) if row else None

    def require_run(self, run_id: str) -> Run:
        """Return the run, which must exist."""
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(run_id)
        return run

    def list_runs(self, task_id: str | None = None) -> list[Run]:
        """Return runs, oldest first, for one task or all."""
        stmt = sa.select(runs_table).order_by(runs_table.c.started_at, runs_table.c.id)
        if task_id is not None:
            stmt = stmt.where(runs_table.c.task_id == task_id)
        with self._engine.connect() as conn:
            return [Run(**r._mapping) for r in conn.execute(stmt)]

    def routine_runs(self, routine_id: str) -> list[Run]:
        """Return a routine's runs, oldest first: of the tasks it made, and its scripts."""
        stmt = (
            sa.select(runs_table)
            .outerjoin(tasks_table, tasks_table.c.id == runs_table.c.task_id)
            .where(
                sa.or_(
                    tasks_table.c.routine_id == routine_id,
                    runs_table.c.routine_id == routine_id,
                )
            )
            .order_by(runs_table.c.started_at, runs_table.c.id)
        )
        with self._engine.connect() as conn:
            return [Run(**r._mapping) for r in conn.execute(stmt)]

    def set_delivery(
        self, run_id: str, delivery: str, error: str | None = None
    ) -> None:
        """Record how a routine's run reached its output, apart from how the run ended."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(runs_table)
                .where(runs_table.c.id == run_id)
                .values(delivery=delivery, delivery_error=error)
            )

    def end_run(self, run_id: str, end: RunEnd) -> bool:
        """Record how a run ended; False if it had already ended."""
        with self._engine.begin() as conn:
            result = conn.execute(
                sa.update(runs_table)
                .where(runs_table.c.id == run_id, runs_table.c.ended_at.is_(None))
                .values(
                    ended_at=self._now(),
                    outcome=end.outcome,
                    turns=end.turns,
                    input_tokens=end.input_tokens,
                    output_tokens=end.output_tokens,
                    cost_usd=end.cost_usd,
                    error_gist=end.error_gist,
                    session_id=end.session_id,
                    transcript=end.transcript,
                    model=end.model,
                )
            )
        return result.rowcount == 1

    def record_command_run(
        self,
        agent: str,
        started_at: datetime,
        outcome: str,
        error_gist: str | None,
        routine_id: str | None = None,
    ) -> Run:
        """Record a finished command run: a script with no model, so no task or tokens."""
        run_id = uuid.uuid4().hex
        with self._engine.begin() as conn:
            conn.execute(
                sa.insert(runs_table).values(
                    id=run_id,
                    task_id=None,
                    agent=agent,
                    kind="command",
                    routine_id=routine_id,
                    trigger="routine",
                    started_at=started_at.isoformat(),
                    ended_at=self._now(),
                    turns=0,
                    input_tokens=0,
                    output_tokens=0,
                    outcome=outcome,
                    error_gist=error_gist,
                )
            )
        return self.require_run(run_id)

    def stale_runs(self) -> list[Run]:
        """Return runs still unfinished past their task's redelivery timeout."""
        now = self._store.now()
        stale = []
        for run in self.list_runs():
            if run.ended_at is not None or run.task_id is None:
                continue
            task = self.require(run.task_id)
            waited = (now - datetime.fromisoformat(run.started_at)).total_seconds()
            if waited > redelivery_timeout(effective_max_seconds(task)):
                stale.append(run)
        return stale

    def reopen_after_lost_run(self, task_id: str) -> None:
        """Make a task whose run was lost open again, so it is sent once more."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(tasks_table)
                .where(tasks_table.c.id == task_id, tasks_table.c.status == RUNNING)
                .values(status=OPEN, updated_at=self._now())
            )

    # --- notices --------------------------------------------------------------

    def add_notice(  # noqa: PLR0913 -- a notice is these fields
        self,
        agent: str,
        gist: str,
        *,
        urgent: bool,
        thread_id: str | None = None,
        task_id: str | None = None,
        run_id: str | None = None,
    ) -> Notice:
        """Record a notice for `agent`, to reach it at its next turn."""
        notice_id = uuid.uuid4().hex
        with self._engine.begin() as conn:
            conn.execute(
                sa.insert(notices_table).values(
                    id=notice_id,
                    agent=agent,
                    thread_id=thread_id,
                    task_id=task_id,
                    run_id=run_id,
                    gist=gist,
                    urgent=urgent,
                    created_at=self._now(),
                )
            )
        return self._notice(notice_id)

    def _notice(self, notice_id: str) -> Notice:
        with self._engine.connect() as conn:
            row = conn.execute(
                sa.select(notices_table).where(notices_table.c.id == notice_id)
            ).one()
        return Notice(**row._mapping)

    def list_notices(self, agent: str | None = None) -> list[Notice]:
        """Return notices, oldest first, for one agent or all."""
        stmt = sa.select(notices_table).order_by(
            notices_table.c.created_at, notices_table.c.id
        )
        if agent is not None:
            stmt = stmt.where(notices_table.c.agent == agent)
        with self._engine.connect() as conn:
            return [Notice(**r._mapping) for r in conn.execute(stmt)]

    def take_notices(self, thread_id: str) -> list[Notice]:
        """Return the thread's undelivered notices, marking each delivered.

        A notice is taken by one caller only, so it reaches a turn once.
        """
        stmt = (
            sa.select(notices_table)
            .where(
                notices_table.c.thread_id == thread_id,
                notices_table.c.delivered_at.is_(None),
            )
            .order_by(notices_table.c.created_at, notices_table.c.id)
        )
        taken = []
        with self._engine.begin() as conn:
            for row in conn.execute(stmt).all():
                claimed = conn.execute(
                    sa.update(notices_table)
                    .where(
                        notices_table.c.id == row.id,
                        notices_table.c.delivered_at.is_(None),
                    )
                    .values(delivered_at=self._now())
                )
                if claimed.rowcount == 1:
                    taken.append(
                        Notice(**{**row._mapping, "delivered_at": self._now()})
                    )
        return taken

    def home_notices(self) -> list[Notice]:
        """Return the unseen notices tied to no thread: for Home, never injected."""
        stmt = (
            sa.select(notices_table)
            .where(
                notices_table.c.thread_id.is_(None),
                notices_table.c.delivered_at.is_(None),
            )
            .order_by(notices_table.c.created_at, notices_table.c.id)
        )
        with self._engine.connect() as conn:
            return [Notice(**r._mapping) for r in conn.execute(stmt)]

    def mark_seen(self, notice_id: str) -> None:
        """Mark a notice seen, so Home stops showing it; refuse if there is none."""
        with self._engine.begin() as conn:
            found = conn.execute(
                sa.update(notices_table)
                .where(notices_table.c.id == notice_id)
                .values(
                    delivered_at=sa.func.coalesce(
                        notices_table.c.delivered_at, self._now()
                    )
                )
            )
        if found.rowcount == 0:
            raise refuse(404, f"no notice {notice_id}")

    def raise_routine_card(  # noqa: PLR0913 -- a card is these fields
        self,
        agent: str,
        routine_id: str,
        gist: str,
        count: int,
        *,
        run_id: str | None = None,
        kind: str = "failure",
    ) -> Notice:
        """Show a routine's failure on Home: one card per routine, updated in place.

        `kind` names what failed ("failure" of runs, "check" of its check), so each
        has its own card. An unseen card of the routine and kind takes the new gist and count and is raised to
        the top again; with none (never made, or Jeff dismissed it) a new one is made.
        """
        return self._raise_card(
            agent, notices_table.c.routine_id, routine_id, gist, count, run_id, kind
        )

    def raise_keyed_card(
        self, agent: str, card_key: str, gist: str, *, kind: str
    ) -> Notice:
        """Show a card on Home about something that is not a routine, found by `card_key`.

        Like a routine's card: one per key and kind, an unseen one is updated in place,
        and one the principal dismissed stays dismissed until this makes a new one.
        """
        return self._raise_card(
            agent, notices_table.c.card_key, card_key, gist, 1, None, kind
        )

    def _raise_card(  # noqa: PLR0913, PLR0917 -- a card is these fields
        self,
        agent: str,
        column: sa.Column[str],
        key: str,
        gist: str,
        count: int,
        run_id: str | None,
        kind: str,
    ) -> Notice:
        now = self._now()
        with self._engine.begin() as conn:
            open_card = conn.execute(
                sa.select(notices_table.c.id)
                .where(
                    column == key,
                    notices_table.c.kind == kind,
                    notices_table.c.thread_id.is_(None),
                    notices_table.c.delivered_at.is_(None),
                )
                .order_by(notices_table.c.created_at.desc())
            ).scalar()
            if open_card is not None:
                conn.execute(
                    sa.update(notices_table)
                    .where(notices_table.c.id == open_card)
                    .values(gist=gist, count=count, run_id=run_id, created_at=now)
                )
                return self._notice_in(conn, open_card)
            card_id = uuid.uuid4().hex
            conn.execute(
                sa.insert(notices_table).values(
                    id=card_id,
                    agent=agent,
                    run_id=run_id,
                    gist=gist,
                    urgent=False,
                    created_at=now,
                    count=count,
                    kind=kind,
                    **{column.name: key},
                )
            )
            return self._notice_in(conn, card_id)

    @staticmethod
    def _notice_in(conn: sa.Connection, notice_id: str) -> Notice:
        row = conn.execute(
            sa.select(notices_table).where(notices_table.c.id == notice_id)
        ).one()
        return Notice(**row._mapping)

    def dismiss_routine_cards(self, routine_id: str) -> None:
        """Mark a routine's failure cards seen: what they said no longer holds."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(notices_table)
                .where(
                    notices_table.c.routine_id == routine_id,
                    notices_table.c.delivered_at.is_(None),
                )
                .values(delivered_at=self._now())
            )

    def dismiss_keyed_cards(self, card_key: str) -> None:
        """Mark the cards of `card_key` seen: what they said no longer holds."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(notices_table)
                .where(
                    notices_table.c.card_key == card_key,
                    notices_table.c.delivered_at.is_(None),
                )
                .values(delivered_at=self._now())
            )

    def is_urgent(self, task: Task) -> bool:
        """Whether a failure of this task cannot wait: it is due within a day."""
        if task.due is None:
            return False
        left = datetime.fromisoformat(task.due) - self._store.now()
        return left.total_seconds() <= URGENT_WITHIN_SECONDS
