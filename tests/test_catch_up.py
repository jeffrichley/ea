"""Catch-up after sleep: missed fires follow each routine's policy, on the loop with a manual clock."""

import json
from datetime import timedelta

import pytest

from ea import exitcodes
from ea.launcher import FakeLauncher, RateLimit, TextDelta
from ea.push import FakePushSender, Presence, PushService
from ea.routine_jobs import RemindJob, RunJob
from ea.routine_loop import RoutineLoop
from ea.routine_triggers import AtTrigger, CatchUp, CronTrigger, EveryTrigger
from ea.routines import NewRoutine
from ea.store import PushSubscription
from ea.wake import WakeSummaries
from helpers import ManualClock, script, wait_for

HOUR = 3600


@pytest.fixture
def bench(make_bench):
    """The bench, with a loop that sees the usage limits and finishes each run at once."""
    bench = make_bench()

    def finish_all():
        for task in bench.ledger.tasks():
            if task.status != "done":
                bench.ledger.done(task, "ok", [])

    bench.sender = FakePushSender()
    bench.store.add_push_subscription(
        PushSubscription("https://push.example/1", "k", "a")
    )
    push = PushService(bench.store, bench.sender, Presence())
    bench.loop = RoutineLoop(
        bench.routines, bench.ledger, finish_all, push=push, limits=bench.limits
    )
    bench.wakes = WakeSummaries(bench.store)
    return bench


@pytest.fixture
def playbook(tmp_path):
    home = tmp_path / "agents" / "researcher"
    (home / "playbooks").mkdir(parents=True)
    (home / "playbooks" / "morning.md").write_text("# Morning brief\n")
    return "playbooks/morning.md"


def hourly(bench, playbook, catchup=None):
    return bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=EveryTrigger(every=timedelta(hours=1)),
            job=RunJob(playbook=playbook),
            **({"catchup": catchup} if catchup else {}),
        )
    )


def sleep_for(bench, hours):
    """The laptop sleeps: the clock jumps, then the loop wakes."""
    bench.clock.advance(hours * HOUR)
    return bench.loop.fire_due()


def test_missed_fires_collapse_into_one_run_by_default(bench, playbook):
    routine = hourly(bench, playbook)

    sleep_for(bench, 9)

    assert len(bench.ledger.tasks()) == 1
    assert bench.routines.require(routine.id).next_fire_at > bench.clock.now.isoformat()


def test_skip_runs_nothing_and_moves_to_the_next_fire(bench, playbook):
    routine = hourly(bench, playbook, CatchUp(policy="skip"))

    sleep_for(bench, 9)

    assert bench.ledger.tasks() == []
    moved = bench.routines.require(routine.id)
    assert moved.next_fire_at > bench.clock.now.isoformat()
    assert moved.state == "active"


def test_a_skipping_routine_still_fires_on_time_afterwards(bench, playbook):
    hourly(bench, playbook, CatchUp(policy="skip"))
    sleep_for(bench, 9)

    sleep_for(bench, 1)

    assert len(bench.ledger.tasks()) == 1


def test_a_missed_fire_older_than_stale_after_is_skipped(bench, playbook):
    bench.clock.now = bench.clock.now.replace(hour=6)
    daily = bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=CronTrigger(expr="0 7 * * *", tz="UTC"),
            job=RunJob(playbook=playbook),
            catchup=CatchUp(stale_after=timedelta(hours=2)),
        )
    )

    sleep_for(bench, 6)  # noon: the 7:00 brief is five hours late

    assert bench.ledger.tasks() == []
    assert bench.routines.require(daily.id).next_fire_at > bench.clock.now.isoformat()


def test_a_missed_fire_within_stale_after_runs(bench, playbook):
    bench.clock.now = bench.clock.now.replace(hour=6)
    bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=CronTrigger(expr="0 7 * * *", tz="UTC"),
            job=RunJob(playbook=playbook),
            catchup=CatchUp(stale_after=timedelta(hours=8)),
        )
    )

    sleep_for(bench, 6)

    assert len(bench.ledger.tasks()) == 1


def test_a_one_shot_runs_after_sleep_whatever_its_policy(bench):
    bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=AtTrigger(at=bench.clock.at(HOUR)),
            job=RunJob(prompt="follow up"),
            catchup=CatchUp(policy="skip", stale_after=timedelta(minutes=1)),
        )
    )

    sleep_for(bench, 9)

    assert len(bench.ledger.tasks()) == 1


def test_a_reminder_runs_after_sleep_whatever_its_policy(bench):
    bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=AtTrigger(at=bench.clock.at(HOUR)),
            job=RemindJob(title="call the plumber"),
            catchup=CatchUp(policy="skip"),
        )
    )

    sleep_for(bench, 9)

    assert [t.name for t in bench.ledger.tasks(assignee="principal")] == [
        "call the plumber"
    ]


