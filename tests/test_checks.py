"""Checks: a cheap script that decides whether a routine fires, before any model wakes.

Real scripts in temp homes, fired by the loop. The CLI side (`ea routine add --check`)
is covered at the bottom through a daemon.
"""

import json
import stat

import pytest
import sqlalchemy as sa

from ea import exitcodes
from ea.launcher import FakeLauncher
from ea.routine_jobs import CommandJob, RemindJob, RunJob
from ea.routine_triggers import AtTrigger
from ea.routines import NewRoutine
from ea.store import routines_table
from helpers import ManualClock, wait_for

pytestmark = pytest.mark.anyio

OWNER = "researcher"
BIG = 16 * 1024


@pytest.fixture
def home(tmp_path):
    path = tmp_path / "agents" / OWNER
    (path / "scripts").mkdir(parents=True)
    return path


def script(home, name, body):
    path = home / "scripts" / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return f"scripts/{name}"


def verdict(home, name, payload):
    """A check script that prints `payload` (a dict, or raw text)."""
    text = payload if isinstance(payload, str) else json.dumps(payload)
    (home / f"{name}.out").write_text(text)
    return script(home, name, f"cat {home}/{name}.out")


def add(bench, check, job=None, seconds=60):
    return bench.routines.create(
        NewRoutine(
            owner=OWNER,
            trigger=AtTrigger(at=bench.clock.at(seconds)),
            job=job or RunJob(prompt="do the thing"),
            check_script=check,
        )
    )


def fire(bench):
    bench.clock.advance(60)
    bench.loop.fire_due()
    return bench.loop.settle()


def again(bench, routine):
    """Make a spent one-shot due once more, standing in for a repeating trigger."""
    with bench.store.engine.begin() as conn:
        conn.execute(
            sa.update(routines_table)
            .where(routines_table.c.id == routine.id)
            .values(state="active", next_fire_at=bench.clock.now.isoformat())
        )


def last_check(bench, routine):
    return bench.routines.require(routine.id).last_check


def test_a_quiet_check_fires_nothing_and_shows_as_last_checked_quiet(make_bench, home):
    bench = make_bench(FakeLauncher())
    routine = add(
        bench, verdict(home, "c.sh", {"fire": False, "state": {}, "note": ""})
    )

    fire(bench)

    assert bench.ledger.tasks() == []
    assert bench.ledger.list_runs() == []
    assert bench.ledger.home_notices() == []
    assert last_check(bench, routine)["outcome"] == "quiet"


async def test_a_check_that_fires_puts_its_note_in_the_workers_prompt(make_bench, home):
    bench = make_bench(FakeLauncher())
    add(bench, verdict(home, "c.sh", {"fire": True, "state": 1, "note": "3 new mails"}))

    fire(bench)

    [task] = bench.ledger.tasks()
    assert "do the thing" in task.brief
    assert "3 new mails" in task.brief


def test_a_fired_check_still_runs_a_reminder(make_bench, home):
    bench = make_bench(FakeLauncher())
    add(
        bench,
        verdict(home, "c.sh", {"fire": True, "state": 1, "note": "x"}),
        job=RemindJob(title="call"),
    )

    fire(bench)

    [task] = bench.ledger.tasks()
    assert task.name == "call"


def test_a_fired_check_still_runs_a_command_job(make_bench, home):
    bench = make_bench(FakeLauncher())
    marker = home / "ran.txt"
    add(
        bench,
        verdict(home, "c.sh", {"fire": True, "state": 1, "note": "x"}),
        job=CommandJob(script=script(home, "go.sh", f"echo hi > {marker}")),
    )

    fire(bench)
    bench.loop.join()

    assert marker.read_text().strip() == "hi"


def test_the_saved_state_comes_back_to_the_next_check(make_bench, home):
    bench = make_bench(FakeLauncher())
    seen = home / "seen.txt"
    body = (
        f"cat > {seen}.new; cat {seen}.new >> {seen}; echo >> {seen}; "
        """echo '{"fire": false, "state": {"n": 7}, "note": ""}'"""
    )
    routine = add(bench, script(home, "c.sh", body))
    fire(bench)
    again(bench, routine)
    fire(bench)

    lines = seen.read_text().split("\n")
    assert json.loads(lines[1]) == {"n": 7}


def test_state_of_16kb_is_saved_and_larger_state_is_an_error_not_saved(
    make_bench, home
):
    bench = make_bench(FakeLauncher())
    fits = add(
        bench,
        verdict(home, "fits.sh", {"fire": False, "state": "x" * (BIG - 2), "note": ""}),
    )
    too_big = add(
        bench,
        verdict(home, "big.sh", {"fire": False, "state": "x" * (BIG + 1), "note": ""}),
    )

    fire(bench)

    assert last_check(bench, fits)["outcome"] == "quiet"
    assert bench.routines.require(fits.id).check_state == "x" * (BIG - 2)
    assert last_check(bench, too_big)["outcome"] == "error"
    assert bench.routines.require(too_big.id).check_state is None


