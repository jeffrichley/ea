"""Routine output: where a run's result lands, and what is recorded about delivery.

Bench tests drive the loop, a worker and the delivery with a clock the test moves; the
CLI tests at the end cover `--output` and `ea routine show` through a real daemon.
"""

import json

import pytest
import sqlalchemy as sa

from ea import exitcodes
from ea.launcher import FakeLauncher, TextDelta
from ea.ledger import DONE
from ea.routine_jobs import NewThreadOutput, NoOutput, RunJob, ThreadOutput
from ea.routine_triggers import AtTrigger
from ea.routines import NewRoutine
from ea.store import items_table, threads_table
from helpers import ManualClock, wait_for

pytestmark = pytest.mark.anyio


def make_reporting_bench(make_bench, gist, quiet=False):
    """A bench whose workers finish their task with `gist`, `--quiet` or not."""
    box = {}

    def script(_request):
        ledger = box["bench"].ledger
        [task] = [t for t in ledger.tasks() if t.status == "running"]
        ledger.done(task, gist, [], quiet=quiet)
        return [TextDelta("x")]

    box["bench"] = make_bench(FakeLauncher(script))
    return box["bench"]


def add(bench, output, owner="researcher"):
    return bench.routines.create(
        NewRoutine(
            owner=owner,
            trigger=AtTrigger(at=bench.clock.at(60)),
            job=RunJob(prompt="check the boiler"),
            name="Boiler watch",
            output=output,
        )
    )


async def fire(bench):
    bench.clock.advance(60)
    bench.loop.fire_due()
    await bench.workers.dispatch()
    await bench.workers.drain()


def messages(bench, thread_id):
    return [i for i in bench.store.list_items(thread_id) if i.type == "message"]


def standing(bench):
    thread = bench.store.create_thread("Boiler", "assistant")
    return thread, add(bench, ThreadOutput(thread_id=thread.id, title="Boiler"))


async def test_a_result_lands_as_an_item_in_the_standing_thread(make_bench):
    bench = make_reporting_bench(make_bench, "boiler at 1.2 bar")
    thread, _ = standing(bench)

    await fire(bench)

    [item] = messages(bench, thread.id)
    assert (item.gist, item.author) == ("boiler at 1.2 bar", "researcher")


async def test_a_new_thread_output_opens_a_thread_titled_for_the_routine(make_bench):
    bench = make_reporting_bench(make_bench, "boiler at 1.2 bar")
    add(bench, NewThreadOutput())

    await fire(bench)

    [thread] = bench.store.list_threads()
    assert (thread.title, thread.holder) == ("Boiler watch", "researcher")
    assert [i.gist for i in messages(bench, thread.id)] == ["boiler at 1.2 bar"]


async def test_a_quiet_run_posts_nothing_and_opens_no_thread(make_bench):
    bench = make_reporting_bench(make_bench, "all calm", quiet=True)
    thread, _ = standing(bench)
    add(bench, NewThreadOutput())

    await fire(bench)

    assert messages(bench, thread.id) == []
    assert [t.id for t in bench.store.list_threads()] == [thread.id]


async def test_a_gist_that_says_nothing_to_report_is_still_posted(make_bench):
    bench = make_reporting_bench(make_bench, "nothing to report")
    thread, _ = standing(bench)

    await fire(bench)

    assert [i.gist for i in messages(bench, thread.id)] == ["nothing to report"]


async def test_a_none_output_posts_nothing(make_bench):
    bench = make_reporting_bench(make_bench, "boiler at 1.2 bar")
    add(bench, NoOutput())

    await fire(bench)

    assert bench.store.list_threads() == []


async def test_a_missing_standing_thread_is_recreated_with_its_title_and_an_event(
    make_bench,
):
    bench = make_reporting_bench(make_bench, "boiler at 1.2 bar")
    thread, routine = standing(bench)
    with bench.store.engine.begin() as conn:
        conn.execute(sa.delete(items_table))
        conn.execute(sa.delete(threads_table))

    await fire(bench)

    [again] = bench.store.list_threads()
    assert again.title == "Boiler"
    assert again.id != thread.id
    kinds = [i.body.get("kind") for i in bench.store.list_items(again.id)]
    assert kinds == ["thread_recreated", None]
    assert bench.routines.require(routine.id).output.thread_id == again.id  # type: ignore[union-attr]


async def test_a_delivered_run_is_recorded_as_ran_and_delivered(make_bench):
    bench = make_reporting_bench(make_bench, "boiler at 1.2 bar")
    standing(bench)

    await fire(bench)

    [run] = bench.ledger.list_runs()
    assert (run.outcome, run.delivery) == (DONE, "delivered")


