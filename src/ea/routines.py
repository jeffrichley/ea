"""Routines: saved instructions for one agent, fired by the daemon's own loop.

A routine is a row in the daemon store. Its **trigger** says when it fires
(`ea.routine_triggers`), its **job** says what it does and its **output** says where
results go (`ea.routine_jobs`). This module is the row: `Routine`, and `Routines`, which
creates, finds and changes them.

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
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from pydantic import BaseModel
from sqlalchemy.engine import Row

from ea.api_common import refuse
from ea.routine_jobs import (
    JOBS,
    OUTPUTS,
    CommandJob,
    Job,
    NoOutput,
    Output,
    RemindJob,
    RunJob,
    ThreadOutput,
)
from ea.routine_triggers import (
    MIN_CHEAP_INTERVAL,
    MIN_INTERVAL,
    MISSED_AFTER,
    MISSED_SCAN_LIMIT,
    TRIGGERS,
    ActiveHours,
    CatchUp,
    CronTrigger,
    EveryTrigger,
    Missed,
    OnSignal,
    SilenceTrigger,
    Trigger,
    is_repeating,
    next_slot,
    too_often,
)
from ea.scripts import script_in_home
from ea.signals import require_filter
from ea.store import ACTIVE, PAUSED, SPENT, Store, make_gist, routines_table
from ea.timeutil import iso

SKIPS_KEPT = 20
PROMPT_MAX = 500
NAME_MAX = 60


class Skip(BaseModel):
    """A fire that was skipped, and why."""

    at: str
    reason: str


class CheckRun(BaseModel):
    """How a routine's check last ended, and how many checks in a row ended in error."""

    at: str
    outcome: str
    error: str | None = None
    errors: int = 0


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
    skips: list[Skip] = field(default_factory=list)
    catchup: CatchUp = field(default_factory=CatchUp)
    check_script: str | None = None
    check_state: Any = None  # what the check saved: its own JSON
    last_check: CheckRun | None = None

    def fire_time(self) -> datetime | None:
        """When it fires next, as a time; None for one waiting on a signal or spent."""
        return datetime.fromisoformat(self.next_fire_at) if self.next_fire_at else None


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
        skips=[Skip.model_validate(s) for s in m["skips"] or []],
        catchup=CatchUp.model_validate(m["catchup"]) if m["catchup"] else CatchUp(),
        check_script=m["check_script"],
        check_state=(m["check_state"] or {}).get("state"),
        last_check=CheckRun.model_validate(last)
        if (last := (m["check_state"] or {}).get("last"))
        else None,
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
        # Set by `ea.features`: why a new routine must start held (a feature it needs is off).
        self.hold_reason: Callable[[Routine], str | None] = lambda _routine: None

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
        stamp = iso(now)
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
                    next_fire_at=iso(first) if first else None,
                    silent_since=stamp
                    if isinstance(new.trigger, SilenceTrigger)
                    else None,
                    created_at=stamp,
                    updated_at=stamp,
                )
            )
        created = self.require(routine_id)
        reason = self.hold_reason(created)
        return self.hold(created, reason) if reason else created

    @staticmethod
    def _check_signal_trigger(trigger: Trigger) -> None:
        if isinstance(trigger, OnSignal):
            require_filter(trigger.on, trigger.filter)
        if isinstance(trigger, SilenceTrigger):
            trigger.check()

    @staticmethod
    def _floor(new: NewRoutine) -> timedelta:
        """How often a routine may repeat: a model is woken only by a run with no check."""
        wakes_model = new.job.uses_model and new.check_script is None
        return MIN_INTERVAL if wakes_model else MIN_CHEAP_INTERVAL

    def _check_schedule(self, new: NewRoutine) -> None:
        trigger = new.trigger
        floor = self._floor(new)
        if isinstance(trigger, EveryTrigger):
            trigger.zone()
            if trigger.every < floor:
                raise too_often(floor, "--every")
        if isinstance(trigger, CronTrigger):
            trigger.check(floor)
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
                    routines_table.c.next_fire_at <= iso(self._store.now()),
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
        slot = routine.fire_time()
        if slot is None or not is_repeating(routine.trigger):
            return None
        now = self._store.now()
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
                .values(silent_since=iso(self._store.now()))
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
                    updated_at=iso(self._store.now()),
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
                    updated_at=iso(self._store.now()),
                )
            )
        return released.rowcount

    def claim_fire(self, routine: Routine) -> bool:
        """Take this fire of the routine: move it to its next time, or spend it.

        One statement, guarded by the `next_fire_at` the caller saw, so two callers
        can never both take the same fire. False if someone else did, or the routine
        was removed, paused or moved meanwhile.
        """
        fired = routine.fire_time()
        if fired is None:
            return False
        now = self._store.now()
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
                    next_fire_at=iso(following) if following else None,
                    # An `on` routine waits for its next signal; a one-shot is spent.
                    state=ACTIVE
                    if following or isinstance(routine.trigger, OnSignal)
                    else SPENT,
                    last_fired_at=iso(now),
                    updated_at=iso(now),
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
                    last_fired_at=iso(now),
                    updated_at=iso(now),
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

    def hold(self, routine: Routine, reason: str) -> Routine:
        """Hold an active routine for `reason` (the daemon's, like a missing feature)."""
        self._set_state(
            routine,
            frm=ACTIVE,
            values={"state": PAUSED, "pause_reason": reason},
            refusal=f"{routine.name} is {routine.state}: only an active routine pauses",
        )
        return self.require(routine.id)

    def rehold(self, routine: Routine, reason: str) -> None:
        """Change the reason a paused routine is held for; it stays paused."""
        self._set_state(
            routine,
            frm=PAUSED,
            values={"pause_reason": reason},
            refusal=f"{routine.name} is {routine.state}: only a paused routine changes reason",
        )

    def resume(self, routine: Routine) -> Routine:
        """Let a paused routine fire again.

        A fire time that passed while it was paused is not replayed for a repeating
        routine (it moves on to its next slot); a one-shot still fires, once, at once.
        """
        now = self._store.now()
        next_fire = routine.next_fire_at
        slot = routine.fire_time()
        if slot is not None and slot <= now:
            following = next_slot(routine.trigger, routine.active_hours, slot, now)
            next_fire = iso(following) if following else next_fire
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
                    next_fire_at=iso(now + delay),
                    updated_at=iso(now),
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
                    updated_at=iso(self._store.now()),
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
                .values(updated_at=iso(self._store.now()), **values)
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
                "last": CheckRun(
                    at=iso(self._store.now()),
                    outcome=outcome,
                    error=error,
                    errors=errors,
                ).model_dump(),
            }
            conn.execute(
                sa.update(routines_table)
                .where(routines_table.c.id == routine.id)
                .values(check_state=envelope)
            )
        return errors

    def log_skip(self, routine: Routine, reason: str) -> None:
        """Record that a fire was skipped, on the routine, newest last."""
        now = iso(self._store.now())
        with self._engine.begin() as conn:
            current = conn.execute(
                sa.select(routines_table.c.skips).where(
                    routines_table.c.id == routine.id
                )
            ).scalar()
            skips = [*(current or []), Skip(at=now, reason=reason).model_dump()][
                -SKIPS_KEPT:
            ]
            conn.execute(
                sa.update(routines_table)
                .where(routines_table.c.id == routine.id)
                .values(skips=skips)
            )