def test_a_fire_a_little_late_is_not_a_miss_and_skip_still_runs_it(bench, playbook):
    hourly(bench, playbook, CatchUp(policy="skip"))

    bench.clock.advance(HOUR + 60)  # a busy loop, not a sleep
    bench.loop.fire_due()

    assert len(bench.ledger.tasks()) == 1


def test_a_wake_leaves_one_summary_of_what_ran_and_what_was_skipped(bench, playbook):
    hourly(bench, playbook)  # once: 1 run, 8 collapsed
    hourly(bench, playbook, CatchUp(policy="skip"))  # skipped: 9
    bench.loop.fire_due()  # the loop is running when the laptop sleeps

    sleep_for(bench, 9)

    [wake] = bench.wakes.recent()
    assert (wake.ran, wake.skipped, wake.failed) == (1, 17, 0)
    assert wake.gist == "Slept 9h: ran 1, skipped 17, failed 0"


def one_shots(bench, owner="researcher"):
    """A run job and a reminder, each due in an hour."""
    for job in (RunJob(prompt="water"), RemindJob(title="call the plumber")):
        bench.routines.create(
            NewRoutine(owner=owner, trigger=AtTrigger(at=bench.clock.at(HOUR)), job=job)
        )


def test_one_shots_that_ran_late_after_a_sleep_count_as_ran(bench, playbook):
    hourly(bench, playbook)
    one_shots(bench)
    bench.loop.fire_due()

    sleep_for(bench, 9)

    [wake] = bench.wakes.recent()
    assert (wake.ran, wake.skipped) == (3, 8)


def test_a_sleep_that_missed_only_one_shots_still_gets_a_summary(bench):
    one_shots(bench)
    bench.loop.fire_due()

    sleep_for(bench, 9)

    [wake] = bench.wakes.recent()
    assert (wake.ran, wake.skipped) == (2, 0)
    assert wake.gist == "Slept 9h: ran 2, skipped 0, failed 0"


def test_a_daemon_restart_is_not_labelled_as_a_sleep(bench, playbook):
    hourly(bench, playbook)
    bench.loop.fire_due()
    bench.clock.advance(9 * HOUR)  # the daemon was off, the clock ran on

    restarted = RoutineLoop(bench.routines, bench.ledger, lambda: None)
    restarted.fire_due()

    [wake] = bench.wakes.recent()
    assert (wake.ran, wake.skipped) == (1, 8)
    assert wake.kind == "off"
    assert not wake.gist.startswith("Slept")


def checked_hourly(bench, home, playbook, fire):
    check = script(home, "check.sh", f"echo '{{\"fire\": {fire}}}'")
    return bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=EveryTrigger(every=timedelta(hours=1)),
            job=RunJob(playbook=playbook),
            check_script=check,
        )
    )


@pytest.mark.parametrize(("fire", "ran", "skipped"), [("false", 0, 9), ("true", 1, 8)])
def test_a_wake_counts_a_routine_whose_check_went_quiet_as_skipped(
    bench, playbook, tmp_path, fire, ran, skipped
):
    checked_hourly(bench, tmp_path / "agents" / "researcher", playbook, fire)
    bench.loop.fire_due()

    sleep_for(bench, 9)
    bench.loop.settle()

    [wake] = bench.wakes.recent()
    assert (wake.ran, wake.skipped) == (ran, skipped)


def test_a_wake_counts_a_fire_whose_check_errored_as_failed(bench, playbook, tmp_path):
    home = tmp_path / "agents" / "researcher"
    check = script(home, "bad.sh", "exit 1")
    bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=EveryTrigger(every=timedelta(hours=1)),
            job=RunJob(playbook=playbook),
            check_script=check,
        )
    )
    bench.loop.fire_due()

    sleep_for(bench, 9)
    bench.loop.settle()

    [wake] = bench.wakes.recent()
    assert (wake.ran, wake.skipped, wake.failed) == (0, 8, 1)
    assert wake.gist == "Slept 9h: ran 0, skipped 8, failed 1"


def test_a_wake_counts_a_fire_whose_job_raised_as_failed(bench, playbook, monkeypatch):
    hourly(bench, playbook)
    bench.loop.fire_due()

    def broken(*_args, **_kwargs):
        raise OSError("no disk")

    monkeypatch.setattr(RunJob, "fire", broken)
    sleep_for(bench, 9)

    [wake] = bench.wakes.recent()
    assert (wake.ran, wake.skipped, wake.failed) == (0, 8, 1)


