"""Property tests of catch-up: arbitrary sleeps honour each policy exactly.

Time is a `ManualClock`, so each example is deterministic. The expectations are worked
from the spec (slots every hour, a five-minute grace before a late fire counts as
missed), not from the loop's own code.
"""

import tempfile
from datetime import timedelta
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from ea.ledger import Ledger
from ea.routine_jobs import RunJob
from ea.routine_loop import RoutineLoop
from ea.routine_triggers import AtTrigger, CatchUp, EveryTrigger
from ea.routines import NewRoutine, Routines
from ea.store import Store, migrate
from ea.wake import WakeSummaries
from helpers import ManualClock

HOUR = 3600
GRACE = 300

policies = st.sampled_from(["once", "skip"])
stale = st.none() | st.integers(1, 20 * 60).map(lambda m: timedelta(minutes=m))
sleeps = st.integers(1, 30 * 24 * 60)  # minutes asleep


def run(routine_for, minutes):
    """Make a routine, sleep `minutes` with the loop running before, return the results."""
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "ea.db"
        migrate(db)
        clock = ManualClock()
        store = Store(db, clock=clock)
        try:
            ledger = Ledger(store)
            home = Path(tmp) / "agents" / "researcher"
            home.mkdir(parents=True)
            (home / "morning.md").write_text("# Morning\n")
            routines = Routines(store, Path(tmp) / "agents")
            loop = RoutineLoop(routines, ledger, lambda: None)
            routines.create(routine_for(clock))
            loop.fire_due()
            clock.advance(minutes * 60)
            loop.fire_due()
            return len(ledger.tasks()), WakeSummaries(store).recent()
        finally:
            store.close()


def hourly(policy, stale_after):
    def make(_clock):
        return NewRoutine(
            owner="researcher",
            trigger=EveryTrigger(every=timedelta(hours=1)),
            job=RunJob(playbook="morning.md"),
            catchup=CatchUp(policy=policy, stale_after=stale_after),
        )

    return make


@settings(max_examples=60, deadline=None)
@given(policy=policies, stale_after=stale, minutes=sleeps)
def test_any_sleep_runs_or_skips_exactly_as_the_policy_says(
    policy, stale_after, minutes
):
    jump = minutes * 60
    slots = jump // HOUR  # fires at 1h, 2h, ... inside the jump
    ran, wakes = run(hourly(policy, stale_after), minutes)

    if slots == 0:
        assert (ran, wakes) == (0, [])
        return
    first_late = jump - HOUR
    if first_late <= GRACE:  # on time, not a miss: it runs whatever the policy
        assert ran == 1
        return
    latest_late = jump - slots * HOUR
    expected = policy == "once" and (
        stale_after is None or latest_late <= stale_after.total_seconds()
    )
    assert ran == int(expected)
    [wake] = wakes
    assert (wake.ran, wake.skipped, wake.failed) == (
        int(expected),
        slots - int(expected),
        0,
    )


@settings(max_examples=40, deadline=None)
@given(policy=policies, stale_after=stale, minutes=sleeps)
def test_a_one_shot_always_runs_after_any_sleep(policy, stale_after, minutes):
    def make(clock):
        return NewRoutine(
            owner="researcher",
            trigger=AtTrigger(at=clock.at(HOUR)),
            job=RunJob(prompt="x"),
            catchup=CatchUp(policy=policy, stale_after=stale_after),
        )

    ran, _ = run(make, minutes + 60)  # always at least past its time

    assert ran == 1
