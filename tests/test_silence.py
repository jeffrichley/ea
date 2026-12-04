"""Silence routines: fire at a check time when nothing matching arrived within the window.

Driven on the loop with a manual clock (it starts at 2026-01-01 00:00 UTC); the CLI side is
at the bottom.
"""

import json
from datetime import timedelta

import pytest

from ea import exitcodes
from ea.routine_jobs import RunJob
from ea.routine_loop import RoutineLoop
from ea.routine_triggers import CatchUp, SilenceTrigger
from ea.routines import NewRoutine
from helpers import ManualClock

pytestmark = pytest.mark.anyio

DAY = 86400
NINE = 9 * 3600


@pytest.fixture
def bench(make_bench):
    return make_bench()


def silence(bench, *, window=5, filter=None, check_at=("09:00",), catchup=None):  # noqa: A002
    thread = bench.store.create_thread("t", "assistant")
    return bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=SilenceTrigger(
                silence="item.message",
                filter={"author": "dana"} if filter is None else filter,
                window=timedelta(days=window),
                check_at=list(check_at),
                tz="UTC",
            ),
            job=RunJob(prompt="nudge"),
            thread_id=thread.id,
            catchup=catchup or CatchUp(),
        )
    )


def reply(bench, author="dana"):
    thread = bench.store.create_thread("mail", author)
    item = bench.store.add_item(
        thread.id, "message", "hello", {"text": "hello"}, author
    )
    bench.ledger.signals.item_posted(item)


def pass_day(bench, loop=None):
    """Go to the next 09:00 and run the loop once: how many jobs fired."""
    now = bench.clock.now
    check = now.replace(hour=9, minute=0, second=0, microsecond=0)
    if check <= now:
        check += timedelta(days=1)
    bench.clock.advance((check - now).total_seconds())
    return (loop or bench.loop).fire_due()


def nudges(bench, routine):
    return [t for t in bench.ledger.tasks() if t.routine_id == routine.id]


async def test_it_fires_at_the_check_time_once_the_silence_is_long_enough(bench):
    routine = silence(bench)

    early = [pass_day(bench) for _ in range(5)]  # 09:00 on days 1 to 5: up to 4d9h

    assert early == [0, 0, 0, 0, 0]
    assert nudges(bench, routine) == []
    assert pass_day(bench) == 1  # 5d9h
    assert len(nudges(bench, routine)) == 1


async def test_a_matching_message_resets_the_window(bench):
    routine = silence(bench)
    for _ in range(3):
        pass_day(bench)
    reply(bench)  # day 3 at 09:00: the window starts again

    fired = [pass_day(bench) for _ in range(4)]  # up to 4d of silence since

    assert fired == [0, 0, 0, 0]
    assert nudges(bench, routine) == []
    assert pass_day(bench) == 1  # 5d since the reply
    assert len(nudges(bench, routine)) == 1


async def test_a_message_that_does_not_match_leaves_the_window_alone(bench):
    routine = silence(bench)
    for _ in range(3):
        pass_day(bench)
    reply(bench, author="someone-else")

    assert [pass_day(bench) for _ in range(3)] == [0, 0, 1]  # still 5d9h from the start
    assert len(nudges(bench, routine)) == 1


async def test_it_fires_once_per_window(bench):
    routine = silence(bench)
    while pass_day(bench) == 0:
        pass  # the first fire
    for task in nudges(bench, routine):
        bench.ledger.done(
            task, "ok", []
        )  # its run is over, so a second would not be skipped

    quiet = [pass_day(bench) for _ in range(4)]

    assert quiet == [0, 0, 0, 0]
    assert pass_day(bench) == 1  # a whole new window of silence
    assert len(nudges(bench, routine)) == 2


async def test_the_window_survives_a_restart(bench):
    routine = silence(bench)
    for _ in range(3):
        pass_day(bench)
    reply(bench)
    restarted = RoutineLoop(
        bench.routines, bench.ledger, bench.workers.kick, tokens=bench.tokens
    )

    fired = [pass_day(bench, restarted) for _ in range(4)]

    assert fired == [0, 0, 0, 0]
    assert pass_day(bench, restarted) == 1
    assert len(nudges(bench, routine)) == 1


async def test_a_sleep_past_several_checks_catches_up_with_one_run(bench):
    routine = silence(bench)

    bench.clock.advance(12 * DAY + NINE)  # asleep through a week of check times
    assert bench.loop.fire_due() == 1

    assert len(nudges(bench, routine)) == 1


