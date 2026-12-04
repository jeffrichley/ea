"""Install quiet hours: pushes are held, never routines, reminders or worker runs.

The daemon is real on a temp store with a clock the test moves and a fake push sender.
"""

import json

import pytest

from ea.launcher import FakeLauncher
from ea.store import PushSubscription
from helpers import ManualClock, wait_for

# The clock starts at 2026-01-01T00:00Z.
QUIET = {"start": "22:00:00", "end": "07:00:00", "tz": "UTC"}
SEVEN = 7 * 3600


@pytest.fixture
def clock():
    return ManualClock()


@pytest.fixture
def quiet(make_daemon, agent_cli, clock):
    """`ea` as the Assistant on a daemon that has a subscribed device and quiet hours on."""
    daemon = make_daemon(FakeLauncher(), clock=clock)
    daemon.store.add_push_subscription(
        PushSubscription("https://push.example/1", "k", "a")
    )
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    ea.daemon = daemon
    set_quiet_hours(ea.daemon, QUIET)
    return ea


def set_quiet_hours(daemon, hours):
    if hours is None:
        assert daemon.client.delete("/push/quiet-hours").status_code == 204
        return
    response = daemon.client.put("/push/quiet-hours", json=hours)
    assert response.status_code == 200, response.text


def remind(ea, at, title="call the plumber"):
    result = ea("routine", "add", "--json", "--at", at, "--remind", title)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def move(ea, clock, seconds):
    clock.advance(seconds)
    ea.daemon.app.state.routine_loop.wake()


def test_quiet_hours_are_an_install_setting_with_start_end_and_timezone(daemon):
    assert daemon.client.get("/push/quiet-hours").json() is None

    set_quiet_hours(
        daemon, {"start": "21:30:00", "end": "06:00:00", "tz": "Europe/London"}
    )

    assert daemon.client.get("/push/quiet-hours").json() == {
        "start": "21:30:00",
        "end": "06:00:00",
        "tz": "Europe/London",
    }


def test_quiet_hours_can_be_cleared(daemon):
    set_quiet_hours(daemon, QUIET)

    set_quiet_hours(daemon, None)

    assert daemon.client.get("/push/quiet-hours").json() is None


def test_an_unknown_timezone_is_refused(daemon):
    response = daemon.client.put("/push/quiet-hours", json={**QUIET, "tz": "Mars/Base"})

    assert response.status_code == 422


def test_a_push_in_quiet_hours_is_not_sent(quiet, clock):
    remind(quiet, "2026-01-01T01:00Z")

    move(quiet, clock, 3600)
    wait_for(lambda: quiet.daemon.ledger.list_runs())

    assert quiet.daemon.pushed() == []


def test_a_reminder_due_in_quiet_hours_still_puts_its_task_on_the_ledger_at_time(
    quiet, clock
):
    remind(quiet, "2026-01-01T01:00Z")

    move(quiet, clock, 3600)
    wait_for(lambda: quiet.daemon.ledger.list_runs())

    [task] = quiet.daemon.ledger.tasks()
    assert (task.name, task.assignee) == ("call the plumber", "principal")
    assert task.due == "2026-01-01T01:00:00+00:00"


def test_a_worker_run_in_quiet_hours_starts_on_time(quiet, clock):
    quiet("routine", "add", "--at", "2026-01-01T01:00Z", "--prompt", "tidy the files")

    move(quiet, clock, 3600)

    wait_for(lambda: quiet.daemon.launcher.started)


def test_when_quiet_hours_end_a_few_held_pushes_are_each_sent(quiet, clock):
    remind(quiet, "2026-01-01T01:00Z", "call the plumber")
    remind(quiet, "2026-01-01T02:00Z", "pay the rent")
    move(quiet, clock, 3 * 3600)
    wait_for(lambda: len(quiet.daemon.ledger.list_runs()) == 2)
    assert quiet.daemon.pushed() == []

    move(quiet, clock, SEVEN - 3 * 3600)

    wait_for(lambda: len(quiet.daemon.pushed()) == 2)
    bodies = " ".join(m.body for m in quiet.daemon.pushed())
    assert "call the plumber" in bodies
    assert "pay the rent" in bodies


def test_when_quiet_hours_end_many_held_pushes_are_one_summary(quiet, clock):
    for hour in range(1, 6):
        remind(quiet, f"2026-01-01T0{hour}:00Z", f"task {hour}")
    move(quiet, clock, 6 * 3600)
    wait_for(lambda: len(quiet.daemon.ledger.list_runs()) == 5)

    move(quiet, clock, SEVEN - 6 * 3600)

    wait_for(lambda: quiet.daemon.pushed())
    [summary] = quiet.daemon.pushed()
    assert summary.url == "#/home"
    assert "5" in summary.title


def test_held_pushes_are_sent_once(quiet, clock):
    remind(quiet, "2026-01-01T01:00Z")
    move(quiet, clock, 3600)
    wait_for(lambda: quiet.daemon.ledger.list_runs())

    move(quiet, clock, SEVEN)
    wait_for(lambda: quiet.daemon.pushed())
    move(quiet, clock, 60)
    move(quiet, clock, 3600)

    assert len(quiet.daemon.pushed()) == 1


def test_quiet_hours_that_cross_midnight_hold_both_sides_of_it(quiet, clock):
    remind(quiet, "2026-01-01T23:00Z")

    move(quiet, clock, 23 * 3600)  # 23:00, inside 22:00 to 07:00
    wait_for(lambda: quiet.daemon.ledger.list_runs())

    assert quiet.daemon.pushed() == []


def test_a_push_outside_quiet_hours_is_sent_at_once(quiet, clock):
    remind(quiet, "2026-01-01T12:00Z")

    move(quiet, clock, 12 * 3600)

    wait_for(lambda: quiet.daemon.pushed())


def test_with_no_quiet_hours_set_pushes_are_sent_at_once(quiet, clock):
    set_quiet_hours(quiet.daemon, None)
    remind(quiet, "2026-01-01T01:00Z")

    move(quiet, clock, 3600)

    wait_for(lambda: quiet.daemon.pushed())


def test_quiet_hours_follow_their_own_timezone(quiet, clock):
    # 01:00 UTC is 20:00 in New York: outside 22:00 to 07:00 there.
    set_quiet_hours(quiet.daemon, {**QUIET, "tz": "America/New_York"})
    remind(quiet, "2026-01-01T01:00Z")

    move(quiet, clock, 3600)

    wait_for(lambda: quiet.daemon.pushed())
