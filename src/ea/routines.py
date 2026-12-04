"""Routines: saved instructions for one agent, fired by the daemon's own loop.

A routine is a row in the daemon store. Its **trigger** says when it fires, its **job**
says what it does, its **output** says where results go. Each of the three is a small
pydantic model tagged by `type`, stored as JSON and looked up in a registry
(`TRIGGERS`, `JOBS`, `OUTPUTS`), so a new type is one class and one registry entry; the
table and the loop do not change.

`next_fire_at` is kept in the row, so the loop only asks "which is earliest" and a
restart loses nothing. Firing is claimed with one compare-and-set on `next_fire_at`
(`claim_fire`), so a fire is never taken twice.

States: `active` (will fire at `next_fire_at`), `paused` (held, with a reason), `spent`
(a one-shot that has fired).

Every refusal is raised through `refuse`, one line naming the next command.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, Literal

import sqlalchemy as sa
from pydantic import BaseModel
from sqlalchemy.engine import Row

from ea.api_common import refuse
from ea.ledger import PRINCIPAL, Ledger, NewTask
from ea.push import PushService
from ea.scripts import DEFAULT_TIMEOUT_SECONDS, OK, run_script, script_in_home
from ea.store import Store, make_gist, routines_table

ACTIVE = "active"
PAUSED = "paused"
SPENT = "spent"

SKIPS_KEPT = 20
PROMPT_MAX = 500
NAME_MAX = 60


def _iso(when: datetime) -> str:
    """A time as the store keeps it: UTC, so the strings sort as times do."""
    return when.astimezone(UTC).isoformat()


# --- triggers ------------------------------------------------------------------


class AtTrigger(BaseModel):
    """Fires once, at a time."""

    type: Literal["at"] = "at"
    at: datetime

    def first_fire(self, now: datetime) -> datetime | None:  # noqa: ARG002 - the shared shape
        """When it fires first."""
        return self.at

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:  # noqa: ARG002 - the shared shape
        """When it fires after the fire for `fired`: never, it is a one-shot."""
        return None


Trigger = AtTrigger  # grows into a union as trigger types arrive
TRIGGERS: dict[str, type[AtTrigger]] = {"at": AtTrigger}


# --- jobs ----------------------------------------------------------------------


def _inline(work: Callable[[], None]) -> None:
    work()


@dataclass(frozen=True)
class FireContext:
    """What a job may touch when it fires: the ledger, the clock, a nudge to workers."""

    ledger: Ledger
    now: datetime
    kick: Callable[[], None]
    push: PushService | None = None
    agents_root: Path | None = None
    background: Callable[[Callable[[], None]], None] = _inline
    thread_exists: Callable[[str], bool] = lambda _thread_id: True
    note: str = ""  # what the routine's Check found, for a worker's prompt


class RunJob(BaseModel):
    """Puts a task for the routine's owner on the ledger, so a worker session does it."""

    type: Literal["run"] = "run"
    prompt: str
    max_turns: int | None = None
    max_seconds: float | None = None

    def fire(self, routine: "Routine", ctx: FireContext) -> None:
        """Put the task on the ledger, linked to the routine, in the routine's thread."""
        ctx.ledger.create(
            NewTask(
                name=routine.name,
                assignee=routine.owner,
                requester=routine.owner,
                brief=f"{self.prompt}\n\nWhat the check found: {ctx.note}"
                if ctx.note
                else self.prompt,
                thread_id=routine.output.task_thread(ctx),
                routine_id=routine.id,
                max_turns=self.max_turns,
                max_seconds=self.max_seconds,
            )
        )
        ctx.kick()


