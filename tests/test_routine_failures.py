"""Routine failures: retries, one collapsed card, auto-pause, on the bench with a manual clock."""

import json
import stat
from datetime import timedelta

import pytest

from ea.launcher import FakeLauncher, RateLimit, Result, TextDelta
from ea.ledger import NewTask
from ea.limits import REJECTED
from ea.routine_jobs import CommandJob, RunJob
from ea.routine_triggers import AtTrigger, EveryTrigger, OnSignal
from ea.routines import NewRoutine
from ea.signals import GATHER_SECONDS
from helpers import ManualClock, subscribe, wait_for

pytestmark = pytest.mark.anyio

OWNER = "researcher"


def crashing(_request):
    raise RuntimeError("boom")


def make_failing_bench(make_bench):
    return make_bench(FakeLauncher(crashing))


def finishing_bench(make_bench, fail):
    """A bench whose runs end the task, or crash while `fail["on"]` is set."""
    box = {"on": fail}
    holder = {}

    def script(_request):
        if box["on"]:
            raise RuntimeError("boom")
        ledger = holder["bench"].ledger
        [task] = [t for t in ledger.tasks() if t.status == "running"]
        ledger.done(task, "fine", [])
        return [TextDelta("x")]

    holder["bench"] = make_bench(FakeLauncher(script))
    return holder["bench"], box


def one_shot(bench):
    return bench.routines.create(
        NewRoutine(
            owner=OWNER,
            trigger=AtTrigger(at=bench.clock.at(60)),
            job=RunJob(prompt="go"),
            name="Boiler",
        )
    )


def recurring(bench):
    playbooks = bench.routines.agents_root / OWNER / "playbooks"
    playbooks.mkdir(parents=True, exist_ok=True)
    (playbooks / "go.md").write_text("# go\n")
    return bench.routines.create(
        NewRoutine(
            owner=OWNER,
            trigger=EveryTrigger(every=timedelta(hours=1)),
            job=RunJob(playbook="playbooks/go.md"),
            name="Boiler",
        )
    )


async def pass_at(bench, seconds):
    bench.clock.advance(seconds)
    bench.loop.fire_due()
    await bench.workers.dispatch()
    await bench.workers.drain()


def routine_of(bench, routine):
    return bench.routines.require(routine.id)


async def test_a_failed_one_shot_is_retried_at_1_5_and_15_minutes_then_cards(
    make_bench,
):
    bench = make_failing_bench(make_bench)
    routine = one_shot(bench)

    await pass_at(bench, 60)
    assert len(bench.ledger.tasks()) == 1
    for wait, runs in ((59, 1), (1, 2), (299, 2), (1, 3), (899, 3), (1, 4)):
        await pass_at(bench, wait)
        assert len(bench.ledger.tasks()) == runs
        assert bench.ledger.home_notices() == [] or runs == 4

    [card] = bench.ledger.home_notices()
    assert routine.name in card.gist
    assert routine_of(bench, routine).state == "spent"


async def test_a_one_shot_that_succeeds_on_a_retry_stops_there(make_bench):
    bench, box = finishing_bench(make_bench, fail=True)
    routine = one_shot(bench)
    await pass_at(bench, 60)
    box["on"] = False

    await pass_at(bench, 60)
    await pass_at(bench, 3600)

    assert len(bench.ledger.tasks()) == 2
    assert routine_of(bench, routine).consecutive_failures == 0
    assert bench.ledger.home_notices() == []


async def test_a_recurring_routines_failed_run_is_not_retried(make_bench):
    bench = make_failing_bench(make_bench)
    routine = recurring(bench)

    await pass_at(bench, 3600)
    await pass_at(bench, 600)

    assert len(bench.ledger.tasks()) == 1
    assert routine_of(bench, routine).consecutive_failures == 1
    assert bench.ledger.home_notices() == []


async def test_two_failures_in_a_row_raise_one_card(make_bench):
    bench = make_failing_bench(make_bench)
    recurring(bench)

    await pass_at(bench, 3600)
    await pass_at(bench, 3600)

    [card] = bench.ledger.home_notices()
    assert card.count == 2


async def test_three_failures_pause_the_routine_on_the_same_card(make_bench):
    bench = make_failing_bench(make_bench)
    routine = recurring(bench)

    for _ in range(3):
        await pass_at(bench, 3600)

    paused = routine_of(bench, routine)
    assert (paused.state, paused.pause_reason) == ("paused", "failed 3×")
    [card] = bench.ledger.home_notices()
    assert card.count == 3
    await pass_at(bench, 3600)
    assert len(bench.ledger.tasks()) == 3


