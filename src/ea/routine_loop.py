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
import logging
import threading
from collections.abc import Callable
from datetime import datetime

from ea.ledger import Ledger
from ea.limits import UsageLimits
from ea.push import PushService
from ea.routines import MISSED_AFTER, FireContext, Missed, Routine, Routines
from ea.wake import WakeSummaries

log = logging.getLogger(__name__)

MAX_SLEEP_SECONDS = 60.0


class RoutineLoop:
    """Fires routines when they are due."""

    def __init__(  # noqa: PLR0913, PLR0917 -- the loop's collaborators
        self,
        routines: Routines,
        ledger: Ledger,
        kick: Callable[[], None],
        max_sleep: float = MAX_SLEEP_SECONDS,
        push: PushService | None = None,
        limits: UsageLimits | None = None,
    ) -> None:
        """Fire `routines`' jobs against `ledger`; `kick` nudges the worker manager."""
        self._routines = routines
        self._ledger = ledger
        self._kick = kick
        self._max_sleep = max_sleep
        self._push = push
        self._limits = limits
        self._wakes = WakeSummaries(routines.store)
        self._last_pass: datetime | None = None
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

    def join(self, timeout: float | None = None) -> None:
        """Wait for the background jobs started so far: for tests."""
        for thread in list(self._threads):
            thread.join(timeout)

    def fire_due(self) -> int:
        """Fire every routine whose time has come; return how many fired.

        A fire missed by more than `MISSED_AFTER` follows its routine's catch-up
        policy. If the loop itself was away that long (the machine slept), one wake
        summary says how many of the missed fires ran and how many were skipped.
        While a usage limit is in force, due routines that need a model wait for the
        reset (`hold_for_limit`) and are handled by catch-up once it is over.
        """
        fired = 0
        if self._push is not None:
            self._push.release_held()  # quiet hours holds pushes, not routines
        now = self._routines.now()
        woke = self._last_pass is None or now - self._last_pass > MISSED_AFTER
        away_since = self._last_pass
        self._last_pass = now
        held_until = self._limits.waiting_until() if self._limits else None
        if held_until is None:
            self._routines.release_limit_holds()
        ran = skipped = 0
        earliest: datetime | None = None
        for routine in self._routines.due():
            if (
                held_until is not None
                and routine.job.type == "run"
                and self._routines.hold_for_limit(routine, held_until)
            ):
                continue
            missed = self._routines.missed(routine)
            if missed is not None and woke and routine.next_fire_at:
                slot = datetime.fromisoformat(routine.next_fire_at)
                earliest = min(earliest or slot, slot)
            did = self._take(routine, missed)
            if did is None:
                continue
            fired += did
            if missed is not None and woke:
                ran += did
                skipped += missed.count - did
        if earliest is not None:
            self._wakes.record(now - (away_since or earliest), ran, skipped)
        return fired

    def _take(self, routine: Routine, missed: Missed | None) -> int | None:
        """Claim a due fire and run it unless catch-up skips it.

        1 if the job ran, 0 if nothing did, None if someone else took the fire.
        """
        if missed is not None and not routine.catchup.runs(missed.late_by):
            return 0 if self._routines.claim_fire(routine) else None
        # A job that must not lose a fire runs first and claims after, so a crash
        # in between repeats it (the job skips a fire it already made).
        after = getattr(routine.job, "claim_after_fire", False)
        ran = self._fire(routine, "its time came") if after else False
        if not self._routines.claim_fire(routine):
            return None
        if not after:
            ran = self._fire(routine, "its time came")
        return int(ran)

    def run_now(self, routine: Routine) -> bool:
        """Fire the routine now, leaving its next scheduled fire where it is.

        False if it was skipped because its last run is still going.
        """
        return self._fire(routine, "run by hand")

    def _fire(self, routine: Routine, why: str) -> bool:
        """Run the job unless a worker run of the routine is going: then log a skip."""
        if routine.job.type == "run" and self._ledger.routine_going(routine.id):
            self._routines.log_skip(
                routine, f"skipped, the previous run was still going ({why})"
            )
            return False
        ctx = FireContext(
            self._ledger,
            self._routines.now(),
            self._kick,
            self._push,
            self._routines.agents_root,
            self._background,
            self._routines.thread_exists,
        )
        try:
            routine.job.fire(routine, ctx)
        except Exception:
            # One broken routine must not stop the loop; failure routing is #97.
            log.exception("routine %s failed to fire", routine.id)
        return True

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
