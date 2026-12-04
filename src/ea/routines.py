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

import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any, ClassVar, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from cronsim import CronSim, CronSimError
from pydantic import BaseModel, Field
from sqlalchemy.engine import Row

from ea.api_common import refuse
from ea.ledger import PRINCIPAL, Ledger, NewTask
from ea.push import PushService
from ea.scripts import DEFAULT_TIMEOUT_SECONDS, OK, run_script, script_in_home
from ea.signals import Signal, require_filter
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


MIN_INTERVAL = timedelta(minutes=15)
DEFAULT_CHECK_AT = "09:00"
SLOT_SCAN_LIMIT = 2000  # slots looked at for one inside the active hours
_INTERVAL = re.compile(r"(\d+)([smhd])")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def parse_interval(text: str, flag: str = "--every") -> timedelta:
    """An interval like `30m`, `2h` or `1d`; refuse anything else."""
    match = _INTERVAL.fullmatch(text.strip())
    if match is None:
        raise refuse(422, f"an interval looks like `30m`, `2h` or `1d`: fix `{flag}`")
    return timedelta(**{_UNITS[match.group(2)]: int(match.group(1))})


def system_timezone() -> ZoneInfo:
    """The machine's timezone: `TZ`, else `/etc/localtime`'s zone, else UTC."""
    name = os.environ.get("TZ", "").lstrip(":")
    if not name:
        link = Path("/etc/localtime")
        target = str(link.resolve()) if link.exists() else ""
        name = target.partition("zoneinfo/")[2]
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _zone(tz: str | None) -> ZoneInfo:
    if tz is None:
        return system_timezone()
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise refuse(
            422, f"no timezone {tz}: pass a name like `--tz Europe/London`"
        ) from None


class EveryTrigger(BaseModel):
    """Fires on a fixed interval, counted from the moment it was added."""

    type: Literal["every"] = "every"
    every: timedelta
    tz: str | None = None

    def zone(self) -> ZoneInfo:
        """The zone active hours are read in: the system's."""
        return _zone(self.tz)

    def first_fire(self, now: datetime) -> datetime | None:
        """One interval from now."""
        return now + self.every

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:
        """The first slot on the interval after both `fired` and `now`."""
        after = max(fired, now)
        elapsed = (after - fired) // self.every
        return fired + (elapsed + 1) * self.every


class CronTrigger(BaseModel):
    """Fires by a five-field cron expression, read on the wall clock of a timezone.

    The system timezone unless `tz` pins one. A slot the clocks skip (spring) fires
    once, at the shifted time; a slot they repeat (autumn) fires at its first pass.
    """

    type: Literal["cron"] = "cron"
    expr: str
    tz: str | None = None

    def zone(self) -> ZoneInfo:
        """The zone the expression is read in."""
        return _zone(self.tz)

    def check(self) -> None:
        """Refuse an expression that is not cron, or that fires too often."""
        try:
            CronSim(self.expr, datetime(2026, 1, 1))
        except CronSimError:
            raise refuse(
                422, f"`{self.expr}` is not a cron expression: fix `--cron`"
            ) from None
        self.zone()
        slots = []
        after = datetime(2026, 1, 1, tzinfo=UTC)
        for _ in range(10):
            slot = self.next_fire(after, after)
            assert slot is not None
            slots.append(slot)
            after = slot
        gaps = [b - a for a, b in pairwise(slots)]
        if min(gaps) < MIN_INTERVAL:
            raise refuse(
                422, "a routine fires at most every 15 minutes: widen `--cron`"
            )

    def first_fire(self, now: datetime) -> datetime | None:
        """The first slot after now."""
        return self.next_fire(now, now)

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:
        """The first slot after both `fired` and `now`."""
        after = max(fired, now)
        zone = self.zone()
        # Walk the wall clock, from before `after` so a slot in a skipped hour (which
        # fires later than its wall time) is still seen; keep the first one past it.
        wall = after.astimezone(zone).replace(tzinfo=None) - timedelta(hours=3)
        for wall_slot in CronSim(self.expr, wall):
            slot = wall_slot.replace(tzinfo=zone).astimezone(UTC)
            if slot > after:
                return slot
        return None  # unreachable: CronSim yields for good


