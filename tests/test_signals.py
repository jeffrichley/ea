"""Signals and on-signal routines: the ledger, the posted items, the loop and a worker.

No daemon or HTTP; the CLI side is in test_routines_cli.py.
"""

import json
import stat

import pytest
from fastapi import HTTPException

from ea.launcher import FakeLauncher, TextDelta
from ea.ledger import NewTask
from ea.routine_jobs import RunJob
from ea.routine_triggers import OnSignal
from ea.routines import NewRoutine
from ea.signals import GATHER_SECONDS
from ea.store import ACTIVE

pytestmark = pytest.mark.anyio


def on(bench, signal, filter=None, owner="researcher", prompt="react"):  # noqa: A002
    thread = bench.store.create_thread("t", "assistant")
    return bench.routines.create(
        NewRoutine(
            owner=owner,
            trigger=OnSignal(on=signal, filter=filter or {}),
            job=RunJob(prompt=prompt),
            thread_id=thread.id,
        )
    )


def make_task(bench, name="write the report", assignee="writer", **kw):
    return bench.ledger.create(
        NewTask(name=name, assignee=assignee, requester="assistant", **kw)
    )


def fire(bench):
    """Move past the gathering window and fire what is due."""
    bench.clock.advance(GATHER_SECONDS)
    return bench.loop.fire_due()


def reactions(bench, routine):
    return [t for t in bench.ledger.tasks() if t.routine_id == routine.id]


async def test_a_routine_fires_on_a_ledger_signal_and_gets_it(make_bench):
    bench = make_bench()
    routine = on(bench, "task.created")

    make_task(bench)
    assert bench.loop.fire_due() == 0  # gathering
    assert fire(bench) == 1

    [reaction] = reactions(bench, routine)
    assert "task.created" in reaction.brief
    assert "write the report" in reaction.brief
    assert bench.routines.require(routine.id).state == ACTIVE  # still listening


@pytest.mark.parametrize(
    ("signal", "cause"),
    [
        ("task.assigned", lambda b, t: b.ledger.assign(t, "researcher", None)),
        ("task.done", lambda b, t: b.ledger.done(t, "ok", [])),
        ("task.blocked", lambda b, t: b.ledger.block(t, "stuck")),
    ],
)
async def test_each_ledger_change_is_a_signal(make_bench, signal, cause):
    bench = make_bench()
    task = make_task(bench)
    routine = on(bench, signal)

    cause(bench, task)
    fire(bench)

    [reaction] = reactions(bench, routine)
    assert signal in reaction.brief


async def test_a_task_that_goes_overdue_is_a_signal_once(make_bench):
    bench = make_bench()
    task = make_task(bench, due=bench.clock.at(3600))
    routine = on(bench, "task.overdue")

    bench.clock.advance(3599)
    bench.loop.fire_due()
    bench.clock.advance(2)
    bench.loop.fire_due()  # sees it overdue
    fire(bench)
    bench.clock.advance(7200)
    bench.loop.fire_due()
    fire(bench)

    [reaction] = reactions(bench, routine)
    assert task.name in reaction.brief


async def test_a_task_that_is_done_is_never_overdue(make_bench):
    bench = make_bench()
    task = make_task(bench, due=bench.clock.at(60))
    bench.ledger.done(task, "ok", [])
    on(bench, "task.overdue")

    bench.clock.advance(120)
    bench.loop.fire_due()

    assert bench.ledger.signals.list_all("task.overdue") == []


async def test_a_posted_item_is_a_signal_by_its_type(make_bench):
    bench = make_bench()
    thread = bench.store.create_thread("talk", "assistant")
    routine = on(bench, "item.message")
    other = on(bench, "item.progress")

    bench.ledger.signals.item_posted(
        bench.store.add_item(thread.id, "message", "hello there", {}, "principal")
    )
    fire(bench)

    assert len(reactions(bench, routine)) == 1
    assert reactions(bench, other) == []


async def test_a_filter_limits_which_signals_fire_the_routine(make_bench):
    bench = make_bench()
    routine = on(
        bench, "task.created", {"assignee": "writer", "requester": "assistant"}
    )

    make_task(bench, "for someone else", assignee="editor")
    fire(bench)
    assert reactions(bench, routine) == []

    make_task(bench, "for the writer", assignee="writer")
    fire(bench)
    [reaction] = reactions(bench, routine)
    assert "for the writer" in reaction.brief
    assert "someone else" not in reaction.brief