async def test_a_quiet_or_unrouted_run_is_recorded_as_such(make_bench):
    quiet = make_reporting_bench(make_bench, "all calm", quiet=True)
    standing(quiet)
    await fire(quiet)
    unrouted = make_reporting_bench(make_bench, "something")
    add(unrouted, NoOutput())
    await fire(unrouted)

    assert [r.delivery for r in quiet.ledger.list_runs()] == ["quiet"]
    assert [r.delivery for r in unrouted.ledger.list_runs()] == ["none"]


async def test_a_run_whose_output_failed_to_land_is_ran_but_not_delivered(
    make_bench, monkeypatch
):
    bench = make_reporting_bench(make_bench, "boiler at 1.2 bar")
    standing(bench)

    def broken(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(bench.store, "add_item", broken)
    await fire(bench)

    [run] = bench.ledger.list_runs()
    assert (run.outcome, run.delivery) == (DONE, "error")
    assert "disk full" in (run.delivery_error or "")


async def test_a_routines_runs_are_listed_with_their_delivery(make_bench):
    bench = make_reporting_bench(make_bench, "boiler at 1.2 bar")
    _, routine = standing(bench)

    await fire(bench)

    assert [r.delivery for r in bench.ledger.routine_runs(routine.id)] == ["delivered"]


# --- through the CLI -------------------------------------------------------------


@pytest.fixture
def assistant(daemon, agent_cli):
    """`ea` run as the Assistant, inside a thread it holds; also `.thread`."""
    thread = daemon.store.create_thread("a topic", "assistant")
    run = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    run.thread = thread
    return run


def cli_add(ea, *args):
    result = ea(
        "routine", "add", "--json", "--at", "2030-01-02T09:00Z", "--prompt", "x", *args
    )
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_the_default_output_is_the_thread_the_routine_was_set_up_from(assistant):
    routine = cli_add(assistant)

    assert routine["output"]["type"] == "thread"
    assert routine["output"]["thread_id"] == assistant.thread.id
    assert routine["output"]["title"] == "a topic"


def test_output_new_and_none_are_accepted(assistant):
    assert cli_add(assistant, "--output", "new")["output"] == {"type": "new"}
    assert cli_add(assistant, "--output", "none")["output"] == {"type": "none"}


def test_output_thread_names_a_standing_thread(daemon, assistant):
    other = daemon.store.create_thread("Boiler", "assistant")

    routine = cli_add(assistant, "--output", f"thread {other.id}")

    assert routine["output"]["thread_id"] == other.id


def test_an_output_that_is_not_one_is_refused_as_usage(daemon, assistant):
    bad = ("--output", "sideways"), ("--output", "thread nosuchthread")
    for args in bad:
        result = assistant(
            "routine", "add", "--at", "2030-01-02T09:00Z", "--prompt", "x", *args
        )
        assert result.exit_code == exitcodes.USAGE


def test_show_lists_runs_with_whether_each_was_delivered(make_daemon, agent_cli):
    clock = ManualClock()

    def finish(_request):
        ledger = daemon.ledger
        [task] = [t for t in ledger.tasks() if t.status == "running"]
        ledger.done(task, "boiler at 1.2 bar", [])
        return [TextDelta("x")]

    daemon = make_daemon(FakeLauncher(finish), clock=clock)
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    routine = cli_add_at(ea, "2026-01-01T01:00Z")

    clock.advance(3600)
    daemon.app.state.routine_loop.wake()
    wait_for(lambda: [r for r in daemon.ledger.list_runs() if r.delivery is not None])

    shown = json.loads(ea("routine", "show", routine["id"], "--json").output)
    assert [r["delivery"] for r in shown["runs"]] == ["delivered"]
    assert [
        i.gist for i in daemon.store.list_items(thread.id) if i.type == "message"
    ] == ["boiler at 1.2 bar"]
    assert "delivered" in ea("routine", "show", routine["id"]).output


def cli_add_at(ea, at):
    result = ea("routine", "add", "--json", "--at", at, "--prompt", "x")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_task_done_quiet_marks_a_routine_run_quiet_through_the_cli(
    make_daemon, agent_cli
):
    clock = ManualClock()

    def finish(_request):
        ledger = daemon.ledger
        [task] = [t for t in ledger.tasks() if t.status == "running"]
        done = agent_cli(daemon, daemon.tokens.issue("assistant", None, task.id))
        assert done("task", "done", task.id, "--gist", "calm", "--quiet").exit_code == 0
        return [TextDelta("x")]

    daemon = make_daemon(FakeLauncher(finish), clock=clock)
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    routine = cli_add_at(ea, "2026-01-01T01:00Z")

    clock.advance(3600)
    daemon.app.state.routine_loop.wake()
    wait_for(lambda: [r for r in daemon.ledger.list_runs() if r.delivery is not None])

    shown = json.loads(ea("routine", "show", routine["id"], "--json").output)
    assert [r["delivery"] for r in shown["runs"]] == ["quiet"]
    assert [i for i in daemon.store.list_items(thread.id) if i.type == "message"] == []