def test_a_quiet_clock_leaves_no_wake_summary(bench, playbook):
    hourly(bench, playbook)

    for _ in range(3):
        sleep_for(bench, 1)

    assert bench.wakes.recent() == []


def test_a_wake_sends_no_push_of_its_own(bench, playbook):
    hourly(bench, playbook, CatchUp(policy="skip"))

    sleep_for(bench, 9)

    assert bench.wakes.recent()[0].skipped == 9
    assert bench.sender.sent == []


def reject(bench, hours):
    bench.limits.record(
        RateLimit("rejected", bench.clock.at(hours * HOUR).isoformat(), "five_hour")
    )


def test_a_fire_during_a_limit_waits_and_is_not_a_failure(bench, playbook):
    routine = hourly(bench, playbook)
    reject(bench, 3)

    sleep_for(bench, 1)

    held = bench.routines.require(routine.id)
    assert bench.ledger.tasks() == []
    assert held.state == "paused"
    assert held.pause_reason.startswith("rate limit until")
    assert held.consecutive_failures == 0


def test_a_deferred_fire_runs_after_the_reset(bench, playbook):
    routine = hourly(bench, playbook)
    reject(bench, 3)
    sleep_for(bench, 1)

    sleep_for(bench, 3)

    resumed = bench.routines.require(routine.id)
    assert resumed.state == "active"
    assert resumed.pause_reason is None
    assert len(bench.ledger.tasks()) == 1


def test_a_deferred_fire_follows_the_skip_policy_after_the_reset(bench, playbook):
    routine = hourly(bench, playbook, CatchUp(policy="skip"))
    reject(bench, 3)
    sleep_for(bench, 1)

    sleep_for(bench, 3)

    assert bench.ledger.tasks() == []
    assert bench.routines.require(routine.id).state == "active"


def test_a_limit_does_not_hold_a_reminder(bench):
    bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=AtTrigger(at=bench.clock.at(HOUR)),
            job=RemindJob(title="call the plumber"),
        )
    )
    reject(bench, 3)

    sleep_for(bench, 1)

    assert len(bench.ledger.tasks(assignee="principal")) == 1


def test_a_person_can_resume_a_routine_the_limit_held(bench, playbook):
    routine = hourly(bench, playbook)
    reject(bench, 3)
    sleep_for(bench, 1)

    resumed = bench.routines.resume(bench.routines.require(routine.id))

    assert resumed.state == "active"


# --- through the CLI and the daemon ----------------------------------------------


@pytest.fixture
def researcher(make_daemon, agent_cli, tmp_path):
    """`ea` as the researcher on a daemon with a manual clock; also `.daemon`, `.clock`."""
    clock = ManualClock()
    daemon = make_daemon(FakeLauncher(lambda r: [TextDelta("done")]), clock=clock)
    playbooks = tmp_path / "agents" / "researcher" / "playbooks"
    playbooks.mkdir(parents=True)
    (playbooks / "morning.md").write_text("# Morning brief\n")
    thread = daemon.store.create_thread("a topic", "assistant")
    run = agent_cli(daemon, daemon.tokens.issue("researcher", thread.id))
    run.daemon, run.clock = daemon, clock
    return run


def add(ea, *args):
    result = ea("routine", "add", "--json", "--playbook", "playbooks/morning.md", *args)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_a_routine_says_its_catch_up_policy(researcher):
    routine = add(
        researcher, "--every", "1h", "--catchup", "skip", "--stale-after", "2h"
    )

    assert routine["catchup"] == {"policy": "skip", "stale_after": "PT2H"}


def test_a_routine_catches_up_once_unless_told_otherwise(researcher):
    routine = add(researcher, "--every", "1h")

    assert routine["catchup"] == {"policy": "once", "stale_after": None}


def test_an_unknown_catch_up_policy_is_refused_as_usage(researcher):
    result = researcher(
        "routine", "add", "--every", "1h", "--playbook", "playbooks/morning.md",
        "--catchup", "always",
    )  # fmt: skip

    assert result.exit_code == exitcodes.USAGE


def test_a_wake_shows_under_done_on_home(researcher):
    add(researcher, "--every", "1h", "--catchup", "skip")
    daemon = researcher.daemon
    loop = daemon.app.state.routine_loop
    daemon.settled()  # the pass `add` woke finishes before the laptop sleeps

    researcher.clock.advance(9 * HOUR)
    loop.wake()

    def wakes():
        return daemon.client.get("/brief").json()["wakes"]

    [wake] = wait_for(wakes)
    assert (wake["ran"], wake["skipped"]) == (0, 9)
    assert wake["gist"].startswith("Slept 9h")
