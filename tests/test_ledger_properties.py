"""Property tests of the ledger: random sequences of operations, invariants after each.

Time is a `ManualClock`, so every run is deterministic for a given Hypothesis seed.
"""

import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
)

from ea.ledger import CLOSED, PRINCIPAL, Ledger, NewTask, RunEnd
from ea.store import Store, migrate
from helpers import ManualClock

AGENTS = ["assistant", "researcher", PRINCIPAL]


class LedgerMachine(RuleBasedStateMachine):
    """Drives the ledger the way the daemon and its sessions do."""

    def __init__(self) -> None:
        super().__init__()
        self._dir = tempfile.TemporaryDirectory()
        db = Path(self._dir.name) / "ea.db"
        migrate(db)
        self.clock = ManualClock()
        self.store = Store(db, clock=self.clock)
        self.ledger = Ledger(self.store)
        self.ids: list[str] = []
        self.sent: list[str] = []  # run ids handed out, in order
        self.closed: dict[str, str] = {}  # task id -> status it closed with

    def teardown(self) -> None:
        self.store.close()
        self._dir.cleanup()

    def _try(self, call):
        try:
            return call()
        except HTTPException:
            return None

    @rule(
        assignee=st.sampled_from(AGENTS),
        delay=st.one_of(st.none(), st.integers(1, 3600)),
        blockers=st.lists(st.integers(0, 50), max_size=2),
    )
    def create(self, assignee, delay, blockers):
        known = [self.ids[i % len(self.ids)] for i in blockers] if self.ids else []
        task = self._try(
            lambda: self.ledger.create(
                NewTask(
                    name=f"t{len(self.ids)}",
                    assignee=assignee,
                    requester="assistant",
                    due=self.clock.at(86400) if assignee == PRINCIPAL else None,
                    not_before=self.clock.at(delay) if delay else None,
                    not_before_reason="later" if delay else None,
                    blocked_by=list(dict.fromkeys(known)),
                )
            )
        )
        assert task is not None
        self.ids.append(task.id)

    @precondition(lambda self: self.ids)
    @rule(a=st.integers(0, 50), b=st.integers(0, 50))
    def depend(self, a, b):
        self._try(
            lambda: self.ledger.add_blocker(
                self.ids[a % len(self.ids)], self.ids[b % len(self.ids)]
            )
        )

    @precondition(lambda self: self.ids)
    @rule(i=st.integers(0, 50), how=st.sampled_from(["done", "cancel", "block"]))
    def close_or_block(self, i, how):
        task = self.ledger.require(self.ids[i % len(self.ids)])
        if how == "done":
            self._try(lambda: self.ledger.done(task, "ok", []))
        elif how == "cancel":
            self._try(lambda: self.ledger.cancel(task))
        else:
            self._try(lambda: self.ledger.block(task, "why"))

    @precondition(lambda self: self.ids)
    @rule(i=st.integers(0, 50), to=st.sampled_from(AGENTS))
    def assign(self, i, to):
        task = self.ledger.require(self.ids[i % len(self.ids)])
        self._try(lambda: self.ledger.assign(task, to, self.clock.at(86400)))

    @rule(seconds=st.integers(0, 4000))
    def tick(self, seconds):
        self.clock.advance(seconds)

    @rule()
    def dispatch(self):
        for task in self.ledger.startable():
            run = self.ledger.begin_run(task, "task")
            assert run is not None, "a startable task could not be claimed"
            self.sent.append(run.id)

    @precondition(lambda self: self.sent)
    @rule(i=st.integers(0, 500), outcome=st.sampled_from(["done", "error", "lost"]))
    def a_run_ends(self, i, outcome):
        run = self.ledger.require_run(self.sent[i % len(self.sent)])
        if self.ledger.end_run(run.id, RunEnd(outcome)) and run.task_id:
            if outcome == "lost":
                self.ledger.reopen_after_lost_run(run.task_id)
            else:
                self._try(lambda: self.ledger.fail(run.task_id, "ended"))

    @invariant()
    def no_startable_task_has_an_open_blocker(self):
        now: datetime = self.clock.now
        for task in self.ledger.startable():
            assert not self.ledger.open_blockers(task.id)
            assert task.status == "open" and task.assignee != PRINCIPAL
            assert (
                task.not_before is None
                or datetime.fromisoformat(task.not_before) <= now
            )

    @invariant()
    def no_task_is_lost(self):
        every = {t.id: t for t in self.ledger.tasks()}
        assert set(every) == set(self.ids)
        startable = {t.id for t in self.ledger.startable()}
        live = {r.task_id for r in self.ledger.list_runs() if r.ended_at is None}
        now = self.clock.now
        for task in every.values():
            if task.status == "running":
                assert task.id in live, "a running task with no run going"
            ready = (
                task.status == "open"
                and task.assignee != PRINCIPAL
                and not self.ledger.open_blockers(task.id)
                and (
                    task.not_before is None
                    or datetime.fromisoformat(task.not_before) <= now
                )
                and task.id not in live
            )
            assert ready == (task.id in startable), "a ready task is not startable"

    @invariant()
    def a_run_is_never_sent_twice(self):
        assert len(self.sent) == len(set(self.sent))
        live = [r.task_id for r in self.ledger.list_runs() if r.ended_at is None]
        assert len(live) == len(set(live)), "two runs going for one task"
        for run in self.ledger.list_runs():
            assert run.id in self.sent

    @invariant()
    def closed_tasks_stay_closed(self):
        for task in self.ledger.tasks():
            if task.status in CLOSED:
                assert self.closed.setdefault(task.id, task.status) == task.status
            else:
                assert task.id not in self.closed

    @invariant()
    def the_blocked_by_graph_has_no_cycle(self):
        tasks = {t.id: t.blocked_by for t in self.ledger.tasks()}
        state: dict[str, int] = {}

        def visit(node: str) -> None:
            assert state.get(node) != 1, "a cycle in blocked-by edges"
            if state.get(node) == 2:
                return
            state[node] = 1
            for nxt in tasks[node]:
                visit(nxt)
            state[node] = 2

        for node in tasks:
            visit(node)


LedgerMachine.TestCase.settings = settings(
    max_examples=40, stateful_step_count=25, deadline=None
)
TestLedgerProperties = LedgerMachine.TestCase
