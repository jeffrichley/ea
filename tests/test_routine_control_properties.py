"""Property test of routine overlap: random fires and finishes, invariants after each.

Time is a `ManualClock`, so every run is deterministic for a given Hypothesis seed.
"""

import tempfile
from pathlib import Path

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from ea.ledger import OPEN, RUNNING, Ledger, RunEnd, redelivery_timeout
from ea.routine_jobs import RunJob
from ea.routine_loop import RoutineLoop
from ea.routine_triggers import AtTrigger
from ea.routines import NewRoutine, Routines
from ea.store import Store, migrate
from helpers import ManualClock


class RoutineMachine(RuleBasedStateMachine):
    """Fires, runs, finishes and times out one routine in any order."""

    def __init__(self) -> None:
        super().__init__()
        self._dir = tempfile.TemporaryDirectory()
        db = Path(self._dir.name) / "ea.db"
        migrate(db)
        self.clock = ManualClock()
        self.store = Store(db, clock=self.clock)
        self.ledger = Ledger(self.store)
        self.routines = Routines(self.store, Path(self._dir.name) / "agents")
        self.loop = RoutineLoop(self.routines, self.ledger, lambda: None)
        self.routine = self.routines.create(
            NewRoutine(
                owner="researcher",
                trigger=AtTrigger(at=self.clock.at(10)),
                job=RunJob(prompt="x", max_seconds=60),
            )
        )
        self.dispatched: list[str] = []  # run ids sent, in order
        self.fires = 0
        self.skips = 0

    def teardown(self) -> None:
        self.store.close()
        self._dir.cleanup()

    @rule()
    def fire_now(self) -> None:
        fired = self.loop.run_now(self.routines.require(self.routine.id))
        self.fires += fired
        self.skips += not fired

    @rule(seconds=st.integers(0, 120))
    def time_passes_and_the_schedule_fires(self, seconds: int) -> None:
        self.clock.advance(seconds)
        due = len(self.routines.due())
        before = len(self.ledger.tasks())
        self.loop.fire_due()
        made = len(self.ledger.tasks()) - before
        self.fires += made
        self.skips += due - made

    @rule()
    def dispatch(self) -> None:
        for task in self.ledger.startable():
            run = self.ledger.begin_run(task, "task")
            if run is not None:
                self.dispatched.append(run.id)

    @precondition(lambda self: self.ledger.tasks())
    @rule(pick=st.integers(0, 50), how=st.sampled_from(["done", "crash"]))
    def a_run_finishes(self, pick: int, how: str) -> None:
        live = [r for r in self.ledger.list_runs() if r.ended_at is None]
        if not live:
            return
        run = live[pick % len(live)]
        assert run.task_id is not None
        self.ledger.end_run(run.id, RunEnd("done" if how == "done" else "crashed"))
        task = self.ledger.require(run.task_id)
        if how == "done":
            self.ledger.done(task, "ok", [])
        else:
            self.ledger.fail(task.id, "crashed")

    @rule()
    def a_run_is_lost(self) -> None:
        self.clock.advance(redelivery_timeout(60))
        for run in self.ledger.stale_runs():
            assert run.task_id is not None
            self.ledger.end_run(run.id, RunEnd("lost"))
            self.ledger.fail(run.task_id, "the run never reported back")

    @invariant()
    def never_two_runs_going_for_the_routine(self) -> None:
        going = [
            t
            for t in self.ledger.tasks()
            if t.routine_id == self.routine.id and t.status in (OPEN, RUNNING)
        ]
        assert len(going) <= 1
        live_runs = [r for r in self.ledger.list_runs() if r.ended_at is None]
        assert len(live_runs) <= 1

    @invariant()
    def no_run_is_dispatched_twice(self) -> None:
        assert len(self.dispatched) == len(set(self.dispatched))
        per_task = [r.task_id for r in self.ledger.list_runs()]
        assert len(per_task) == len(set(per_task))  # a routine task never reruns

    @invariant()
    def every_fire_is_a_task_or_a_logged_skip(self) -> None:
        assert len(self.ledger.tasks()) == self.fires
        logged = len(self.routines.require(self.routine.id).skips)
        assert logged == min(self.skips, logged) and self.skips >= logged


TestRoutineOverlap = RoutineMachine.TestCase
TestRoutineOverlap.settings = settings(
    max_examples=60, stateful_step_count=30, deadline=None
)