async def test_resume_clears_the_count_and_the_card(make_bench):
    bench = make_failing_bench(make_bench)
    routine = recurring(bench)
    for _ in range(3):
        await pass_at(bench, 3600)

    resumed = bench.routines.resume(routine_of(bench, routine))
    bench.ledger.dismiss_routine_cards(routine.id)

    assert (resumed.state, resumed.consecutive_failures) == ("active", 0)
    assert bench.ledger.home_notices() == []


async def test_a_success_resets_the_count(make_bench):
    bench, box = finishing_bench(make_bench, fail=True)
    routine = recurring(bench)
    await pass_at(bench, 3600)
    box["on"] = False
    await pass_at(bench, 3600)
    box["on"] = True

    await pass_at(bench, 3600)

    assert routine_of(bench, routine).consecutive_failures == 1
    assert bench.ledger.home_notices() == []


async def test_a_rate_limit_deferral_is_not_a_failure(make_bench):
    def limited(_request):
        return [RateLimit(REJECTED, None, "five_hour"), Result("s", is_error=True)]

    bench = make_bench(FakeLauncher(limited))
    routine = recurring(bench)

    await pass_at(bench, 3600)

    assert routine_of(bench, routine).consecutive_failures == 0


async def test_a_failing_command_job_collapses_into_one_card_and_pauses(
    make_bench, tmp_path
):
    home = tmp_path / "agents" / OWNER
    (home / "scripts").mkdir(parents=True)
    path = home / "scripts" / "bad.sh"
    path.write_text("#!/bin/sh\necho nope >&2\nexit 1\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    bench = make_bench(FakeLauncher())
    routine = bench.routines.create(
        NewRoutine(
            owner=OWNER,
            trigger=EveryTrigger(every=timedelta(hours=1)),
            job=CommandJob(script="scripts/bad.sh"),
            name="Backup",
        )
    )

    for _ in range(3):
        await pass_at(bench, 3600)
        bench.loop.join()

    paused = routine_of(bench, routine)
    assert paused.pause_reason == "failed 3×"
    [card] = bench.ledger.home_notices()
    assert card.count == 3


async def test_an_on_signal_routine_fails_like_a_recurring_one(make_bench):
    bench = make_failing_bench(make_bench)
    routine = bench.routines.create(
        NewRoutine(
            owner=OWNER,
            trigger=OnSignal(on="task.created", filter={"assignee": "principal"}),
            job=RunJob(prompt="react"),
            name="Boiler",
        )
    )

    for n in range(3):
        bench.ledger.create(
            NewTask(
                name=f"t{n}",
                assignee="principal",
                requester="assistant",
                due=bench.clock.at(86400),
            )
        )
        await pass_at(bench, GATHER_SECONDS)
        if n == 0:  # not retried, and no card yet
            assert bench.ledger.home_notices() == []
            assert routine_of(bench, routine).consecutive_failures == 1

    paused = routine_of(bench, routine)
    assert (paused.state, paused.pause_reason) == ("paused", "failed 3×")
    [card] = bench.ledger.home_notices()
    assert card.count == 3
    assert len([t for t in bench.ledger.tasks() if t.routine_id == routine.id]) == 3


def test_auto_pause_sends_a_push_and_the_second_failure_does_not(
    make_daemon, agent_cli, tmp_path
):
    clock = ManualClock()
    daemon = make_daemon(FakeLauncher(crashing), clock=clock)
    subscribe(daemon)
    playbooks = tmp_path / "agents" / "assistant" / "playbooks"
    playbooks.mkdir(parents=True)
    (playbooks / "go.md").write_text("# go\n")
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    added = ea(
        "routine", "add", "--json", "--every", "1h", "--playbook", "playbooks/go.md",
        "--output", "none", "--name", "Boiler",
    )  # fmt: skip
    routine = json.loads(added.output)

    def shown():
        return json.loads(ea("routine", "show", routine["id"], "--json").output)

    for n in (1, 2, 3):
        clock.advance(3600)
        daemon.app.state.routine_loop.wake()
        wait_for(lambda n=n: shown()["consecutive_failures"] == n)
        if n == 2:
            assert daemon.pushed() == []  # the card is push-less
    wait_for(lambda: shown()["state"] == "paused")

    [message] = daemon.pushed()
    assert "Boiler" in message.body
