"""Worker runs: starting, caps, the runs row, failure routing and redelivery.

These drive the ledger and worker manager directly with a clock the test moves; the CLI
tests in test_ledger_cli.py cover the same behaviour through `ea`.
"""

import pytest

from ea.launcher import Hang, Result, TextDelta, Usage
from ea.ledger import (
    DEFAULT_MAX_SECONDS,
    DEFAULT_MAX_TURNS,
    NewTask,
    redelivery_timeout,
)

pytestmark = pytest.mark.anyio


def new(bench, name="report", assignee="researcher", **kw):
    thread = bench.store.create_thread("t", "assistant")
    kw.setdefault("thread_id", thread.id)
    return bench.ledger.create(
        NewTask(name=name, assignee=assignee, requester="assistant", **kw)
    )


def worker_does(bench_box, act, *events):
    """A script playing a worker that calls `act(ledger, task)` on its own task."""

    def script(request):
        ledger = bench_box["bench"].ledger
        act(ledger, ledger.resolve("report"))
        return list(events)

    return script


async def run_all(bench):
    await bench.workers.dispatch()
    await bench.workers.drain()


async def test_a_startable_task_starts_its_assignees_worker_at_once(make_bench):
    from ea.launcher import FakeLauncher

    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    task = new(bench)

    await run_all(bench)

    [request] = bench.launcher.started
    assert request.agent == "researcher"
    assert task.id in request.prompt
    assert [r.task_id for r in bench.ledger.list_runs()] == [task.id]


async def test_a_principal_task_starts_no_session(make_bench):
    bench = make_bench()
    new(bench, assignee="principal", due=bench.clock.at(3600))

    await run_all(bench)

    assert bench.launcher.started == []


async def test_a_task_waits_for_its_blocker_then_starts(make_bench):
    from ea.launcher import FakeLauncher

    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    first = new(bench, name="first", assignee="principal", due=bench.clock.at(60))
    new(bench, name="second", blocked_by=[first.id])

    await run_all(bench)
    assert bench.launcher.started == []

    bench.ledger.cancel(first)
    await run_all(bench)
    assert len(bench.launcher.started) == 1


async def test_a_stored_not_before_no_longer_holds_a_task_back(make_bench):
    from ea.launcher import FakeLauncher
    from ea.store import tasks_table

    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    task = new(bench)
    with bench.store.engine.begin() as conn:
        conn.execute(
            tasks_table.update().values(
                not_before=bench.clock.at(600).isoformat(),
                not_before_reason="from before it was removed",
            )
        )

    await run_all(bench)

    assert [r.task_id for r in bench.ledger.list_runs()] == [task.id]


async def test_caps_default_to_15_minutes_and_100_turns(make_bench):
    bench = make_bench()
    new(bench)

    await run_all(bench)

    caps = bench.launcher.started[0].caps
    assert (caps.max_turns, caps.max_seconds) == (100, 15 * 60)
    assert (DEFAULT_MAX_TURNS, DEFAULT_MAX_SECONDS) == (100, 15 * 60)


async def test_a_task_overrides_its_caps(make_bench):
    bench = make_bench()
    new(bench, max_turns=7, max_seconds=42)

    await run_all(bench)

    caps = bench.launcher.started[0].caps
    assert (caps.max_turns, caps.max_seconds) == (7, 42)


@pytest.mark.parametrize("seconds", [0.5, 1, 900, 3600])
def test_redelivery_always_waits_longer_than_the_cap(seconds):
    assert redelivery_timeout(seconds) > seconds


async def test_a_run_row_records_the_whole_run(make_bench):
    from ea.launcher import FakeLauncher

    box = {}

    def script(request):
        ledger = box["bench"].ledger
        ledger.done(ledger.resolve("report"), "ok", [])
        return [
            Result(
                "sess-9",
                usage=Usage(input_tokens=11, output_tokens=5),
                cost_usd=0.25,
                turns=3,
                model="haiku",
                transcript="/t/sess-9.jsonl",
            )
        ]

    bench = box["bench"] = make_bench(FakeLauncher(script))
    task = new(bench)

    await run_all(bench)

    [run] = bench.ledger.list_runs(task.id)
    assert (run.agent, run.kind, run.trigger) == ("researcher", "worker", "task")
    assert (run.model, run.turns, run.cost_usd) == ("haiku", 3, 0.25)
    assert (run.input_tokens, run.output_tokens) == (11, 5)
    assert (run.session_id, run.transcript) == ("sess-9", "/t/sess-9.jsonl")
    assert run.outcome == "done"
    assert run.started_at and run.ended_at


