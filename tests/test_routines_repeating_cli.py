"""`ea routine add --every/--cron/--hours/--playbook` through the CLI on a real daemon."""

import json

import pytest

from ea import exitcodes
from ea.launcher import FakeLauncher, TextDelta
from helpers import ManualClock, wait_for


@pytest.fixture
def clock():
    return ManualClock()


@pytest.fixture
def researcher(make_daemon, agent_cli, clock, tmp_path):
    """`ea` run as the researcher, with a playbook in its home; also `.daemon`."""
    daemon = make_daemon(FakeLauncher(lambda r: [TextDelta("done")]), clock=clock)
    playbooks = tmp_path / "agents" / "researcher" / "playbooks"
    playbooks.mkdir(parents=True)
    (playbooks / "morning.md").write_text("# Morning brief\n")
    thread = daemon.store.create_thread("a topic", "assistant")
    run = agent_cli(daemon, daemon.tokens.issue("researcher", thread.id))
    run.daemon = daemon
    return run


PLAYBOOK = ("--playbook", "playbooks/morning.md")


def add(ea, *args):
    result = ea("routine", "add", "--json", *args)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_every_adds_a_repeating_routine_that_follows_a_playbook(researcher):
    routine = add(researcher, "--every", "30m", *PLAYBOOK)

    assert routine["trigger"]["type"] == "every"
    assert routine["job"]["playbook"] == "playbooks/morning.md"
    assert routine["state"] == "active"


def test_every_under_fifteen_minutes_is_refused_for_a_run_job_with_no_check(
    researcher,
):
    every = researcher("routine", "add", "--every", "10m", *PLAYBOOK)
    cron = researcher("routine", "add", "--cron", "*/5 * * * *", *PLAYBOOK)

    assert every.exit_code == exitcodes.USAGE
    assert cron.exit_code == exitcodes.USAGE
    assert "15" in every.output
    assert "15" in cron.output


@pytest.fixture
def tool(tmp_path):
    """A script in the researcher's home, `scripts/ok.sh`, as a command or a check."""
    path = tmp_path / "agents" / "researcher" / "scripts" / "ok.sh"
    path.parent.mkdir(parents=True)
    path.write_text("#!/bin/sh\necho '{\"fire\": false}'\n")
    path.chmod(0o755)
    return "scripts/ok.sh"


@pytest.mark.parametrize(
    "schedule", [("--every", "1m"), ("--cron", "* * * * *")], ids=["every", "cron"]
)
@pytest.mark.parametrize("kind", ["command", "check", "remind"])
def test_a_script_a_check_or_a_reminder_may_repeat_every_minute(
    researcher, tool, schedule, kind
):
    job = {
        "command": ("--command", tool),
        "check": (*PLAYBOOK, "--check", tool),
        "remind": ("--remind", "stretch"),
    }[kind]

    routine = add(researcher, *schedule, *job)

    assert routine["state"] == "active"


def test_nothing_repeats_faster_than_every_minute(researcher, tool):
    result = researcher("routine", "add", "--every", "30s", "--command", tool)

    assert result.exit_code == exitcodes.USAGE


def test_cron_defaults_to_the_system_timezone_and_tz_pins_one(researcher, monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")

    system = add(researcher, "--cron", "0 7 * * *", *PLAYBOOK)
    pinned = add(researcher, "--cron", "0 7 * * *", "--tz", "Asia/Tokyo", *PLAYBOOK)

    assert system["trigger"]["tz"] is None
    assert system["next_fire_at"] == "2026-01-01T12:00:00+00:00"
    assert pinned["trigger"]["tz"] == "Asia/Tokyo"
    assert pinned["next_fire_at"] == "2026-01-01T22:00:00+00:00"


@pytest.mark.parametrize(
    "args",
    [
        ("--cron", "not cron"),
        ("--cron", "0 7 * * *", "--tz", "Nowhere/Land"),
        ("--every", "soon"),
        ("--every", "1h", "--cron", "0 7 * * *"),
        (),
        ("--every", "1h", "--hours", "late-early"),
    ],
)
def test_a_schedule_that_cannot_be_read_is_refused_as_usage(researcher, args):
    result = researcher("routine", "add", *args, *PLAYBOOK)

    assert result.exit_code == exitcodes.USAGE


def test_a_repeating_routine_with_an_inline_prompt_is_refused(researcher):
    result = researcher("routine", "add", "--every", "1h", "--prompt", "hello")

    assert result.exit_code == exitcodes.USAGE


def test_a_missing_playbook_is_refused_at_add(researcher):
    result = researcher(
        "routine", "add", "--every", "1h", "--playbook", "playbooks/nope.md"
    )

    assert result.exit_code == exitcodes.USAGE
    assert json.loads(researcher("routine", "list", "--json").output) == []


def test_a_one_shot_may_carry_an_inline_prompt_or_a_playbook(researcher):
    inline = add(researcher, "--at", "2030-01-02T09:00Z", "--prompt", "water")
    playbook = add(researcher, "--at", "2030-01-02T09:00Z", *PLAYBOOK)

    assert inline["job"]["prompt"] == "water"
    assert playbook["job"]["playbook"] == "playbooks/morning.md"


def test_hours_set_active_hours_and_move_the_first_fire_inside_them(researcher):
    routine = add(
        researcher,
        *("--cron", "*/30 * * * *", "--tz", "UTC", "--hours", "09:00-17:00"),
        *PLAYBOOK,
    )

    assert routine["active_hours"]["start"] == "09:00"
    assert routine["next_fire_at"] == "2026-01-01T09:00:00+00:00"


def test_a_repeating_routine_fires_into_a_worker_session_again_and_again(
    researcher, clock
):
    routine = add(researcher, "--every", "1h", *PLAYBOOK)
    daemon = researcher.daemon

    for n in (1, 2):
        clock.advance(3600)
        daemon.app.state.routine_loop.wake()
        wait_for(lambda n=n: len(daemon.ledger.tasks()) == n)
        # the run must end first, or the overlap guard skips the next slot
        wait_for(lambda: not daemon.ledger.routine_going(routine["id"]))

    wait_for(lambda: len(daemon.launcher.started) == 2)
    assert all("playbooks/morning.md" in r.prompt for r in daemon.launcher.started)
    shown = json.loads(researcher("routine", "show", routine["id"], "--json").output)
    assert shown["state"] == "active"
