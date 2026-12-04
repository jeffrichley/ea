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
from collections.abc import Callable
from dataclasses import replace

from ea.ledger import ASSISTANT, Ledger
from ea.routines import FireContext, OnSignal, Routine, Routines
from ea.store import make_gist

log = logging.getLogger(__name__)

MAX_SLEEP_SECONDS = 60.0


class RoutineLoop:
    """Fires routines when they are due."""

    def __init__(
        self,
        routines: Routines,
        ledger: Ledger,
        kick: Callable[[], None],
        max_sleep: float = MAX_SLEEP_SECONDS,
    ) -> None:
        """Fire `routines`' jobs against `ledger`; `kick` nudges the worker manager."""
        self._routines = routines
        self._ledger = ledger
        self._kick = kick
        self._max_sleep = max_sleep
        self._wake = asyncio.Event()
        self._running: asyncio.AbstractEventLoop | None = None

    def wake(self) -> None:
        """Look at the routines again now: one was added or removed.

        Safe from any thread: once the loop runs, the flag is set on its event loop.
        """
        if self._running is None:
            self._wake.set()
        else:
            self._running.call_soon_threadsafe(self._wake.set)

    def fire_due(self) -> int:
        """Fire every routine whose time has come; return how many fired."""
        signals = self._ledger.signals
        signals.sweep(self._ledger)
        fired = 0
        for routine in self._routines.due():
            if not self._routines.claim_fire(routine):
                continue
            ctx = self._context(routine)
            if ctx is None:
                continue
            fired += 1
            try:
                routine.job.fire(routine, ctx)
            except Exception:
                # One broken routine must not stop the loop; failure routing is #97.
                log.exception("routine %s failed to fire", routine.id)
        return fired

    def _context(self, routine: Routine) -> FireContext | None:
        """What the routine's job gets, or None when the fire has nothing to run on.

        An on-signal routine gets the signals it gathered. Those past the depth cap are not
        run on: a Needs-you card says so, so a runaway chain is heard, not silent.
        """
        ctx = FireContext(self._ledger, self._routines.now(), self._kick)
        if not isinstance(routine.trigger, OnSignal):
            return ctx
        signals = self._ledger.signals
        run_on, too_deep = signals.take(routine.id)
        if too_deep:
            self._ledger.add_notice(
                ASSISTANT,
                make_gist(
                    f"{routine.name} did not fire on {too_deep[0].type}: signals from "
                    f"its own work chain deeper than {signals.depth_cap()}"
                ),
                urgent=True,
            )
        if not run_on:
            return None
        return replace(ctx, signals=tuple(run_on), depth=max(s.depth for s in run_on))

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