@pytest.mark.parametrize(
    "body",
    [
        "echo not json",
        "echo '{\"state\": 1}'",  # no fire
        'echo \'{"fire": "yes"}\'',
        "echo '[1]'",
        "echo '{\"fire\": true}'; exit 2",
        "sleep 30",
    ],
)
def test_bad_output_a_failed_exit_or_a_timeout_is_an_error_and_nothing_fires(
    make_bench, home, body, monkeypatch
):
    monkeypatch.setattr("ea.checks.CHECK_TIMEOUT_SECONDS", 0.3)
    bench = make_bench(FakeLauncher())
    routine = add(bench, script(home, "c.sh", body))

    fire(bench)

    assert bench.ledger.tasks() == []
    assert last_check(bench, routine)["outcome"] == "error"


def test_three_errors_in_a_row_raise_a_card_and_two_do_not(make_bench, home):
    bench = make_bench(FakeLauncher())
    routine = add(bench, script(home, "c.sh", "exit 1"))

    for expected_cards in (0, 0, 1):
        again(bench, routine)
        fire(bench)
        assert len(bench.ledger.home_notices()) == expected_cards

    [card] = bench.ledger.home_notices()
    assert routine.name in card.gist


def test_more_errors_update_the_one_card_count_instead_of_adding_cards(
    make_bench, home
):
    bench = make_bench(FakeLauncher())
    routine = add(bench, script(home, "c.sh", "exit 1"))

    for _ in range(5):
        again(bench, routine)
        fire(bench)

    [card] = bench.ledger.home_notices()
    assert card.count == 5


def test_a_good_check_resets_the_error_count(make_bench, home):
    bench = make_bench(FakeLauncher())
    bad = script(home, "bad.sh", "exit 1")
    routine = add(bench, bad)
    for _ in range(2):
        again(bench, routine)
        fire(bench)
    (home / "scripts" / "bad.sh").write_text("#!/bin/sh\necho '{\"fire\": false}'\n")
    again(bench, routine)
    fire(bench)
    (home / "scripts" / "bad.sh").write_text("#!/bin/sh\nexit 1\n")
    for _ in range(2):
        again(bench, routine)
        fire(bench)

    assert bench.ledger.home_notices() == []


def test_the_check_gets_a_read_only_token_and_no_other_secrets(
    make_bench, home, monkeypatch
):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sekret")
    bench = make_bench(FakeLauncher())
    body = f"env > {home}/env.txt; echo '{{\"fire\": false}}'"
    add(bench, script(home, "c.sh", body))

    fire(bench)

    seen = (home / "env.txt").read_text()
    assert "sekret" not in seen
    assert "EA_TOKEN=" in seen


def test_a_read_only_token_reads_but_cannot_write(make_daemon, agent_cli):
    daemon = make_daemon(FakeLauncher())
    ea = agent_cli(daemon, daemon.tokens.issue_read_only("researcher"))

    read = ea("routine", "list")
    write = ea("routine", "add", "--at", "2030-01-02T09:00Z", "--prompt", "p")

    assert read.exit_code == 0, read.output
    assert write.exit_code == exitcodes.NOT_ALLOWED


def test_the_token_ends_with_the_check(make_bench, home):
    bench = make_bench(FakeLauncher())
    add(
        bench,
        script(
            home, "c.sh", f"echo $EA_TOKEN > {home}/tok.txt; echo '{{\"fire\": false}}'"
        ),
    )

    fire(bench)

    token = (home / "tok.txt").read_text().strip()
    assert token
    assert bench.tokens.lookup(token) is None


def test_a_check_script_outside_the_home_is_refused_at_add(make_bench, home, tmp_path):
    bench = make_bench(FakeLauncher())
    outside = tmp_path / "evil.sh"
    outside.write_text("#!/bin/sh\ntrue\n")

    for bad in (str(outside), "../../evil.sh", "scripts/missing.sh"):
        with pytest.raises(Exception) as refused:  # noqa: PT011 - refuse() raises HTTPException
            add(bench, bad)
        assert refused.value.status_code == 422, bad


async def test_run_now_skips_the_check_and_runs_the_job(make_bench, home):
    bench = make_bench(FakeLauncher())
    routine = add(bench, script(home, "c.sh", "exit 1"), seconds=3600)

    assert bench.loop.run_now(routine) is True

    assert len(bench.ledger.tasks()) == 1


# --- through the CLI and a daemon ----------------------------------------------


def test_add_check_and_show_reports_last_checked_quiet(
    make_daemon, agent_cli, tmp_path
):
    clock = ManualClock()
    daemon = make_daemon(FakeLauncher(), clock=clock)
    home = tmp_path / "agents" / "assistant"
    (home / "scripts").mkdir(parents=True)
    rel = verdict(home, "c.sh", {"fire": False, "state": {}, "note": ""})
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    at = clock.at(60).isoformat()
    added = ea("routine", "add", "--json", "--at", at, "--prompt", "p", "--check", rel)
    assert added.exit_code == 0, added.output
    routine_id = json.loads(added.output)["id"]

    clock.advance(60)
    daemon.app.state.routine_loop.wake()

    def shown():
        out = ea("routine", "show", routine_id).output
        return out if "checked" in out else None

    assert "quiet" in wait_for(shown)
    assert daemon.launcher.started == []


def test_add_check_outside_the_home_is_refused_as_usage(make_daemon, agent_cli):
    daemon = make_daemon(FakeLauncher())
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))

    result = ea(
        "routine", "add", "--at", "2030-01-02T09:00Z", "--prompt", "p",
        "--check", "/etc/passwd",
    )  # fmt: skip

    assert result.exit_code == exitcodes.USAGE