class ActiveHours(BaseModel):
    """A daily window, `HH:MM` to `HH:MM`, that may wrap midnight; fires outside it move."""

    start: str
    end: str
    tz: str | None = None

    def _bounds(self) -> tuple[time, time]:
        try:
            return time.fromisoformat(self.start), time.fromisoformat(self.end)
        except ValueError:
            raise refuse(
                422, "active hours look like `09:00-17:00`: fix `--hours`"
            ) from None

    def check(self) -> None:
        """Refuse hours that cannot be read or are empty."""
        start, end = self._bounds()
        _zone(self.tz)
        if start == end:
            raise refuse(
                422, "active hours start and end at different times: fix `--hours`"
            )

    def contains(self, moment: datetime, fallback: ZoneInfo) -> bool:
        """Whether `moment` falls inside the window, read in `tz` (else `fallback`)."""
        start, end = self._bounds()
        wall = moment.astimezone(_zone(self.tz) if self.tz else fallback).time()
        if start < end:
            return start <= wall < end
        return wall >= start or wall < end


def parse_hours(text: str, tz: str | None = None) -> ActiveHours:
    """Active hours from `09:00-17:00`."""
    start, _, end = text.partition("-")
    hours = ActiveHours(start=start.strip(), end=end.strip(), tz=tz)
    hours.check()
    return hours


class OnSignal(BaseModel):
    """Fires when a signal arrives, once for all that arrive within a minute.

    It has no time of its own: `next_fire_at` is set when the first signal of a burst
    is gathered (see `ea.signals`), and the routine stays active between bursts.
    """

    type: Literal["on"] = "on"
    on: str
    filter: dict[str, str] = Field(default_factory=dict)

    def first_fire(self, now: datetime) -> datetime | None:  # noqa: ARG002 - the shared shape
        """When it fires first: when a signal arrives, so no time yet."""
        return None

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:  # noqa: ARG002 - the shared shape
        """When it fires after a fire: when the next signal arrives, so no time yet."""
        return None


class SilenceTrigger(BaseModel):
    """Fires at a check time when nothing matching has happened for the whole window.

    "Matching" is a signal type (`silence`) and a `filter` on its subject, as for
    `OnSignal`. The routine keeps when the silence began (`silent_since`, a column):
    when it was added, when a matching signal last arrived (`Signals.record` resets it),
    or when it last fired. Its times are the daily `check_at` wall-clock times in a
    timezone; at each, the loop fires it only if `window` has passed since the silence
    began (`Routines.silent`), so it fires once per window and a missed check follows the
    routine's catch-up policy like any schedule.
    """

    type: Literal["silence"] = "silence"
    silence: str
    filter: dict[str, str] = Field(default_factory=dict)
    window: timedelta
    check_at: list[str] = Field(default_factory=lambda: [DEFAULT_CHECK_AT])
    tz: str | None = None

    def zone(self) -> ZoneInfo:
        """The zone the check times are read in."""
        return _zone(self.tz)

    def times(self) -> list[time]:
        """The check times of the day, earliest first; refuse one that is not `HH:MM`."""
        try:
            parsed = {time.fromisoformat(t) for t in self.check_at}
        except ValueError:
            raise refuse(
                422, "check times look like `09:00,17:30`: fix `--check-at`"
            ) from None
        if not parsed or any(t.second or t.microsecond or t.tzinfo for t in parsed):
            raise refuse(422, "check times look like `09:00,17:30`: fix `--check-at`")
        return sorted(parsed)

    def check(self) -> None:
        """Refuse a silence that cannot be watched: bad window, signal, filter or times."""
        if self.window <= timedelta(0):
            raise refuse(422, "a silence lasts more than zero: lengthen `--for`")
        require_filter(self.silence, self.filter)
        self.times()
        self.zone()

    def first_fire(self, now: datetime) -> datetime | None:
        """The first check time after now."""
        return self.next_fire(now, now)

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:
        """The first check time after both `fired` and `now`."""
        after = max(fired, now)
        zone = self.zone()
        day = after.astimezone(zone).date()
        for offset in range(0, 3):  # today, tomorrow, and one more for a skipped hour
            for at in self.times():
                wall = datetime.combine(day + timedelta(days=offset), at)
                slot = wall.replace(tzinfo=zone).astimezone(UTC)
                if slot > after:
                    return slot
        return None  # unreachable: the times repeat every day


def parse_check_at(text: str) -> list[str]:
    """Read `--check-at`: times like `09:00,17:30`."""
    return [t.strip() for t in text.split(",") if t.strip()]


class CatchUp(BaseModel):
    """What a routine does about fires it missed (the machine slept or the daemon was off).

    `once` runs one catch-up for all the fires missed; `skip` runs none. With
    `stale_after`, a missed fire that long overdue is skipped under either policy. A
    one-shot ignores all of this: it always runs.
    """

    policy: Literal["once", "skip"] = "once"
    stale_after: timedelta | None = None

    def runs(self, late_by: timedelta) -> bool:
        """Whether a catch-up run is made for a missed fire that is `late_by` overdue."""
        if self.policy == "skip":
            return False
        return self.stale_after is None or late_by <= self.stale_after