async def test_a_filter_on_a_field_the_signal_lacks_is_refused(make_bench):
    bench = make_bench()
    with pytest.raises(HTTPException) as refused:
        on(bench, "item.message", {"assignee": "x"})
    assert refused.value.status_code == 422


async def test_an_unknown_signal_is_refused(make_bench):
    bench = make_bench()
    with pytest.raises(HTTPException) as refused:
        on(bench, "weather.changed")
    assert refused.value.status_code == 422


async def test_signals_within_a_minute_are_one_run_that_gets_them_all(make_bench):
    bench = make_bench()
    routine = on(bench, "task.created")

    make_task(bench, "first")
    bench.clock.advance(30)
    make_task(bench, "second")
    bench.clock.advance(29)
    assert bench.loop.fire_due() == 0  # 59 s after the first
    bench.clock.advance(1)
    assert bench.loop.fire_due() == 1

    [reaction] = reactions(bench, routine)
    assert "first" in reaction.brief
    assert "second" in reaction.brief


async def test_a_signal_after_the_window_starts_a_new_run(make_bench):
    bench = make_bench()
    routine = on(bench, "task.created")

    make_task(bench, "first")
    fire(bench)
    [earlier] = reactions(bench, routine)
    bench.ledger.done(earlier, "ok", [])
    make_task(bench, "second")
    fire(bench)

    first, second = reactions(bench, routine)
    assert "second" not in first.brief
    assert "first" not in second.brief


async def test_a_routine_never_fires_on_signals_from_its_own_runs(make_bench):
    bench = make_bench()
    routine = on(bench, "task.created")

    make_task(bench)
    fire(bench)  # its run's task was created, which is a signal of its own making
    bench.clock.advance(3600)

    assert bench.loop.fire_due() == 0
    assert len(reactions(bench, routine)) == 1


async def test_a_routine_does_not_fire_on_what_its_runs_session_does(make_bench):
    bench = make_bench()
    routine = on(bench, "task.created")
    make_task(bench)
    fire(bench)
    [run_task] = reactions(bench, routine)

    with bench.ledger.signals.acting(run_task.id):
        make_task(bench, "made by the run")
    bench.clock.advance(3600)

    assert bench.loop.fire_due() == 0


async def test_another_routine_still_fires_on_signals_a_routines_run_causes(make_bench):
    bench = make_bench()
    first = on(bench, "task.created", {"name": "start"}, prompt="first")
    second = on(
        bench,
        "task.created",
        {"assignee": "researcher"},
        owner="editor",
        prompt="second",
    )

    make_task(bench, "start")
    fire(bench)  # first runs, as a task for its owner, the researcher
    fire(bench)

    assert len(reactions(bench, first)) == 1
    [reaction] = reactions(bench, second)
    assert "first" in reaction.brief


async def test_a_chain_of_signals_stops_at_the_depth_cap_with_a_card(make_bench):
    bench = make_bench()
    first = on(bench, "task.created", {"name": "start"}, prompt="one")
    second = on(bench, "task.created", {"name": "from the first run"}, prompt="two")
    third = on(bench, "task.created", {"name": "from the second run"}, prompt="three")
    fourth = on(bench, "task.created", {"name": "from the third run"}, prompt="four")

    make_task(bench, "start")  # depth 1
    fire(bench)
    [run1] = reactions(bench, first)
    assert run1.signal_depth == 1
    with bench.ledger.signals.acting(run1.id):
        make_task(bench, "from the first run", assignee="researcher")  # depth 2
    fire(bench)
    [run2] = reactions(bench, second)
    assert run2.signal_depth == 2
    with bench.ledger.signals.acting(run2.id):
        make_task(bench, "from the second run", assignee="editor")  # depth 3
    fire(bench)
    [run3] = reactions(bench, third)
    assert run3.signal_depth == 3

    with bench.ledger.signals.acting(run3.id):
        make_task(bench, "from the third run", assignee="proofer")  # depth 4
    fire(bench)

    assert reactions(bench, fourth) == []
    [card] = bench.ledger.home_notices()
    assert card.routine_id == fourth.id


