"""The routine loop: fire what is due, then sleep to the earliest next fire time.

The daemon owns one `RoutineLoop`. Each pass takes every due routine's fire
(`Routines.claim_fire`, so none is taken twice), runs its job, and then waits until the
earliest `next_fire_at` in the store or until `wake` is called, whichever is first.
Creating or removing a routine calls `wake`, so the wait is recomputed. Nothing lives
in memory but the wake flag: a restart reads the same rows and carries on.

The wait is also capped at `MAX_SLEEP_SECONDS`, so a clock that jumps (a laptop waking)
is noticed within that long. Time is read only from the store's injected clock; a test
moves the clock and calls `fire_due`.
"""

import asyncio
import contextlib
import json
import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

from ea import checks
from ea.ledger import Ledger
from ea.limits import UsageLimits
from ea.outcomes import ERROR, FIRE, QUIET
from ea.push import PushService
from ea.routine_failures import RoutineFailures
from ea.routine_jobs import FireContext
from ea.routine_output import Delivery
from ea.routine_triggers import (
    MISSED_AFTER,
    AtTrigger,
    Missed,
    OnSignal,
    SilenceTrigger,
)
from ea.routines import Routine, Routines
from ea.scripts import ScriptResult, run_script
from ea.signals import Signal
from ea.store import PAUSED, make_gist
from ea.tokens import TokenRegistry
from ea.wake import FAILED, OFF, RAN, SKIPPED, SLEPT, WakeSummaries, WakeTally

log = logging.getLogger(__name__)

MAX_SLEEP_SECONDS = 60.0
CHECKING = "checking"  # a fate not yet known: the routine's check is running