MISSED_AFTER = timedelta(minutes=5)  # later than this, a fire was missed, not just late
MISSED_SCAN_LIMIT = 5000  # slots counted for one missed stretch


@dataclass(frozen=True)
class Missed:
    """The fires a due routine missed: how many, and how overdue the latest is."""

    count: int
    late_by: timedelta


Trigger = AtTrigger | EveryTrigger | CronTrigger | SilenceTrigger | OnSignal
TRIGGERS: dict[str, type[Trigger]] = {
    "at": AtTrigger,
    "every": EveryTrigger,
    "cron": CronTrigger,
    "silence": SilenceTrigger,
    "on": OnSignal,
}


def is_repeating(trigger: Trigger) -> bool:
    """Whether the trigger fires again on a schedule: every, cron, silence (not a signal)."""
    return isinstance(trigger, EveryTrigger | CronTrigger | SilenceTrigger)


def next_slot(
    trigger: Trigger,
    hours: ActiveHours | None,
    fired: datetime,
    now: datetime,
    *,
    inclusive: bool = False,
) -> datetime | None:
    """The slot after `fired` and `now` that is inside the active hours, or None.

    With `inclusive`, `fired` is itself a slot and counts if it is inside the hours.

    None is also the answer for a one-shot, and for a schedule that never meets the
    hours within a generous look ahead.
    """
    slot = fired if inclusive else trigger.next_fire(fired, now)
    if hours is None or isinstance(trigger, AtTrigger | OnSignal):
        return slot
    zone = trigger.zone()
    for _ in range(SLOT_SCAN_LIMIT):
        if slot is None or hours.contains(slot, zone):
            return slot
        slot = trigger.next_fire(slot, slot)
    return None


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
    # A job that ends in this fire says how: `succeeded(routine_id)`, or
    # `failed(routine_id, why, run_id)`. Wired to `RoutineFailures` by the loop.
    succeeded: Callable[[str], None] = lambda _routine_id: None
    failed: Callable[[str, str, str | None], None] = lambda _id, _why, _run: None
    note: str = ""  # what the routine's Check found, for a worker's prompt
    signals: tuple[Signal, ...] = ()  # what an `on` routine was woken by, oldest first
    depth: int = 0  # how deep the signal chain is that woke it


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
        if result.outcome == OK:
            ctx.succeeded(routine.id)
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
    active_hours: ActiveHours | None
    state: str
    pause_reason: str | None
    consecutive_failures: int
    next_fire_at: str | None
    last_fired_at: str | None
    created_at: str
    updated_at: str
    skips: list[dict[str, str]] = field(default_factory=list)
    catchup: CatchUp = field(default_factory=CatchUp)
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
        active_hours=ActiveHours.model_validate(m["active_hours"])
        if m["active_hours"]
        else None,
        state=m["state"],
        pause_reason=m["pause_reason"],
        consecutive_failures=m["consecutive_failures"],
        next_fire_at=m["next_fire_at"],
        last_fired_at=m["last_fired_at"],
        created_at=m["created_at"],
        updated_at=m["updated_at"],
        skips=m["skips"] or [],
        catchup=CatchUp.model_validate(m["catchup"]) if m["catchup"] else CatchUp(),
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
    active_hours: ActiveHours | None = None
    catchup: CatchUp = field(default_factory=CatchUp)


LIMIT_HOLD = "rate limit until "  # the pause reason the daemon sets while a limit holds