async def test_a_worker_that_finishes_its_task_ends_the_run_done(make_bench):
    from ea.launcher import FakeLauncher

    box = {}
    bench = box["bench"] = make_bench(
        FakeLauncher(worker_does(box, lambda ledger, t: ledger.done(t, "all done", [])))
    )
    task = new(bench)

    await run_all(bench)

    assert bench.ledger.require(task.id).status == "done"
    assert bench.ledger.list_runs(task.id)[0].outcome == "done"
    assert bench.ledger.list_notices() == []


async def test_a_worker_that_blocks_its_task_tells_the_requester(make_bench):
    from ea.launcher import FakeLauncher

    box = {}
    bench = box["bench"] = make_bench(
        FakeLauncher(
            worker_does(box, lambda ledger, t: ledger.block(t, "need the file"))
        )
    )
    task = new(bench)

    await run_all(bench)

    assert bench.ledger.require(task.id).status == "blocked"
    assert bench.ledger.list_runs(task.id)[0].outcome == "blocked"
    [notice] = bench.ledger.list_notices("assistant")
    assert notice.task_id == task.id


@pytest.mark.parametrize(
    ("script", "outcome"),
    [
        (lambda r: [Result("s", is_error=True)], "error"),
        (lambda r: [Result("s", is_error=True, cap="turns", turns=100)], "cap_turns"),
        (lambda r: [Result("s", turns=101)], "cap_turns"),
        (lambda r: [Hang()], "cap_time"),
        (lambda r: [TextDelta("chatter")], "unfinished"),
    ],
)
async def test_a_bad_run_is_recorded_and_routed_to_the_assistant(
    make_bench, script, outcome
):
    from ea.launcher import FakeLauncher

    bench = make_bench(FakeLauncher(script))
    task = new(bench, max_seconds=0.05)

    await run_all(bench)

    [run] = bench.ledger.list_runs(task.id)
    assert run.outcome == outcome
    assert bench.ledger.require(task.id).status == "blocked"
    [notice] = bench.ledger.list_notices("assistant")
    assert (notice.task_id, notice.run_id) == (task.id, run.id)
    [event] = [b for t, b in bench.thread_events if t == "event"]
    assert event["run"] == run.id


async def test_a_crash_is_recorded_and_routed(make_bench):
    from ea.launcher import FakeLauncher

    def script(request):
        raise RuntimeError("boom")

    bench = make_bench(FakeLauncher(script))
    task = new(bench)

    await run_all(bench)

    [run] = bench.ledger.list_runs(task.id)
    assert run.outcome == "crashed" and "boom" in run.error_gist
    assert len(bench.ledger.list_notices("assistant")) == 1


async def test_the_daemon_marks_a_failure_urgent_only_when_the_task_is_due_soon(
    make_bench,
):
    from ea.launcher import FakeLauncher

    bench = make_bench(FakeLauncher(lambda r: [Result("s", is_error=True)]))
    soon = new(bench, name="soon", due=bench.clock.at(3600))
    later = new(bench, name="later", due=bench.clock.at(10 * 86400))

    await run_all(bench)

    urgent = {n.task_id: n.urgent for n in bench.ledger.list_notices()}
    assert urgent == {soon.id: True, later.id: False}


async def test_a_run_unfinished_past_the_redelivery_timeout_is_sent_again(make_bench):
    bench = make_bench()
    task = new(bench, max_seconds=60)
    run = bench.ledger.begin_run(bench.ledger.require(task.id), "task")  # sent, lost
    assert run is not None

    bench.clock.advance(60)
    await run_all(bench)
    assert len(bench.launcher.started) == 0  # past the cap, not yet the timeout

    bench.clock.advance(redelivery_timeout(60))
    await run_all(bench)

    assert len(bench.launcher.started) == 1
    first, second = bench.ledger.list_runs(task.id)
    assert (first.outcome, second.trigger) == ("lost", "redelivery")


async def test_a_run_is_never_sent_twice_when_dispatch_runs_again(make_bench):
    from ea.launcher import FakeLauncher

    bench = make_bench(FakeLauncher(lambda r: [TextDelta("x")]))
    new(bench)

    await bench.workers.dispatch()
    await bench.workers.dispatch()
    await bench.workers.drain()

    assert len(bench.launcher.started) == 1
