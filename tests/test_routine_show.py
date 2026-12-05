"""`ea routine show` in text: every field a reader needs, as `--json` carries it."""

import json

import pytest

from ea.launcher import FakeLauncher
from helpers import ManualClock, wait_for


@pytest.fixture
def clock():
    return ManualClock()


@pytest.fixture
def researcher(make_daemon, agent_cli, clock, tmp_path):
    """`ea` run as the researcher, with a playbook and a check script in its home."""
    daemon = make_daemon(FakeLauncher(), clock=clock)
    home = tmp_path / "agents" / "researcher"
    (home / "playbooks").mkdir(parents=True)
    (home / "playbooks" / "morning.md").write_text("# Morning brief\n")
    (home / "scripts").mkdir()
    gate = home / "scripts" / "gate.sh"
    gate.write_text("""#!/bin/sh\necho '{"fire": false, "state": {}, "note": ""}'\n""")
    gate.chmod(0o755)
    thread = daemon.store.create_thread("a topic", "assistant")
    run = agent_cli(daemon, daemon.tokens.issue("researcher", thread.id))
    run.daemon = daemon
    return run


def add(ea, *args):
    result = ea("routine", "add", "--json", *args)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def shown(ea, routine):
    result = ea("routine", "show", routine["id"])
    assert result.exit_code == 0, result.output
    return result.output


def test_show_names_the_check_script(researcher):
    routine = add(
        researcher,
        *("--every", "30m", "--playbook", "playbooks/morning.md"),
        *("--check", "scripts/gate.sh"),
    )

    assert "scripts/gate.sh" in shown(researcher, routine)


def test_show_prints_the_settings_of_a_scheduled_routine_as_readable_fields(researcher):
    routine = add(
        researcher,
        *("--cron", "*/30 * * * *", "--tz", "Europe/London", "--hours", "09:00-17:00"),
        *("--playbook", "playbooks/morning.md"),
        *("--catchup", "skip", "--stale-after", "2h"),
        *("--max-turns", "7", "--max-seconds", "120"),
    )

    text = shown(researcher, routine)

    for fact in (
        "*/30 * * * *",
        "Europe/London",
        "09:00-17:00",
        "skip",
        "2h",
        "7",
        "120",
        "playbooks/morning.md",
        routine["state"],
    ):
        assert fact in text
    assert "{" not in text


def test_show_gives_an_unset_optional_field_no_line(researcher):
    routine = add(researcher, "--every", "1h", "--playbook", "playbooks/morning.md")

    text = shown(researcher, routine)

    assert "None" not in text
    assert "null" not in text
    assert "scripts/" not in text
    assert "09:00" not in text


def test_show_says_how_the_last_check_ended(researcher, clock):
    routine = add(
        researcher,
        *("--at", clock.at(60).isoformat(), "--prompt", "p"),
        *("--check", "scripts/gate.sh"),
    )
    clock.advance(60)
    researcher.daemon.app.state.routine_loop.wake()

    wait_for(lambda: "quiet" in shown(researcher, routine))

    assert "checked" in shown(researcher, routine)