class RemindJob(BaseModel):
    """Puts a task for the principal on the ledger, due at the fire, and pushes. No model.

    A lost reminder is worse than a doubled one, so the loop fires this job before
    claiming the fire (`claim_after_fire`), and `fire` does nothing for a fire it has
    already made: a crash in between reminds once, not never and not twice.
    """

    type: Literal["remind"] = "remind"
    title: str
    claim_after_fire: ClassVar[bool] = True

    def fire(self, routine: "Routine", ctx: FireContext) -> None:
        """Make the task, record the run, push; skip all three if this fire was made."""
        slot = datetime.fromisoformat(routine.next_fire_at or _iso(ctx.now))
        if any(
            t.routine_id == routine.id and t.due == slot.isoformat()
            for t in ctx.ledger.tasks(assignee=PRINCIPAL)
        ):
            return
        task = ctx.ledger.create(
            NewTask(
                name=self.title,
                assignee=PRINCIPAL,
                requester=routine.owner,
                due=slot,
                thread_id=routine.thread_id,
                routine_id=routine.id,
            )
        )
        ctx.ledger.record_reminder(task, routine.owner)
        if ctx.push is not None:
            ctx.push.heads_up("Reminder", self.title, urgent=True, url="#/home")


class CommandJob(BaseModel):
    """Runs a script from the owner's home with no model; a failure reaches the principal."""

    type: Literal["command"] = "command"
    script: str
    timeout: float = DEFAULT_TIMEOUT_SECONDS

    def fire(self, routine: "Routine", ctx: FireContext) -> None:
        """Run the script off the loop, then record the run and card a failure."""
        ctx.background(lambda: self._run(routine, ctx))

    def _run(self, routine: "Routine", ctx: FireContext) -> None:
        assert ctx.agents_root is not None  # the loop wires it from `Routines`
        started = ctx.now
        result = run_script(
            ctx.agents_root / routine.owner, routine.owner, self.script, self.timeout
        )
        run = ctx.ledger.record_command_run(
            routine.owner, started, result.outcome, result.gist
        )
        if result.outcome != OK:
            ctx.ledger.add_notice(
                routine.owner,
                make_gist(f"Routine {routine.name} failed: {result.gist}"),
                urgent=False,
                run_id=run.id,
            )


Job = RunJob | RemindJob | CommandJob
JOBS: dict[str, type[RunJob] | type[RemindJob] | type[CommandJob]] = {
    "run": RunJob,
    "remind": RemindJob,
    "command": CommandJob,
}


# --- outputs -------------------------------------------------------------------


class NoOutput(BaseModel):
    """Shows nothing."""

    type: Literal["none"] = "none"

    def task_thread(self, ctx: FireContext) -> str | None:  # noqa: ARG002 - the shared shape
        """The thread the run's task works in: none."""
        return None


class ThreadOutput(BaseModel):
    """Results go to one standing thread, kept by id and by the title it had."""

    type: Literal["thread"] = "thread"
    thread_id: str
    title: str = ""

    def task_thread(self, ctx: FireContext) -> str | None:
        """The standing thread if it exists; a missing one is re-created on delivery."""
        return self.thread_id if ctx.thread_exists(self.thread_id) else None


class NewThreadOutput(BaseModel):
    """Each run with something to say opens a thread titled for the routine."""

    type: Literal["new"] = "new"

    def task_thread(self, ctx: FireContext) -> str | None:  # noqa: ARG002 - the shared shape
        """The thread the run's task works in: none, the thread comes with the result."""
        return None


Output = NoOutput | ThreadOutput | NewThreadOutput
OUTPUTS: dict[str, type[Output]] = {
    "none": NoOutput,
    "thread": ThreadOutput,
    "new": NewThreadOutput,
}


def parse_output(text: str) -> Output:
    """Read `--output`: `none`, `new`, or `thread <id>` (also `thread:<id>`); or refuse."""
    kind, _, rest = text.strip().replace(":", " ", 1).partition(" ")
    rest = rest.strip()
    if kind == "none" and not rest:
        return NoOutput()
    if kind == "new" and not rest:
        return NewThreadOutput()
    if kind == "thread" and rest:
        return ThreadOutput(thread_id=rest)
    raise refuse(
        422, "--output is `thread <id>`, `new` or `none`: pass one of the three"
    )


