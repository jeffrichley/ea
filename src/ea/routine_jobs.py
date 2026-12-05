"""Routine jobs and outputs: what a routine does when it fires, and where results go.

Each is a small pydantic model tagged by `type`, stored as JSON and looked up in a
registry (`JOBS`, `OUTPUTS`). A job's `fire` gets a `FireContext`: the ledger, the
clock and the hooks it reports through.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Literal

from pydantic import BaseModel

from ea.api_common import refuse
from ea.ledger import PRINCIPAL, Ledger, NewTask
from ea.outcomes import OK
from ea.push import PushService
from ea.scripts import DEFAULT_TIMEOUT_SECONDS, run_script
from ea.signals import Signal

if TYPE_CHECKING:
    from ea.routines import Routine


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
    # A job that ends in this fire says how: `succeeded(routine_id)`, or
    # `failed(routine_id, why, run_id)`. Wired to `RoutineFailures` by the loop.
    succeeded: Callable[[str], None] = lambda _routine_id: None
    failed: Callable[[str, str, str | None], None] = lambda _id, _why, _run: None
    note: str = ""  # what the routine's Check found, for a worker's prompt
    signals: tuple[Signal, ...] = ()  # what an `on` routine was woken by, oldest first
    depth: int = 0  # how deep the signal chain is that woke it
    by_hand: bool = False  # `ea routine run`: not the scheduled fire
    # `deliver(routine, text, run_id)`: a result reaching the routine's output.
    deliver: Callable[["Routine", str, str], None] = lambda _routine, _text, _run: None


def _with_signals(prompt: str, signals: tuple[Signal, ...]) -> str:
    """The prompt, then the signals that woke the routine, when any did."""
    if not signals:
        return prompt
    lines = "\n".join(f"- {s.line()}" for s in signals)
    return f"{prompt}\n\nSignals that woke this routine:\n{lines}"


class RunJob(BaseModel):
    """Puts a task for the routine's owner on the ledger, so a worker session does it.

    The instructions are an inline `prompt` (a one-shot's short follow-up) or a
    `playbook`, a path inside the owner's home, so a repeating routine's instructions
    are versioned in git with the rest of the home.
    """

    type: Literal["run"] = "run"
    uses_model: ClassVar[bool] = True
    claim_after_fire: ClassVar[bool] = False
    prompt: str | None = None
    playbook: str | None = None
    max_turns: int | None = None
    max_seconds: float | None = None

    def brief(self) -> str:
        """What the task tells the worker to do."""
        if self.playbook:
            return f"Follow your playbook: read `{self.playbook}` in your home first."
        return self.prompt or ""

    def fire(self, routine: "Routine", ctx: FireContext) -> None:
        """Put the task on the ledger, linked to the routine, in the routine's thread."""
        brief = self.brief()
        if ctx.note:
            brief = f"{brief}\n\nWhat the check found: {ctx.note}"
        ctx.ledger.create(
            NewTask(
                name=routine.name,
                assignee=routine.owner,
                requester=routine.owner,
                brief=_with_signals(brief, ctx.signals),
                signal_depth=ctx.depth,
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
    uses_model: ClassVar[bool] = False
    title: str
    claim_after_fire: ClassVar[bool] = True

    def fire(self, routine: "Routine", ctx: FireContext) -> None:
        """Make the task, record the run, push; skip all three if this fire was made."""
        slot = ctx.now if ctx.by_hand else routine.fire_time() or ctx.now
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
    uses_model: ClassVar[bool] = False
    claim_after_fire: ClassVar[bool] = False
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
            routine.owner, started, result.outcome, result.gist, routine.id
        )
        if result.outcome == OK:
            ctx.succeeded(routine.id)
            ctx.deliver(routine, result.stdout, run.id)
        else:
            ctx.failed(routine.id, result.gist or result.outcome, run.id)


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