class Routines:
    """Routines over the daemon's store; time comes from the store's clock."""

    def __init__(self, store: Store, agents_root: Path) -> None:
        """Keep routines in `store`; `agents_root` holds the agents' homes."""
        self._store = store
        self.agents_root = agents_root
        self._engine = store.engine

    @property
    def store(self) -> Store:
        """The store routines live in."""
        return self._store

    def now(self) -> datetime:
        """The current time, from the injected clock."""
        return self._store.now()

    def create(self, new: NewRoutine) -> Routine:
        """Add a routine, or refuse one that breaks the rules."""
        self._check_signal_trigger(new.trigger)
        if isinstance(new.job, RunJob):
            self._check_instructions(new)
        elif isinstance(new.job, RemindJob) and not new.job.title.strip():
            raise refuse(422, "a reminder needs a title: pass `--remind <what>`")
        elif isinstance(new.job, CommandJob):
            script_in_home(self.agents_root / new.owner, new.job.script)
        if new.check_script is not None:
            script_in_home(self.agents_root / new.owner, new.check_script)
        output = self._checked_output(new.output)
        now = self._store.now()
        self._check_schedule(new)
        first = new.trigger.first_fire(now)
        if first and new.active_hours:
            first = next_slot(
                new.trigger, new.active_hours, first, first, inclusive=True
            )
        if first is None and not isinstance(new.trigger, OnSignal):
            raise refuse(
                422,
                "no fire of this schedule falls inside the active hours: fix `--hours`",
            )
        routine_id = uuid.uuid4().hex
        if isinstance(new.job, RunJob):
            what = new.job.brief()
        elif isinstance(new.job, CommandJob):
            what = new.job.script
        else:
            what = new.job.title
        name = (new.name or "").strip() or make_gist(what)[:NAME_MAX]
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
                    active_hours=new.active_hours.model_dump(mode="json")
                    if new.active_hours
                    else None,
                    catchup=new.catchup.model_dump(mode="json"),
                    state=ACTIVE,
                    consecutive_failures=0,
                    next_fire_at=_iso(first) if first else None,
                    silent_since=stamp
                    if isinstance(new.trigger, SilenceTrigger)
                    else None,
                    created_at=stamp,
                    updated_at=stamp,
                )
            )
        return self.require(routine_id)

    @staticmethod
    def _check_signal_trigger(trigger: Trigger) -> None:
        if isinstance(trigger, OnSignal):
            require_filter(trigger.on, trigger.filter)
        if isinstance(trigger, SilenceTrigger):
            trigger.check()

    def _check_schedule(self, new: NewRoutine) -> None:
        trigger = new.trigger
        if isinstance(trigger, EveryTrigger):
            trigger.zone()
            if trigger.every < MIN_INTERVAL:
                raise refuse(
                    422,
                    "a routine repeats at most every 15 minutes: lengthen `--every`",
                )
        if isinstance(trigger, CronTrigger):
            trigger.check()
        if new.active_hours is not None:
            if not is_repeating(trigger):
                raise refuse(
                    422,
                    "active hours need a repeating routine: drop `--hours` or use `--every`",
                )
            new.active_hours.check()

    def _check_instructions(self, new: NewRoutine) -> None:
        job = new.job
        assert isinstance(job, RunJob)
        if job.playbook is not None:
            self._check_playbook(new.owner, job.playbook)
        elif is_repeating(new.trigger) and not isinstance(new.trigger, SilenceTrigger):
            raise refuse(
                422,
                "a repeating routine follows a playbook in your home: "
                "pass `--playbook <path>`",
            )
        if job.prompt is not None and job.playbook is not None:
            raise refuse(422, "give `--playbook` or `--prompt`, not both")
        if job.playbook is None:
            self._check_prompt(job.prompt or "")

    def _check_playbook(self, owner: str, playbook: str) -> None:
        home = (self.agents_root / owner).resolve()
        path = (home / playbook).resolve()
        if not (path.is_relative_to(home) and path.is_file()):
            raise refuse(
                422,
                f"no playbook {playbook} in your home: "
                "write it there, then pass its path with `--playbook`",
            )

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

    def missed(self, routine: Routine) -> Missed | None:
        """The fires a due routine missed, or None if it is on time (or a one-shot)."""
        if routine.next_fire_at is None or not is_repeating(routine.trigger):
            return None
        now = self._store.now()
        slot = datetime.fromisoformat(routine.next_fire_at)
        if now - slot <= MISSED_AFTER:
            return None
        count = 1
        while count < MISSED_SCAN_LIMIT:
            following = next_slot(routine.trigger, routine.active_hours, slot, slot)
            if following is None or following > now:
                break
            slot, count = following, count + 1
        return Missed(count, now - slot)

    def silent(self, routine: Routine) -> bool:
        """Whether a silence routine's window has passed with nothing matching: time to fire."""
        trigger = routine.trigger
        assert isinstance(trigger, SilenceTrigger)
        with self._engine.connect() as conn:
            since = conn.execute(
                sa.select(routines_table.c.silent_since).where(
                    routines_table.c.id == routine.id
                )
            ).scalar()
        if since is None:
            return True
        return self._store.now() - datetime.fromisoformat(since) >= trigger.window

    def restart_silence(self, routine: Routine) -> None:
        """Begin a silence routine's next window now: it fired, so it waits a whole one."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(routines_table)
                .where(routines_table.c.id == routine.id)
                .values(silent_since=_iso(self._store.now()))
            )

    def hold_for_limit(self, routine: Routine, until: datetime) -> bool:
        """Pause a due routine until the usage limit resets; it keeps its fire time.

        Not a failure: the daemon sets the reason, and `release_limit_holds` lifts it.
        """
        with self._engine.begin() as conn:
            held = conn.execute(
                sa.update(routines_table)
                .where(
                    routines_table.c.id == routine.id,
                    routines_table.c.state == ACTIVE,
                    routines_table.c.next_fire_at == routine.next_fire_at,
                )
                .values(
                    state=PAUSED,
                    pause_reason=f"{LIMIT_HOLD}{until.astimezone(UTC):%Y-%m-%d %H:%M} UTC",
                    updated_at=_iso(self._store.now()),
                )
            )
        return held.rowcount == 1

    def release_limit_holds(self) -> int:
        """Wake the routines the limit held; they are due, and catch-up handles them."""
        with self._engine.begin() as conn:
            released = conn.execute(
                sa.update(routines_table)
                .where(
                    routines_table.c.state == PAUSED,
                    routines_table.c.pause_reason.like(f"{LIMIT_HOLD}%"),
                )
                .values(
                    state=ACTIVE,
                    pause_reason=None,
                    updated_at=_iso(self._store.now()),
                )
            )
        return released.rowcount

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
        following = next_slot(routine.trigger, routine.active_hours, fired, now)
        if following is None and is_repeating(routine.trigger):
            return self._pause_unschedulable(routine, now)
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
                    # An `on` routine waits for its next signal; a one-shot is spent.
                    state=ACTIVE
                    if following or isinstance(routine.trigger, OnSignal)
                    else SPENT,
                    last_fired_at=_iso(now),
                    updated_at=_iso(now),
                )
            )
        return taken.rowcount == 1

    def _pause_unschedulable(self, routine: Routine, now: datetime) -> bool:
        """Hold a repeating routine whose schedule no longer meets its active hours."""
        with self._engine.begin() as conn:
            taken = conn.execute(
                sa.update(routines_table)
                .where(
                    routines_table.c.id == routine.id,
                    routines_table.c.state == ACTIVE,
                    routines_table.c.next_fire_at == routine.next_fire_at,
                )
                .values(
                    next_fire_at=None,
                    state=PAUSED,
                    pause_reason="no slot inside its active hours",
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
                following = next_slot(routine.trigger, routine.active_hours, slot, now)
                next_fire = _iso(following) if following else next_fire
        self._set_state(
            routine,
            frm=PAUSED,
            values={
                "state": ACTIVE,
                "pause_reason": None,
                "next_fire_at": next_fire,
                "consecutive_failures": 0,
            },
            refusal=f"{routine.name} is {routine.state}: only a paused routine resumes",
        )
        return self.require(routine.id)

    def note_success(self, routine_id: str) -> None:
        """A run succeeded: the routine's consecutive failures start over."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(routines_table)
                .where(
                    routines_table.c.id == routine_id,
                    routines_table.c.consecutive_failures > 0,
                )
                .values(consecutive_failures=0)
            )

    def note_failure(self, routine_id: str) -> Routine | None:
        """A run failed: count it (one statement, so none is lost) and return the routine.

        None if the routine is gone.
        """
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(routines_table)
                .where(routines_table.c.id == routine_id)
                .values(consecutive_failures=routines_table.c.consecutive_failures + 1)
            )
        return self.get(routine_id)

    def schedule_retry(self, routine: Routine, delay: timedelta) -> bool:
        """Fire a spent one-shot again after `delay`. False if it is not spent (or is gone)."""
        now = self._store.now()
        with self._engine.begin() as conn:
            taken = conn.execute(
                sa.update(routines_table)
                .where(
                    routines_table.c.id == routine.id,
                    routines_table.c.state == SPENT,
                )
                .values(
                    state=ACTIVE,
                    next_fire_at=_iso(now + delay),
                    updated_at=_iso(now),
                )
            )
        return taken.rowcount == 1

    def auto_pause(self, routine: Routine, reason: str) -> bool:
        """Hold an active routine the daemon gave up on, saying why. False if not active."""
        with self._engine.begin() as conn:
            taken = conn.execute(
                sa.update(routines_table)
                .where(
                    routines_table.c.id == routine.id,
                    routines_table.c.state == ACTIVE,
                )
                .values(
                    state=PAUSED,
                    pause_reason=reason,
                    updated_at=_iso(self._store.now()),
                )
            )
        return taken.rowcount == 1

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