# --- the routine ---------------------------------------------------------------


@dataclass(frozen=True)
class Routine:
    """One routine: what fires it, what it does, and where it stands."""

    id: str
    name: str
    owner: str
    thread_id: str | None
    trigger: Trigger
    job: Job
    output: Output
    state: str
    pause_reason: str | None
    consecutive_failures: int
    next_fire_at: str | None
    last_fired_at: str | None
    created_at: str
    updated_at: str
    skips: list[dict[str, str]] = field(default_factory=list)
    check_script: str | None = None
    check_state: Any = None  # what the check saved: its own JSON
    last_check: dict[str, Any] | None = None  # {at, outcome, error, errors}


def _parse(registry: dict[str, Any], data: dict[str, Any]) -> Any:  # noqa: ANN401 -- one of the registry's models
    return registry[data["type"]].model_validate(data)


def _routine(row: Row[Any]) -> Routine:
    m = row._mapping
    return Routine(
        id=m["id"],
        name=m["name"],
        owner=m["owner"],
        thread_id=m["thread_id"],
        trigger=_parse(TRIGGERS, m["trigger"]),
        job=_parse(JOBS, m["job"]),
        output=_parse(OUTPUTS, m["output"]),
        state=m["state"],
        pause_reason=m["pause_reason"],
        consecutive_failures=m["consecutive_failures"],
        next_fire_at=m["next_fire_at"],
        last_fired_at=m["last_fired_at"],
        created_at=m["created_at"],
        updated_at=m["updated_at"],
        skips=m["skips"] or [],
        check_script=m["check_script"],
        check_state=(m["check_state"] or {}).get("state"),
        last_check=(m["check_state"] or {}).get("last"),
    )


@dataclass(frozen=True)
class NewRoutine:
    """What `create` needs to make a routine."""

    owner: str
    trigger: Trigger
    job: Job
    thread_id: str | None = None
    name: str | None = None
    output: Output = field(default_factory=NoOutput)
    check_script: str | None = None


