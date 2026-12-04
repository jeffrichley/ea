"""Routines firing: the loop, the clock, the ledger and a worker, with no daemon or HTTP.

The CLI tests in test_routines_cli.py cover the same routines through `ea`.
"""

import asyncio
import threading

import pytest
import sqlalchemy as sa
from alembic import command

from ea.launcher import FakeLauncher, TextDelta
from ea.ledger import BLOCKED, redelivery_timeout
from ea.routine_jobs import RunJob, ThreadOutput
from ea.routine_loop import RoutineLoop
from ea.routine_triggers import AtTrigger
from ea.routines import NewRoutine, Routines
from ea.store import ACTIVE, PAUSED, SPENT, Store, alembic_config, migrate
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

    restarted = RoutineLoop(
        Routines(bench.store, bench.routines.agents_root),
        bench.ledger,
        bench.workers.kick,
    )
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
        await asyncio.sleep(0)  # the loop's first pass runs, and it starts waiting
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


# --- control and overlap (#92) ----------------------------------------------------


async def test_run_now_fires_without_moving_the_next_scheduled_fire(make_bench):
    bench = make_bench()
    routine = add(bench, 3600)

    assert bench.loop.run_now(routine) is True

    assert len(bench.ledger.tasks()) == 1
    after = bench.routines.require(routine.id)
    assert (after.state, after.next_fire_at) == (ACTIVE, routine.next_fire_at)


async def test_a_paused_routine_never_fires_and_keeps_who_paused_it(make_bench):
    bench = make_bench()
    routine = add(bench, 60)

    bench.routines.pause(routine, by="assistant")
    bench.clock.advance(7200)

    assert bench.loop.fire_due() == 0
    paused = bench.routines.require(routine.id)
    assert paused.state == PAUSED
    assert "assistant" in paused.pause_reason


async def test_run_now_works_on_a_paused_routine(make_bench):
    bench = make_bench()
    routine = add(bench, 60)
    bench.routines.pause(routine, by="assistant")

    assert bench.loop.run_now(routine) is True
    assert bench.routines.require(routine.id).state == PAUSED


async def test_a_resumed_one_shot_missed_while_paused_still_fires(make_bench):
    bench = make_bench()
    routine = add(bench, 60)
    bench.routines.pause(routine, by="assistant")
    bench.clock.advance(7200)

    resumed = bench.routines.resume(bench.routines.require(routine.id))

    assert (resumed.state, resumed.pause_reason) == (ACTIVE, None)
    assert bench.loop.fire_due() == 1


async def test_a_fire_while_the_previous_run_is_going_is_skipped_and_logged(
    make_bench,
):
    bench = make_bench()
    routine = add(bench, 60)
    assert bench.loop.run_now(routine) is True  # its task stays open: still going

    bench.clock.advance(60)
    bench.loop.fire_due()

    assert len(bench.ledger.tasks()) == 1
    [skip] = bench.routines.require(routine.id).skips
    assert skip.at == bench.clock.at(0).isoformat()
    assert bench.routines.require(routine.id).state == SPENT  # the slot was still used


async def test_run_now_while_the_previous_run_is_going_is_skipped(make_bench):
    bench = make_bench()
    routine = add(bench, 3600)
    bench.loop.run_now(routine)

    assert bench.loop.run_now(routine) is False

    assert len(bench.ledger.tasks()) == 1
    assert len(bench.routines.require(routine.id).skips) == 1


async def test_a_new_run_is_allowed_once_the_previous_one_finished(make_bench):
    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    routine = add(bench, 3600)
    bench.loop.run_now(routine)
    task = bench.ledger.tasks()[0]
    bench.ledger.cancel(task)

    assert bench.loop.run_now(routine) is True
    assert len(bench.ledger.tasks()) == 2


async def test_a_routine_run_lost_past_the_timeout_is_not_sent_again(make_bench):
    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    routine = add(bench, 3600, max_seconds=60)
    bench.loop.run_now(routine)
    [task] = bench.ledger.tasks()
    run = bench.ledger.begin_run(task, "task")  # sent, then never reported back
    assert run is not None

    bench.clock.advance(redelivery_timeout(60) + 1)
    await settle(bench)

    assert bench.launcher.started == []
    assert [r.outcome for r in bench.ledger.list_runs(task.id)] == ["lost"]
    assert bench.ledger.require(task.id).status == BLOCKED
    # the lost run is over, so the routine may run again
    assert bench.loop.run_now(routine) is True


async def test_a_late_finish_from_a_lost_run_changes_nothing(make_bench):
    release = threading.Event()

    def hangs_then_crashes(_request):
        assert release.wait(10)
        raise RuntimeError("late")

    bench = make_bench(FakeLauncher(hangs_then_crashes))
    routine = add(bench, 3600, max_seconds=60)
    bench.loop.run_now(routine)
    [task] = bench.ledger.tasks()
    await bench.workers.dispatch()  # the run starts and hangs
    bench.clock.advance(redelivery_timeout(60) + 1)
    await bench.workers.dispatch()  # writes the run off as lost

    release.set()  # the session ends in a crash, late
    await bench.workers.drain()

    assert bench.ledger.require(task.id).block_reason == "the run never reported back"
    assert bench.ledger.list_notices() == []
