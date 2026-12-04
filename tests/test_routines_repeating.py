"""Repeating routines: every, cron, active hours and DST, on the loop with a manual clock."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from ea.routine_jobs import RunJob
from ea.routine_loop import RoutineLoop
from ea.routine_triggers import (
    ActiveHours,
    AtTrigger,
    CronTrigger,
    EveryTrigger,
    parse_interval,
)
from ea.routines import NewRoutine

NEW_YORK = ZoneInfo("America/New_York")


def local(year, month, day, hour=0, minute=0, zone=NEW_YORK):
    """A moment on the wall clock of `zone`, as UTC."""
    return datetime(year, month, day, hour, minute, tzinfo=zone).astimezone(UTC)


@pytest.fixture
def make_bench(make_bench):
    """The bench, with a loop whose worker nudge finishes the task at once.

    These tests are about when routines fire, so each run ends the moment it starts
    (a run still going would make the next fire a skipped overlap).
    """

    def make():
        bench = make_bench()

        def finish_all():
            for task in bench.ledger.tasks():
                if task.status != "done":
                    bench.ledger.done(task, "ok", [])

        bench.loop = RoutineLoop(bench.routines, bench.ledger, finish_all)
        return bench

    return make


@pytest.fixture
def playbook(tmp_path):
    """A playbook in the researcher's home; returns its path inside the home."""
    home = tmp_path / "agents" / "researcher"
    (home / "playbooks").mkdir(parents=True)
    (home / "playbooks" / "morning.md").write_text("# Morning brief\n")
    return "playbooks/morning.md"


def repeating(bench, trigger, playbook, hours=None):
    return bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=trigger,
            job=RunJob(playbook=playbook),
            active_hours=hours,
        )
    )


def run_until(bench, end, step=timedelta(minutes=1)):
    """Move the clock to `end` in steps, firing as it goes; the instants that fired."""
    fires = []
    while bench.clock.now < end:
        bench.clock.advance(step.total_seconds())
        before = len(bench.ledger.tasks())
        bench.loop.fire_due()
        fires += [bench.clock.now] * (len(bench.ledger.tasks()) - before)
    return fires


def refusal(call):
    with pytest.raises(HTTPException) as caught:
        call()
    return caught.value.status_code


def test_an_interval_reads_minutes_hours_and_days():
    assert parse_interval("30m") == timedelta(minutes=30)
    assert parse_interval("2h") == timedelta(hours=2)
    assert parse_interval("1d") == timedelta(days=1)


def test_an_every_routine_fires_once_per_interval(make_bench, playbook):
    bench = make_bench()
    routine = repeating(bench, EveryTrigger(every=timedelta(minutes=30)), playbook)
    assert routine.next_fire_at == bench.clock.at(1800).isoformat()

    bench.clock.advance(1799)
    assert bench.loop.fire_due() == 0
    bench.clock.advance(1)
    assert bench.loop.fire_due() == 1
    assert bench.loop.fire_due() == 0
    bench.clock.advance(1800)
    assert bench.loop.fire_due() == 1

    assert bench.routines.require(routine.id).state == "active"
    assert len(bench.ledger.tasks()) == 2


def test_an_interval_under_fifteen_minutes_is_refused(make_bench, playbook):
    bench = make_bench()

    status = refusal(
        lambda: repeating(
            bench, EveryTrigger(every=timedelta(minutes=14, seconds=59)), playbook
        )
    )

    assert status == 422
    assert bench.routines.list_all() == []


def test_fifteen_minutes_is_allowed(make_bench, playbook):
    bench = make_bench()

    repeating(bench, EveryTrigger(every=timedelta(minutes=15)), playbook)

    assert len(bench.routines.list_all()) == 1