class RoutineLoop:
    """Fires routines when they are due."""

    def __init__(  # noqa: PLR0913, PLR0917 -- wiring: the loop's collaborators
        self,
        routines: Routines,
        ledger: Ledger,
        kick: Callable[[], None],
        max_sleep: float = MAX_SLEEP_SECONDS,
        push: PushService | None = None,
        failures: RoutineFailures | None = None,
        tokens: TokenRegistry | None = None,
        limits: UsageLimits | None = None,
        delivery: Delivery | None = None,
        on_tick: Callable[[], None] | None = None,
    ) -> None:
        """Fire `routines`' jobs against `ledger`; `kick` nudges the worker manager.

        `on_tick` runs at the start of every pass, for upkeep that must not wait for a
        restart (a new home's routines).
        """
        self._on_tick = on_tick
        self._routines = routines
        self._ledger = ledger
        self._kick = kick
        self._max_sleep = max_sleep
        self._push = push
        self._failures = failures or RoutineFailures(routines, ledger)
        self._failures.wake = self.wake
        self._limits = limits
        self._delivery = delivery
        self._wakes = WakeSummaries(routines.store)
        self._last_pass: datetime | None = None
        self._waking: tuple[WakeTally, timedelta] | None = None  # waiting on checks
        self._tokens = tokens
        self._checking: set[str] = set()  # routines whose check is running
        self._scripts: set[str] = set()  # routines whose script job is running
        self._checked: queue.SimpleQueue[tuple[Routine, ScriptResult]] = (
            queue.SimpleQueue()
        )
        self._wake = asyncio.Event()
        self._running: asyncio.AbstractEventLoop | None = None
        self._threads: list[threading.Thread] = []

    def wake(self) -> None:
        """Look at the routines again now: one was added or removed.

        Safe from any thread: once the loop runs, the flag is set on its event loop.
        """
        if self._running is None:
            self._wake.set()
        else:
            self._running.call_soon_threadsafe(self._wake.set)

    def _background(self, work: Callable[[], None]) -> None:
        """Run slow work (a script) on its own thread, so the loop keeps firing."""

        def guarded() -> None:
            try:
                work()
            except Exception:
                log.exception("a routine's background job failed")

        thread = threading.Thread(target=guarded, daemon=True)
        self._threads = [t for t in self._threads if t.is_alive()]
        self._threads.append(thread)
        thread.start()

    def _going(self, routine: Routine) -> bool:
        """Whether the routine's last run is still going: its task, or its script."""
        if routine.id in self._scripts:
            return True
        return routine.job.uses_model and self._ledger.routine_going(routine.id)

    def _tracked(self, routine: Routine) -> Callable[[Callable[[], None]], None]:
        """A way to run the routine's slow work that knows the routine is going."""

        def run(work: Callable[[], None]) -> None:
            self._scripts.add(routine.id)

            def done() -> None:
                try:
                    work()
                finally:
                    self._scripts.discard(routine.id)

            self._background(done)

        return run

    def join(self, timeout: float | None = None) -> None:
        """Wait for the background jobs started so far: for tests."""
        for thread in list(self._threads):
            thread.join(timeout)

    def settle(self) -> int:
        """Wait for background work and checks started so far, then act on them.

        For tests. Returns how many jobs fired from checks.
        """
        self.join()
        return self._finish_checks()

    def fire_due(self) -> int:
        """Fire every routine whose time has come; return how many fired.

        A fire missed by more than `MISSED_AFTER` follows its routine's catch-up
        policy. If the loop itself was away that long (the machine slept, or the daemon
        was off), one wake summary says how many of the missed fires ran, how many
        were skipped or failed, one-shots and reminders that ran late included (see
        `ea.wake`).
        While a usage limit is in force, due routines that need a model wait for the
        reset (`hold_for_limit`) and are handled by catch-up once it is over.
        """
        if self._on_tick is not None:
            self._on_tick()
        self._ledger.signals.sweep(self._ledger)
        fired = self._finish_checks()
        if self._push is not None:
            self._push.release_held()  # quiet hours holds pushes, not routines
        now = self._routines.now()
        kind, away_since = self._away(now)
        self._last_pass = now
        self._wakes.note_pass(now)
        tally = WakeTally(kind) if kind is not None else None
        held_until = self._limits.waiting_until() if self._limits else None
        if held_until is None:
            self._routines.release_limit_holds()
        fires, earliest = self._fire_each_due(now, held_until, tally)
        fired += fires
        if tally is not None and tally.touched:
            self._flush_wake()  # an earlier wake still waiting on checks ends here
            self._waking = (tally, now - (away_since or earliest or now))
            self._record_wake_if_settled()
        return fired

    def _fire_each_due(
        self, now: datetime, held_until: datetime | None, tally: WakeTally | None
    ) -> tuple[int, datetime | None]:
        """Take each due routine's fire; how many fired, and the oldest slot missed."""
        fired = 0
        earliest: datetime | None = None
        for routine in self._routines.due():
            if (
                held_until is not None
                and routine.job.uses_model
                and self._routines.hold_for_limit(routine, held_until)
            ):
                continue
            missed = self._routines.missed(routine)
            slot = routine.fire_time()
            count = self._late_fires(routine, missed, now)
            if tally is not None and count and slot is not None:
                earliest = min(earliest or slot, slot)
            did = self._take(routine, missed)
            if did is None:
                continue
            if routine.check_script is None:
                fired += did in (RAN, FAILED)  # a check's job fires later
            if tally is not None and count:
                if did == CHECKING:
                    tally.wait(routine.id, count)  # counted when its check says
                else:
                    tally.settle(count, did)
        return fired, earliest

    def _away(self, now: datetime) -> tuple[str | None, datetime | None]:
        """How the loop was away, and since when: (None, None) if it was not.

        A running loop that finds the clock jumped slept with the machine. A loop that
        has just started reads the stored time of the last pass: the daemon was off, which
        is all it can say (see `ea.wake`).
        """
        if self._last_pass is not None:
            if now - self._last_pass > MISSED_AFTER:
                return SLEPT, self._last_pass
            return None, None
        stored = self._wakes.last_pass()
        if stored is None:
            return OFF, None
        return (OFF, stored) if now - stored > MISSED_AFTER else (None, None)

    def _late_fires(
        self, routine: Routine, missed: Missed | None, now: datetime
    ) -> int:
        """How many fires of a due routine were missed: 0 if it is on time.

        A one-shot or reminder that is late counts as one: it always runs, but it ran
        late, and a wake says so.
        """
        if missed is not None:
            return missed.count
        slot = routine.fire_time()
        if slot is None or not isinstance(routine.trigger, AtTrigger):
            return 0
        return 1 if now - slot > MISSED_AFTER else 0

    def _flush_wake(self) -> None:
        """Record the wake that is waiting on checks as it stands."""
        if self._waking is not None:
            tally, slept = self._waking
            self._waking = None
            self._wakes.record(slept, tally)

    def _record_wake_if_settled(self) -> None:
        if self._waking is not None and not self._waking[0].waiting:
            self._flush_wake()

    def _check_ended(self, routine_id: str, fate: str) -> None:
        """A routine's check finished: its missed fires, if a wake waits on them, settle."""
        if self._waking is not None:
            self._waking[0].resolve(routine_id, fate)
            self._record_wake_if_settled()

    def _take(self, routine: Routine, missed: Missed | None) -> str | None:
        """Claim a due fire and run it unless catch-up skips it.

        Its fate (`RAN`, `SKIPPED`, `FAILED`, or `CHECKING` while a check decides), or
        None if someone else took the fire.
        """
        if missed is not None and not routine.catchup.runs(missed.late_by):
            return SKIPPED if self._routines.claim_fire(routine) else None
        if isinstance(routine.trigger, SilenceTrigger):
            # A check time: fire only if the whole window passed with nothing matching,
            # and then wait a whole new one.
            if not self._routines.silent(routine):
                return SKIPPED if self._routines.claim_fire(routine) else None
            self._routines.restart_silence(routine)
        if routine.check_script is not None:
            # counted when the check says: ran, skipped or failed
            return CHECKING if self._begin_check(routine) else SKIPPED
        # A job that must not lose a fire runs first and claims after, so a crash
        # in between repeats it (the job skips a fire it already made).
        after = routine.job.claim_after_fire
        fate = self._fire(routine, "its time came") if after else SKIPPED
        if not self._routines.claim_fire(routine):
            return None
        if not after:
            fate = self._fire(routine, "its time came")
        return fate

    def run_now(self, routine: Routine) -> bool:
        """Fire the routine now, leaving its next scheduled fire where it is.

        False if it was skipped because its last run is still going.
        """
        return self._fire(routine, "run by hand", by_hand=True) != SKIPPED

    def _begin_check(self, routine: Routine) -> bool:
        """Start the routine's check off the loop; its result is acted on by `_finish_checks`.

        A reminder claims its fire only after the job ran (see `fire_due`), so it stays
        due while its check runs; `_checking` keeps the loop from starting it twice.
        """
        if routine.id in self._checking:
            return False
        if not routine.job.claim_after_fire:
            if not self._routines.claim_fire(routine):
                return False
            if self._going(routine):
                self._routines.log_skip(
                    routine, "skipped, the previous run was still going (its time came)"
                )
                self._ledger.signals.regather(routine.id)
                return False
        self._checking.add(routine.id)
        session = self._tokens.issue_read_only(routine.owner) if self._tokens else None
        env = self._tokens.env(session) if self._tokens and session else {}
        stdin = json.dumps(routine.check_state)
        home = self._routines.agents_root / routine.owner

        def work() -> None:
            try:
                result = run_script(
                    home,
                    routine.owner,
                    routine.check_script or "",
                    checks.CHECK_TIMEOUT_SECONDS,
                    extra_env=env,
                    stdin=stdin,
                )
            except Exception as error:
                log.exception("check of routine %s failed to run", routine.id)
                result = checks.error_result(error)
            finally:
                if self._tokens and session:
                    self._tokens.revoke(session.token)
            self._checked.put((routine, result))
            self.wake()

        self._background(work)
        return True

    def _finish_checks(self) -> int:
        """Act on every finished check: record it, then fire the job or stay quiet."""
        fired = 0
        while True:
            try:
                routine, result = self._checked.get_nowait()
            except queue.Empty:
                return fired
            self._checking.discard(routine.id)
            current = self._routines.get(routine.id)
            if current is None or current.state == PAUSED:
                self._check_ended(routine.id, SKIPPED)
                continue  # removed or paused while it ran: nothing to fire
            fate = self._decide(current, routine, result)
            self._check_ended(routine.id, fate)
            fired += fate in (RAN, FAILED)

    def _decide(self, current: Routine, snapshot: Routine, result: ScriptResult) -> str:
        verdict = checks.read_verdict(result)
        if isinstance(verdict, checks.CheckError):
            errors = self._routines.record_check(current, ERROR, error=verdict.why)
            if errors >= checks.ERRORS_BEFORE_CARD:
                # One card, its count kept in place, as for a routine's failed runs.
                self._ledger.raise_routine_card(
                    current.owner,
                    current.id,
                    make_gist(
                        f"Check of routine {current.name} failed "
                        f"{errors} times in a row: {verdict.why}"
                    ),
                    errors,
                    kind="check",
                )
            self._claim_late(snapshot)
            return FAILED
        self._routines.record_check(
            current,
            FIRE if verdict.fire else QUIET,
            state=verdict.state,
            has_state=verdict.has_state,
        )
        if not verdict.fire:
            self._claim_late(snapshot)
            return SKIPPED
        fate = self._fire(snapshot, "its time came", note=verdict.note)
        self._claim_late(snapshot)
        return fate

    def _claim_late(self, routine: Routine) -> None:
        """Finish a fire the check ended: claim a reminder's, drop what was gathered.

        A quiet or failed check leaves nothing to act on, so the signals an on-signal
        routine gathered are dropped (a fire that ran has taken them already).
        """
        if isinstance(routine.trigger, OnSignal):
            self._ledger.signals.take(routine.id)
        if routine.job.claim_after_fire:
            self._routines.claim_fire(routine)

    def _fire(
        self, routine: Routine, why: str, note: str = "", *, by_hand: bool = False
    ) -> str:
        """Run the job unless a worker run of the routine is going: then log a skip.

        Its fate: `RAN`, `SKIPPED` (still going, or nothing gathered) or `FAILED`.

        An on-signal routine's job gets the signals gathered for it, and does not run
        for a scheduled fire that gathered none.
        """
        signals = self._ledger.signals
        if self._going(routine):
            self._routines.log_skip(
                routine, f"skipped, the previous run was still going ({why})"
            )
            signals.regather(routine.id)  # what it gathered waits for the next window
            return SKIPPED
        ctx = FireContext(
            self._ledger,
            self._routines.now(),
            self._kick,
            self._push,
            self._routines.agents_root,
            self._tracked(routine),
            self._routines.thread_exists,
            succeeded=self._failures.succeeded,
            deliver=self._deliver,
            failed=self._failures.failed,
            note=note,
            by_hand=by_hand,
        )
        if isinstance(routine.trigger, OnSignal):
            run_on = self._gathered(routine)
            if not run_on and why == "its time came":
                return SKIPPED
            ctx = replace(
                ctx,
                signals=tuple(run_on),
                depth=max((s.depth for s in run_on), default=0),
            )
        try:
            routine.job.fire(routine, ctx)
        except Exception as error:
            # One broken routine must not stop the loop; it counts as a failed run.
            log.exception("routine %s failed to fire", routine.id)
            self._failures.failed(routine.id, f"{type(error).__name__}: {error}")
            return FAILED
        return RAN

    def _gathered(self, routine: Routine) -> list[Signal]:
        """The signals an on-signal routine runs on, from its inbox.

        Those past the depth cap are not run on: a Needs-you card says so, so a runaway
        chain is heard, not silent.
        """
        signals = self._ledger.signals
        run_on, too_deep = signals.take(routine.id)
        if too_deep:
            self._ledger.raise_routine_card(
                routine.owner,
                routine.id,
                make_gist(
                    f"{routine.name} did not fire on {too_deep[0].type}: signals from "
                    f"its own work chain deeper than {signals.depth_cap()}"
                ),
                len(too_deep),
                kind="signal depth",
            )
        return run_on

    def _deliver(self, routine: Routine, text: str, run_id: str) -> None:
        if self._delivery is not None:
            self._delivery.deliver_text(routine, text, run_id)

    def sleep_for(self) -> float:
        """Seconds to wait before the earliest next fire, at most the cap."""
        earliest = self._routines.next_fire()
        if earliest is None:
            return self._max_sleep
        wait = (earliest - self._routines.now()).total_seconds()
        return min(max(wait, 0.0), self._max_sleep)

    async def run_forever(self) -> None:
        """Fire and sleep, until cancelled."""
        self._running = asyncio.get_running_loop()
        while True:
            self._wake.clear()  # before firing, so a wake during it is not lost
            self.fire_due()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self.sleep_for())
