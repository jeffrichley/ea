"""Catch-up after sleep: missed fires follow each routine's policy, on the loop with a manual clock."""

from datetime import timedelta

import pytest

from ea.launcher import RateLimit
from ea.push import FakePushSender, Presence, PushService
from ea.routine_loop import RoutineLoop
from ea.store import PushSubscription
from ea.wake import WakeSummaries
from ea.routines import (
    AtTrigger,
    CatchUp,
    CronTrigger,
    EveryTrigger,
    NewRoutine,
    RemindJob,
    RunJob,
)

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
    bench.store.add_push_subscription(PushSubscription("https://push.example/1", "k", "a"))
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
    assert (wake.ran, wake.skipped) == (1, 17)
    assert wake.gist.startswith("Slept 9h: ran 1, skipped 17")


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