async def test_a_skip_policy_drops_the_missed_check_and_fires_at_the_next(bench):
    routine = silence(bench, catchup=CatchUp(policy="skip"))

    bench.clock.advance(12 * DAY + NINE)
    assert bench.loop.fire_due() == 0
    assert pass_day(bench) == 1

    assert len(nudges(bench, routine)) == 1


async def test_every_check_time_of_the_day_is_a_check(bench):
    routine = silence(bench, window=1, check_at=("09:00", "17:00"))

    fired = []
    for hours in (9, 8, 16, 8):  # Jan 1 09:00 and 17:00, Jan 2 09:00 and 17:00
        bench.clock.advance(hours * 3600)
        fired.append(bench.loop.fire_due())

    assert fired == [
        0,
        0,
        1,
        0,
    ]  # 1d9h of silence at the third; 8h after it at the fourth
    assert len(nudges(bench, routine)) == 1


async def test_the_signal_it_waits_for_is_never_gathered_into_a_run(bench):
    routine = silence(bench)

    reply(bench)

    assert bench.routines.require(routine.id).next_fire_at is not None
    assert bench.ledger.signals.take(routine.id) == ([], [])


# --- the CLI -------------------------------------------------------------------


@pytest.fixture
def assistant(daemon, agent_cli):
    thread = daemon.store.create_thread("a topic", "assistant")
    session = daemon.tokens.issue("assistant", thread.id)
    run = agent_cli(daemon, session)
    run.thread = thread
    return run


def add(ea, *args):
    result = ea("routine", "add", "--json", *args)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_add_silence_makes_a_routine_that_checks_at_the_given_times(assistant):
    routine = add(
        assistant,
        "--silence",
        "item.message",
        "--filter",
        "author=dana",
        "--for",
        "5d",
        "--check-at",
        "09:00,17:30",
        "--tz",
        "UTC",
        "--prompt",
        "ask Dana why she went quiet",
    )

    assert routine["trigger"] == {
        "type": "silence",
        "silence": "item.message",
        "filter": {"author": "dana"},
        "window": "P5D",
        "check_at": ["09:00", "17:30"],
        "tz": "UTC",
    }
    assert routine["next_fire_at"].endswith("T09:00:00+00:00")


def test_check_at_defaults_to_a_morning_check(assistant):
    routine = add(
        assistant, "--silence", "task.done", "--for", "2d", "--prompt", "look"
    )

    assert routine["trigger"]["check_at"] == ["09:00"]


@pytest.mark.parametrize(
    "args",
    [
        ["--silence", "item.message"],
        ["--silence", "item.message", "--for", "soon"],
        ["--silence", "item.message", "--for", "0d"],
        ["--silence", "weather.changed", "--for", "5d"],
        ["--silence", "item.message", "--for", "5d", "--filter", "colour=red"],
        ["--silence", "item.message", "--for", "5d", "--check-at", "25:00"],
        ["--silence", "item.message", "--for", "5d", "--check-at", "9am"],
        ["--silence", "item.message", "--for", "5d", "--on", "task.done"],
        ["--silence", "item.message", "--for", "5d", "--at", "2030-01-02T09:00Z"],
        ["--silence", "item.message", "--for", "5d", "--remind", "x"],
        ["--on", "task.done", "--for", "5d"],
        ["--on", "task.done", "--check-at", "09:00"],
        ["--every", "1d", "--for", "5d"],
    ],
)
def test_a_bad_silence_is_refused_as_usage(assistant, args):
    result = assistant("routine", "add", "--prompt", "x", *args)

    assert result.exit_code == exitcodes.USAGE


def test_a_silent_routine_fires_through_the_daemon_after_the_window(
    make_daemon, agent_cli
):
    from ea.launcher import FakeLauncher, TextDelta
    from helpers import wait_for

    clock = ManualClock()
    daemon = make_daemon(FakeLauncher(lambda r: [TextDelta("done")]), clock=clock)
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    add(
        ea,
        "--silence",
        "item.message",
        "--for",
        "1d",
        "--tz",
        "UTC",
        "--prompt",
        "nobody wrote",
    )

    clock.advance(2 * DAY)
    daemon.app.state.routine_loop.wake()

    wait_for(lambda: [r for r in daemon.launcher.started if r.agent == "assistant"])