def test_a_cron_routine_follows_the_system_timezone(make_bench, playbook, monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    bench = make_bench()
    bench.clock.now = datetime(2026, 1, 10, 3, 0, tzinfo=UTC)

    routine = repeating(bench, CronTrigger(expr="0 7 * * *"), playbook)

    assert routine.next_fire_at == local(2026, 1, 10, 7).isoformat()  # 12:00 UTC


def test_a_pinned_timezone_beats_the_system_one(make_bench, playbook, monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    bench = make_bench()
    bench.clock.now = datetime(2026, 1, 10, 3, 0, tzinfo=UTC)

    routine = repeating(bench, CronTrigger(expr="0 7 * * *", tz="Asia/Tokyo"), playbook)

    assert routine.next_fire_at == datetime(2026, 1, 10, 22, 0, tzinfo=UTC).isoformat()


def test_a_cron_routine_fires_each_day_and_stays_active(make_bench, playbook):
    bench = make_bench()
    routine = repeating(bench, CronTrigger(expr="0 7 * * *", tz="UTC"), playbook)

    fires = run_until(bench, datetime(2026, 1, 4, 8, tzinfo=UTC))

    assert fires == [datetime(2026, 1, d, 7, 0, tzinfo=UTC) for d in (1, 2, 3, 4)]
    assert bench.routines.require(routine.id).state == "active"


@pytest.mark.parametrize(
    "trigger",
    [CronTrigger(expr="not a cron"), CronTrigger(expr="0 7 * * *", tz="Not/AZone")],
)
def test_a_bad_cron_expression_or_zone_is_refused(make_bench, playbook, trigger):
    bench = make_bench()

    assert refusal(lambda: repeating(bench, trigger, playbook)) == 422


def test_a_cron_that_fires_more_often_than_every_fifteen_minutes_is_refused(
    make_bench, playbook
):
    bench = make_bench()

    status = refusal(
        lambda: repeating(bench, CronTrigger(expr="*/5 * * * *"), playbook)
    )

    assert status == 422


def test_a_repeating_routine_needs_a_playbook_not_an_inline_prompt(
    make_bench, playbook
):
    bench = make_bench()
    trigger = EveryTrigger(every=timedelta(hours=1))

    status = refusal(
        lambda: bench.routines.create(
            NewRoutine(owner="researcher", trigger=trigger, job=RunJob(prompt="hi"))
        )
    )

    assert status == 422


def test_a_playbook_missing_from_the_owners_home_is_refused(make_bench, playbook):
    bench = make_bench()

    status = refusal(
        lambda: repeating(
            bench, EveryTrigger(every=timedelta(hours=1)), "playbooks/nope.md"
        )
    )

    assert status == 422
    assert bench.routines.list_all() == []


@pytest.mark.parametrize("path", ["/etc/passwd", "../../outside.md"])
def test_a_playbook_outside_the_owners_home_is_refused(make_bench, playbook, path):
    bench = make_bench()

    status = refusal(
        lambda: repeating(bench, EveryTrigger(every=timedelta(hours=1)), path)
    )

    assert status == 422


def test_a_playbook_in_another_agents_home_is_refused(make_bench, playbook, tmp_path):
    bench = make_bench()
    other = tmp_path / "agents" / "scribe" / "playbooks"
    other.mkdir(parents=True)
    (other / "theirs.md").write_text("x")

    status = refusal(
        lambda: repeating(
            bench,
            EveryTrigger(every=timedelta(hours=1)),
            "../scribe/playbooks/theirs.md",
        )
    )

    assert status == 422


def test_a_one_shot_may_still_carry_an_inline_prompt(make_bench):
    bench = make_bench()

    routine = bench.routines.create(
        NewRoutine(
            owner="researcher",
            trigger=AtTrigger(at=bench.clock.at(60)),
            job=RunJob(prompt="call the plumber"),
        )
    )

    assert routine.job.prompt == "call the plumber"


def test_a_playbook_run_tells_the_worker_to_follow_the_playbook(make_bench, playbook):
    bench = make_bench()
    repeating(bench, EveryTrigger(every=timedelta(hours=1)), playbook)

    bench.clock.advance(3600)
    bench.loop.fire_due()

    [task] = bench.ledger.tasks()
    assert playbook in task.brief


def test_a_slot_outside_active_hours_moves_to_the_next_one_inside(make_bench, playbook):
    bench = make_bench()  # 2026-01-01 00:00 UTC
    hours = ActiveHours(start="09:00", end="17:00", tz="UTC")

    routine = repeating(
        bench, EveryTrigger(every=timedelta(minutes=30)), playbook, hours
    )

    assert routine.next_fire_at == datetime(2026, 1, 1, 9, 0, tzinfo=UTC).isoformat()


def test_a_repeating_routine_fires_only_inside_active_hours(make_bench, playbook):
    bench = make_bench()
    hours = ActiveHours(start="09:00", end="11:00", tz="UTC")
    repeating(bench, EveryTrigger(every=timedelta(hours=1)), playbook, hours)

    fires = run_until(bench, datetime(2026, 1, 2, 12, tzinfo=UTC))

    hours_fired = [(f.day, f.hour) for f in fires]
    assert hours_fired == [(1, 9), (1, 10), (2, 9), (2, 10)]


def test_active_hours_may_wrap_past_midnight(make_bench, playbook):
    bench = make_bench()
    bench.clock.now = datetime(2026, 1, 1, 20, tzinfo=UTC)
    hours = ActiveHours(start="22:00", end="02:00", tz="UTC")
    repeating(bench, EveryTrigger(every=timedelta(hours=1)), playbook, hours)

    fires = run_until(bench, datetime(2026, 1, 2, 12, tzinfo=UTC))

    assert [f.hour for f in fires] == [22, 23, 0, 1]


def test_active_hours_use_the_pinned_timezone(make_bench, playbook):
    bench = make_bench()
    hours = ActiveHours(start="09:00", end="10:00", tz="America/New_York")

    routine = repeating(bench, EveryTrigger(every=timedelta(hours=1)), playbook, hours)

    assert routine.next_fire_at == local(2026, 1, 1, 9).isoformat()


def test_active_hours_no_slot_can_meet_are_refused(make_bench, playbook):
    bench = make_bench()
    hours = ActiveHours(start="09:00", end="10:00", tz="UTC")

    status = refusal(
        lambda: repeating(
            bench, CronTrigger(expr="0 7 * * *", tz="UTC"), playbook, hours
        )
    )

    assert status == 422


def test_active_hours_on_a_one_shot_are_refused(make_bench):
    bench = make_bench()

    status = refusal(
        lambda: bench.routines.create(
            NewRoutine(
                owner="researcher",
                trigger=AtTrigger(at=bench.clock.at(60)),
                job=RunJob(prompt="hi"),
                active_hours=ActiveHours(start="09:00", end="17:00", tz="UTC"),
            )
        )
    )

    assert status == 422


def test_a_slot_in_the_spring_gap_fires_once(make_bench, playbook):
    bench = make_bench()
    bench.clock.now = local(2026, 3, 7, 12)
    repeating(bench, CronTrigger(expr="30 2 * * *", tz="America/New_York"), playbook)

    fires = run_until(bench, local(2026, 3, 10, 12))

    # 02:30 does not exist on 8 March; it fires once, at 03:30 EDT, and 9 March is normal
    assert fires == [
        local(2026, 3, 8, 3, 30),
        local(2026, 3, 9, 2, 30),
        local(2026, 3, 10, 2, 30),
    ]


def test_a_slot_in_the_autumn_repeat_fires_once(make_bench, playbook):
    bench = make_bench()
    bench.clock.now = local(2026, 10, 31, 12)
    repeating(bench, CronTrigger(expr="30 1 * * *", tz="America/New_York"), playbook)

    fires = run_until(bench, local(2026, 11, 2, 12))

    # 01:30 happens twice on 1 November; it fires at the first
    assert fires == [
        local(2026, 11, 1, 1, 30),
        local(2026, 11, 2, 1, 30),
    ]
    assert len(fires) == 2


def test_an_hourly_cron_across_the_gap_never_fires_twice_at_once(make_bench, playbook):
    bench = make_bench()
    bench.clock.now = local(2026, 3, 8, 0)
    repeating(bench, CronTrigger(expr="30 * * * *", tz="America/New_York"), playbook)

    fires = run_until(bench, local(2026, 3, 8, 6))

    assert len(fires) == len(set(fires))
    assert len(fires) == 5  # 00:30 01:30 03:30 04:30 05:30; 02:30 folds into 03:30


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    start=st.sampled_from(
        [
            local(2026, 3, 6, 12),  # across the spring gap
            local(2026, 10, 30, 12),  # across the autumn repeat
        ]
    ),
    steps=st.lists(st.integers(60, 3 * 3600), min_size=1, max_size=120),
    minute=st.sampled_from([0, 15, 30, 45]),
    hour=st.sampled_from([1, 2, 3]),
)
def test_a_daily_slot_fires_once_per_day_across_dst(
    make_bench, tmp_path, start, steps, minute, hour
):
    """Each local day's slot fires exactly once: never twice, never skipped while awake."""
    bench = make_bench()
    bench.clock.now = start
    home = tmp_path / "agents" / "researcher"
    home.mkdir(parents=True, exist_ok=True)
    (home / "p.md").write_text("x")
    repeating(
        bench,
        CronTrigger(expr=f"{minute} {hour} * * *", tz="America/New_York"),
        "p.md",
    )

    fired_at = []
    for step in steps:  # awake: the clock never jumps more than 3h between looks
        bench.clock.advance(step)
        before = len(bench.ledger.tasks())
        bench.loop.fire_due()
        fired_at += [bench.clock.now] * (len(bench.ledger.tasks()) - before)

    slots = set()
    day = start.astimezone(NEW_YORK).date()
    while True:
        slot = datetime(day.year, day.month, day.day, hour, minute, tzinfo=NEW_YORK)
        if slot.astimezone(UTC) > bench.clock.now:
            break
        if slot.astimezone(UTC) > start:
            slots.add(slot.astimezone(UTC))
        day += timedelta(days=1)
    # one fire per slot that has come due, none for anything that has not
    assert len(fired_at) == len(slots)
    assert all(a < b for a, b in zip(fired_at, fired_at[1:], strict=False))


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    steps=st.lists(st.integers(60, 1800), min_size=1, max_size=200),
    start_hour=st.integers(0, 23),
)
def test_an_every_routine_with_active_hours_fires_each_inside_slot_once(
    make_bench, tmp_path, steps, start_hour
):
    """No slot inside the hours is skipped while awake, none fires twice or outside."""
    bench = make_bench()
    bench.clock.now = local(2026, 3, 7, start_hour)  # the run crosses the spring gap
    home = tmp_path / "agents" / "researcher"
    home.mkdir(parents=True, exist_ok=True)
    (home / "p.md").write_text("x")
    anchor = bench.clock.now
    every = timedelta(minutes=30)
    hours = ActiveHours(start="09:00", end="17:00", tz="America/New_York")
    repeating(bench, EveryTrigger(every=every), "p.md", hours)

    fired_at = []
    for step in steps:  # steps never exceed one interval: the machine stays awake
        bench.clock.advance(step)
        before = len(bench.ledger.tasks())
        bench.loop.fire_due()
        fired_at += [bench.clock.now] * (len(bench.ledger.tasks()) - before)

    expected = []
    slot = anchor + every
    while slot <= bench.clock.now:
        wall = slot.astimezone(NEW_YORK)
        if 9 <= wall.hour < 17:
            expected.append(slot)
        slot += every
    assert len(fired_at) == len(expected)