async def test_a_task_a_run_makes_carries_its_routine_and_depth_on(make_bench):
    bench = make_bench()
    routine = on(bench, "task.created", {"assignee": "writer"})
    make_task(bench)
    fire(bench)
    [run] = reactions(bench, routine)

    with bench.ledger.signals.acting(run.id):
        child = make_task(bench, "follow-up", assignee="editor")
    with bench.ledger.signals.acting(child.id):
        make_task(bench, "again", assignee="writer")
    bench.clock.advance(3600)

    assert (child.signal_depth, child.cause_routine_id) == (
        run.signal_depth,
        routine.id,
    )
    assert (
        bench.ledger.signals.list_all("task.created")[-1].depth == run.signal_depth + 1
    )
    assert bench.loop.fire_due() == 0  # the routine's own chain, not a new cause


async def test_the_depth_cap_is_one_setting(make_bench):
    bench = make_bench()
    routine = on(bench, "task.created", {"assignee": "proofer"})
    bench.store.set_setting("depth_cap", "1")
    task = make_task(bench, "deep", assignee="editor")
    with bench.ledger.signals.acting(task.id):  # not a routine run: depth 1
        make_task(bench, "shallow", assignee="proofer")
    fire(bench)
    assert len(reactions(bench, routine)) == 1

    other = make_task(bench, "d", assignee="editor")
    bench.store.set_setting("depth_cap", "0")
    with bench.ledger.signals.acting(other.id):
        make_task(bench, "too deep", assignee="proofer")
    fire(bench)
    assert len(reactions(bench, routine)) == 1


async def test_the_run_a_signal_wakes_is_done_by_a_worker(make_bench):
    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    on(bench, "task.created", prompt="look at the new task")

    make_task(bench)
    fire(bench)
    await bench.workers.dispatch()
    await bench.workers.drain()

    [request] = [r for r in bench.launcher.started if r.agent == "researcher"]
    assert "look at the new task" in request.prompt
    assert "write the report" in request.prompt


async def test_gathering_does_not_fire_a_routine_nobody_matched(make_bench):
    bench = make_bench()
    routine = on(bench, "task.done")
    make_task(bench)
    bench.clock.advance(3600)

    assert bench.loop.fire_due() == 0
    assert bench.routines.require(routine.id).next_fire_at is None


async def test_a_signal_wakes_the_loop(make_bench):
    bench = make_bench()
    woken = []
    bench.ledger.signals.on_match = lambda: woken.append(1)
    on(bench, "task.created")

    make_task(bench)

    assert woken


async def test_signals_that_come_while_a_run_is_going_wait_for_it_to_end(make_bench):
    bench = make_bench()
    routine = on(bench, "task.created")
    make_task(bench, "first")
    fire(bench)
    [going] = reactions(bench, routine)

    make_task(bench, "second")
    fire(bench)  # the last run is still going: skipped, not lost
    assert len(reactions(bench, routine)) == 1

    bench.ledger.done(going, "ok", [])
    fire(bench)

    _, later = reactions(bench, routine)
    assert "second" in later.brief


def checked(bench, tmp_path, verdict):
    """An on-signal routine whose check prints `verdict`."""
    home = tmp_path / "agents" / "researcher" / "scripts"
    home.mkdir(parents=True, exist_ok=True)
    path = home / "check.sh"
    path.write_text(f"#!/bin/sh\necho '{json.dumps(verdict)}'\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=OnSignal(on="task.created"),
            job=RunJob(prompt="react"),
            check_script="scripts/check.sh",
        )
    )


async def test_a_check_that_says_fire_runs_the_job_with_the_gathered_signals(
    make_bench, tmp_path
):
    bench = make_bench()
    routine = checked(bench, tmp_path, {"fire": True, "note": "worth a look"})

    make_task(bench)
    bench.clock.advance(GATHER_SECONDS)
    bench.loop.fire_due()
    bench.loop.settle()

    [reaction] = reactions(bench, routine)
    assert "write the report" in reaction.brief
    assert "worth a look" in reaction.brief


async def test_a_quiet_check_drops_the_signals_it_was_asked_about(make_bench, tmp_path):
    bench = make_bench()
    routine = checked(bench, tmp_path, {"fire": False})

    make_task(bench)
    bench.clock.advance(GATHER_SECONDS)
    bench.loop.fire_due()
    bench.loop.settle()
    bench.clock.advance(3600)
    bench.loop.fire_due()

    assert reactions(bench, routine) == []
    assert bench.ledger.signals.take(routine.id) == ([], [])