class Routines:
    """Routines over the daemon's store; time comes from the store's clock."""

    def __init__(self, store: Store, agents_root: Path) -> None:
        """Keep routines in `store`; `agents_root` holds the agents' homes."""
        self._store = store
        self.agents_root = agents_root
        self._engine = store.engine

    def now(self) -> datetime:
        """The current time, from the injected clock."""
        return self._store.now()

    def create(self, new: NewRoutine) -> Routine:
        """Add a routine, or refuse one that breaks the rules."""
        if isinstance(new.job, RunJob):
            self._check_prompt(new.job.prompt)
        elif isinstance(new.job, RemindJob) and not new.job.title.strip():
            raise refuse(422, "a reminder needs a title: pass `--remind <what>`")
        elif isinstance(new.job, CommandJob):
            script_in_home(self.agents_root / new.owner, new.job.script)
        if new.check_script is not None:
            script_in_home(self.agents_root / new.owner, new.check_script)
        output = self._checked_output(new.output)
        now = self._store.now()
        first = new.trigger.first_fire(now)
        routine_id = uuid.uuid4().hex
        name = (new.name or "").strip() or make_gist(
            new.job.prompt
            if isinstance(new.job, RunJob)
            else new.job.script
            if isinstance(new.job, CommandJob)
            else new.job.title
        )[:NAME_MAX]
        stamp = _iso(now)
        with self._engine.begin() as conn:
            conn.execute(
                sa.insert(routines_table).values(
                    id=routine_id,
                    name=name,
                    owner=new.owner,
                    thread_id=new.thread_id,
                    trigger=new.trigger.model_dump(mode="json"),
                    job=new.job.model_dump(mode="json"),
                    output=output.model_dump(mode="json"),
                    check_script=new.check_script,
                    state=ACTIVE,
                    consecutive_failures=0,
                    next_fire_at=_iso(first) if first else None,
                    created_at=stamp,
                    updated_at=stamp,
                )
            )
        return self.require(routine_id)

    def _checked_output(self, output: Output) -> Output:
        """The output with a standing thread's title filled in; refuse one not there."""
        if not isinstance(output, ThreadOutput):
            return output
        thread = self._store.get_thread(output.thread_id)
        if thread is None:
            raise refuse(
                422, f"no thread {output.thread_id}: name a thread that exists"
            )
        return ThreadOutput(thread_id=thread.id, title=output.title or thread.title)

    def thread_exists(self, thread_id: str) -> bool:
        """Whether a thread with this id exists."""
        return self._store.get_thread(thread_id) is not None

    def set_output(self, routine: Routine, output: Output) -> None:
        """Change where the routine's results go."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(routines_table)
                .where(routines_table.c.id == routine.id)
                .values(output=output.model_dump(mode="json"))
            )

    @staticmethod
    def _check_prompt(prompt: str) -> None:
        if not prompt.strip():
            raise refuse(422, "a routine needs a prompt: pass `--prompt <what to do>`")
        if len(prompt) > PROMPT_MAX:
            raise refuse(
                422,
                f"a prompt is at most {PROMPT_MAX} characters: shorten `--prompt`",
            )

    def get(self, routine_id: str) -> Routine | None:
        """The routine with this id, or None."""
        with self._engine.connect() as conn:
            row = conn.execute(
                sa.select(routines_table).where(routines_table.c.id == routine_id)
            ).first()
        return _routine(row) if row else None

    def require(self, routine_id: str) -> Routine:
        """The routine with this id, or refuse."""
        routine = self.get(routine_id)
        if routine is None:
            raise refuse(
                404, f"no routine {routine_id}: `ea routine list` shows the routines"
            )
        return routine

    def resolve(self, ref: str) -> Routine:
        """Find a routine by id, or by name; refuse if the name fits none or several."""
        found = self.get(ref)
        if found is not None:
            return found
        named = [r for r in self.list_all() if r.name == ref]
        if not named:
            raise refuse(
                404, f"no routine called {ref}: `ea routine list` shows the routines"
            )
        if len(named) > 1:
            raise refuse(
                422,
                f"{len(named)} routines are called {ref}: "
                "name one by id, from `ea routine list --json`",
            )
        return named[0]

    def list_all(self, owner: str | None = None) -> list[Routine]:
        """Every routine, oldest first; only `owner`'s when given."""
        stmt = sa.select(routines_table).order_by(
            routines_table.c.created_at, routines_table.c.id
        )
        if owner is not None:
            stmt = stmt.where(routines_table.c.owner == owner)
        with self._engine.connect() as conn:
            return [_routine(r) for r in conn.execute(stmt)]

    def remove(self, routine: Routine) -> None:
        """Delete a routine; the tasks it made stay, no longer linked to it."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.delete(routines_table).where(routines_table.c.id == routine.id)
            )

    def due(self) -> list[Routine]:
        """The active routines whose next fire time has come, earliest first."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                sa.select(routines_table)
                .where(
                    routines_table.c.state == ACTIVE,
                    routines_table.c.next_fire_at <= _iso(self._store.now()),
                )
                .order_by(routines_table.c.next_fire_at, routines_table.c.id)
            )
            return [_routine(r) for r in rows]

    def next_fire(self) -> datetime | None:
        """The earliest next fire time of any active routine, or None."""
        with self._engine.connect() as conn:
            value = conn.execute(
                sa.select(sa.func.min(routines_table.c.next_fire_at)).where(
                    routines_table.c.state == ACTIVE,
                    routines_table.c.next_fire_at.is_not(None),
                )
            ).scalar()
        return datetime.fromisoformat(value) if value else None

    def claim_fire(self, routine: Routine) -> bool:
        """Take this fire of the routine: move it to its next time, or spend it.

        One statement, guarded by the `next_fire_at` the caller saw, so two callers
        can never both take the same fire. False if someone else did, or the routine
        was removed, paused or moved meanwhile.
        """
        if routine.next_fire_at is None:
            return False
        now = self._store.now()
        fired = datetime.fromisoformat(routine.next_fire_at)
        following = routine.trigger.next_fire(fired, now)
        with self._engine.begin() as conn:
            taken = conn.execute(
                sa.update(routines_table)
                .where(
                    routines_table.c.id == routine.id,
                    routines_table.c.state == ACTIVE,
                    routines_table.c.next_fire_at == routine.next_fire_at,
                )
                .values(
                    next_fire_at=_iso(following) if following else None,
                    state=ACTIVE if following else SPENT,
                    last_fired_at=_iso(now),
                    updated_at=_iso(now),
                )
            )
        return taken.rowcount == 1

    def pause(self, routine: Routine, by: str) -> Routine:
        """Hold an active routine so it never fires, saying who paused it."""
        self._set_state(
            routine,
            frm=ACTIVE,
            values={"state": PAUSED, "pause_reason": f"paused by {by}"},
            refusal=f"{routine.name} is {routine.state}: only an active routine pauses",
        )
        return self.require(routine.id)

    def resume(self, routine: Routine) -> Routine:
        """Let a paused routine fire again.

        A fire time that passed while it was paused is not replayed for a repeating
        routine (it moves on to its next slot); a one-shot still fires, once, at once.
        """
        now = self._store.now()
        next_fire = routine.next_fire_at
        if next_fire is not None:
            slot = datetime.fromisoformat(next_fire)
            if slot <= now:
                following = routine.trigger.next_fire(slot, now)
                next_fire = _iso(following) if following else next_fire
        self._set_state(
            routine,
            frm=PAUSED,
            values={"state": ACTIVE, "pause_reason": None, "next_fire_at": next_fire},
            refusal=f"{routine.name} is {routine.state}: only a paused routine resumes",
        )
        return self.require(routine.id)

    def _set_state(
        self,
        routine: Routine,
        frm: str,
        values: dict[str, Any],
        refusal: str,
    ) -> None:
        with self._engine.begin() as conn:
            changed = conn.execute(
                sa.update(routines_table)
                .where(routines_table.c.id == routine.id, routines_table.c.state == frm)
                .values(updated_at=_iso(self._store.now()), **values)
            )
        if changed.rowcount != 1:
            raise refuse(409, refusal)

    def record_check(
        self,
        routine: Routine,
        outcome: str,
        *,
        error: str | None = None,
        state: Any = None,  # noqa: ANN401 -- the check's own JSON
        has_state: bool = False,
    ) -> int:
        """Record a check's result; return how many checks in a row ended in error.

        The saved state changes only when the check sent one and did not fail.
        """
        with self._engine.begin() as conn:
            current = (
                conn.execute(
                    sa.select(routines_table.c.check_state).where(
                        routines_table.c.id == routine.id
                    )
                ).scalar()
                or {}
            )
            errors = (current.get("last") or {}).get("errors", 0) + 1 if error else 0
            kept = state if has_state and not error else current.get("state")
            envelope = {
                "state": kept,
                "last": {
                    "at": _iso(self._store.now()),
                    "outcome": outcome,
                    "error": error,
                    "errors": errors,
                },
            }
            conn.execute(
                sa.update(routines_table)
                .where(routines_table.c.id == routine.id)
                .values(check_state=envelope)
            )
        return errors

    def log_skip(self, routine: Routine, reason: str) -> None:
        """Record that a fire was skipped, on the routine, newest last."""
        now = _iso(self._store.now())
        with self._engine.begin() as conn:
            current = conn.execute(
                sa.select(routines_table.c.skips).where(
                    routines_table.c.id == routine.id
                )
            ).scalar()
            skips = [*(current or []), {"at": now, "reason": reason}][-SKIPS_KEPT:]
            conn.execute(
                sa.update(routines_table)
                .where(routines_table.c.id == routine.id)
                .values(skips=skips)
            )
