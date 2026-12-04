"""Routines firing: the loop, the clock, the ledger and a worker, with no daemon or HTTP.

The CLI tests in test_routines_cli.py cover the same routines through `ea`.
"""

import asyncio

import pytest
import sqlalchemy as sa
from alembic import command

from ea.launcher import FakeLauncher, TextDelta
from ea.routine_loop import RoutineLoop
from ea.routines import (
    ACTIVE,
    SPENT,
    AtTrigger,
    NewRoutine,
    Routines,
    RunJob,
    ThreadOutput,
)
from ea.store import Store, alembic_config, migrate
from helpers import ManualClock, until

pytestmark = pytest.mark.anyio


def add(bench, seconds, prompt="check the boiler", owner="researcher", **job):
    thread = bench.store.create_thread("t", "assistant")
    return bench.routines.create(
        NewRoutine(
            owner=owner,
            trigger=AtTrigger(at=bench.clock.at(seconds)),
            job=RunJob(prompt=prompt, **job),
            thread_id=thread.id,
            output=ThreadOutput(thread_id=thread.id),
        )
    )


async def settle(bench):
    await bench.workers.dispatch()
    await bench.workers.drain()


async def test_a_routine_fires_when_the_clock_reaches_its_time_and_not_before(
    make_bench,
):
    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    add(bench, 3600)

    bench.clock.advance(3599)
    assert bench.loop.fire_due() == 0
    assert bench.ledger.tasks() == []

    bench.clock.advance(1)
    assert bench.loop.fire_due() == 1
    assert len(bench.ledger.tasks()) == 1


async def test_a_run_job_puts_a_task_for_the_owner_in_the_routines_thread(make_bench):
    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    routine = add(bench, 60, max_turns=7)

    bench.clock.advance(60)
    bench.loop.fire_due()

    [task] = bench.ledger.tasks()
    assert (task.assignee, task.requester) == ("researcher", "researcher")
    assert task.routine_id == routine.id
    assert task.thread_id == routine.thread_id
    assert task.brief == "check the boiler"
    assert task.max_turns == 7


async def test_the_task_a_routine_makes_is_run_by_a_worker_session(make_bench):
    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    add(bench, 60)

    bench.clock.advance(60)
    bench.loop.fire_due()
    await settle(bench)

    [request] = bench.launcher.started
    assert request.agent == "researcher"
    assert "check the boiler" in request.prompt
    assert [r.agent for r in bench.ledger.list_runs()] == ["researcher"]


async def test_a_one_shot_routine_is_spent_after_it_fires_and_fires_once(make_bench):
    bench = make_bench()
    routine = add(bench, 60)
    assert bench.routines.require(routine.id).state == ACTIVE

    bench.clock.advance(60)
    bench.loop.fire_due()
    bench.clock.advance(3600)
    assert bench.loop.fire_due() == 0

    spent = bench.routines.require(routine.id)
    assert (spent.state, spent.next_fire_at) == (SPENT, None)
    assert len(bench.ledger.tasks()) == 1


async def test_a_routine_set_for_a_past_time_fires_at_once(make_bench):
    bench = make_bench()
    add(bench, -3600)

    assert bench.loop.fire_due() == 1


async def test_a_restart_picks_up_where_it_left_off(make_bench):
    bench = make_bench()
    fired = add(bench, 60)
    pending = add(bench, 7200)
    bench.clock.advance(60)
    bench.loop.fire_due()

    restarted = RoutineLoop(Routines(bench.store), bench.ledger, bench.workers.kick)
    assert restarted.fire_due() == 0  # the fired one is not fired again
    bench.clock.advance(7200)
    assert restarted.fire_due() == 1

    assert {t.routine_id for t in bench.ledger.tasks()} == {fired.id, pending.id}


async def test_the_loop_sleeps_to_the_earliest_fire_time(make_bench):
    bench = make_bench()
    add(bench, 600)
    add(bench, 90)

    assert bench.loop.sleep_for() == 60  # capped, so a jumped clock is noticed
    bench.clock.advance(50)
    assert bench.loop.sleep_for() == 40


async def test_adding_a_routine_wakes_the_sleeping_loop(make_bench):
    bench = make_bench()
    add(bench, 100000)  # the loop goes to sleep on this one
    running = asyncio.create_task(bench.loop.run_forever())
    try:
        await asyncio.sleep(0.05)
        bench.clock.advance(10)
        add(bench, 5)  # sooner than anything the loop was waiting for
        bench.clock.advance(5)
        bench.loop.wake()

        await until(lambda: len(bench.ledger.tasks()) == 1)
    finally:
        running.cancel()


async def test_removing_a_routine_keeps_the_tasks_it_made(make_bench):
    bench = make_bench()
    routine = add(bench, 60)
    bench.clock.advance(60)
    bench.loop.fire_due()

    bench.routines.remove(routine)

    [task] = bench.ledger.tasks()
    assert task.routine_id is None
    assert bench.routines.get(routine.id) is None


async def test_a_removed_routine_does_not_fire(make_bench):
    bench = make_bench()
    routine = add(bench, 60)

    bench.routines.remove(routine)
    bench.clock.advance(60)

    assert bench.loop.fire_due() == 0


def test_upgrading_a_store_with_tasks_keeps_them(tmp_path):
    """The routines migration, run over a store at the previous revision with data."""
    db = tmp_path / "old.db"
    command.upgrade(alembic_config(db), "0008")
    engine = sa.create_engine(f"sqlite:///{db}")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO tasks (id, name, kind, assignee, requester, status, brief,"
                " result_refs, created_at, updated_at) VALUES ('t1', 'old', 'task',"
                " 'assistant', 'assistant', 'open', '', '[]', 'x', 'x')"
            )
        )
    engine.dispose()

    migrate(db)

    store = Store(db, clock=ManualClock())
    with store.engine.connect() as conn:
        row = conn.execute(sa.text("SELECT name, routine_id FROM tasks")).one()
    store.close()
    assert tuple(row) == ("old", None)
