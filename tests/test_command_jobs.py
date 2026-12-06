"""Command jobs: real scripts in temp homes, fired by the loop, with no model.

The CLI side (`ea routine add --command`) is covered at the bottom through a daemon.
"""

import json

import pytest
from fastapi import HTTPException

from ea import exitcodes
from ea.launcher import FakeLauncher
from ea.routine_jobs import CommandJob
from ea.routine_triggers import AtTrigger
from ea.routines import NewRoutine
from ea.store import ACTIVE
from helpers import ManualClock, script, wait_for

OWNER = "researcher"


@pytest.fixture
def home(tmp_path):
    path = tmp_path / "agents" / OWNER
    (path / "scripts").mkdir(parents=True)
    return path


def add_command(bench, rel, seconds=60, timeout=None):
    job = (
        CommandJob(script=rel)
        if timeout is None
        else CommandJob(script=rel, timeout=timeout)
    )
    return bench.routines.create(
        NewRoutine(owner=OWNER, trigger=AtTrigger(at=bench.clock.at(seconds)), job=job)
    )


def fire(bench):
    bench.clock.advance(60)
    bench.loop.fire_due()
    bench.loop.join()


def test_a_command_job_runs_its_script_and_records_a_command_run(make_bench, home):
    bench = make_bench(FakeLauncher())
    marker = home / "ran.txt"
    add_command(bench, script(home, "go.sh", f"echo hi > {marker}"))

    fire(bench)

    assert marker.read_text().strip() == "hi"
    [run] = bench.ledger.list_runs()
    assert (run.kind, run.agent, run.outcome) == ("command", OWNER, "ok")
    assert run.ended_at is not None
    assert run.error_gist is None


def test_a_command_job_starts_no_session_and_makes_no_task(make_bench, home):
    bench = make_bench(FakeLauncher())
    add_command(bench, script(home, "go.sh", "true"))

    fire(bench)

    assert bench.launcher.started == []
    assert bench.ledger.tasks() == []


def test_a_script_runs_in_the_owners_home_with_no_secrets(
    make_bench, home, monkeypatch
):
    monkeypatch.setenv("EA_TOKEN", "sekret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sekret")
    monkeypatch.setenv("GITHUB_TOKEN", "sekret")
    bench = make_bench(FakeLauncher())
    add_command(bench, script(home, "env.sh", "pwd > where.txt; env > env.txt"))

    fire(bench)

    assert (home / "where.txt").read_text().strip() == str(home.resolve())
    seen = (home / "env.txt").read_text()
    assert "sekret" not in seen
    assert f"EA_AGENT={OWNER}" in seen


def test_a_non_zero_exit_records_an_error_run_and_the_one_shot_waits_for_a_retry(
    make_bench, home
):
    bench = make_bench(FakeLauncher())
    routine = add_command(bench, script(home, "bad.sh", "echo boom >&2; exit 3"))

    fire(bench)

    [run] = bench.ledger.list_runs()
    assert run.outcome == "error"
    assert "boom" in run.error_gist
    assert routine.state == "active"  # a failed one-shot waits for its retry


def test_a_timeout_records_a_timeout_run(make_bench, home):
    bench = make_bench(FakeLauncher())
    add_command(bench, script(home, "slow.sh", "sleep 30"), timeout=0.3)

    fire(bench)

    [run] = bench.ledger.list_runs()
    assert run.outcome == "timeout"


def test_a_script_that_works_raises_no_card(make_bench, home):
    bench = make_bench(FakeLauncher())
    add_command(bench, script(home, "ok.sh", "exit 0"))

    fire(bench)

    assert bench.ledger.home_notices() == []


def test_a_script_outside_the_home_is_refused_at_add(make_bench, home, tmp_path):
    bench = make_bench(FakeLauncher())
    outside = tmp_path / "evil.sh"
    outside.write_text("#!/bin/sh\ntrue\n")
    (home / "link.sh").symlink_to(outside)

    for bad in (str(outside), "../../evil.sh", "link.sh", "scripts/missing.sh"):
        with pytest.raises(HTTPException) as refused:
            add_command(bench, bad)
        assert refused.value.status_code == 422, bad


# --- through the CLI and a daemon ----------------------------------------------


@pytest.fixture
def assistant(daemon, agent_cli):
    thread = daemon.store.create_thread("a topic", "assistant")
    session = daemon.tokens.issue("assistant", thread.id)
    run = agent_cli(daemon, session)
    run.thread = thread
    return run


def test_add_command_makes_a_command_routine(assistant, tmp_path):
    home = tmp_path / "agents" / "assistant"
    (home / "scripts").mkdir(parents=True)
    rel = script(home, "x.sh", "true")

    result = assistant(
        "routine", "add", "--json", "--at", "2030-01-02T09:00Z", "--command", rel
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["job"]["type"] == "command"


def test_add_command_outside_the_home_is_refused_as_usage(assistant):
    result = assistant(
        "routine", "add", "--at", "2030-01-02T09:00Z", "--command", "/etc/passwd"
    )

    assert result.exit_code == exitcodes.USAGE


def test_add_needs_exactly_one_of_prompt_and_command(assistant):
    neither = assistant("routine", "add", "--at", "2030-01-02T09:00Z")
    both = assistant(
        "routine", "add", "--at", "2030-01-02T09:00Z", "--prompt", "p", "--command", "c"
    )

    assert neither.exit_code == exitcodes.USAGE
    assert both.exit_code == exitcodes.USAGE


def test_a_failing_command_routine_shows_on_homes_brief_through_the_daemon(
    make_daemon, agent_cli, tmp_path
):
    clock = ManualClock()
    daemon = make_daemon(FakeLauncher(), clock=clock)
    home = tmp_path / "agents" / "assistant"
    (home / "scripts").mkdir(parents=True)
    rel = script(home, "bad.sh", "echo nope >&2; exit 1")
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    at = clock.at(60).isoformat()
    added = ea("routine", "add", "--json", "--at", at, "--command", rel)
    assert added.exit_code == 0, added.output
    name = json.loads(added.output)["name"]
    routines = daemon.app.state.routines
    routine_id = json.loads(added.output)["id"]

    clock.advance(60)
    daemon.app.state.routine_loop.wake()

    for ran, minutes in enumerate((1, 5, 15), start=1):  # the retries, then a card
        # The count is written before the retry is scheduled (from the clock's time
        # then): wait for the retry, or the clock moves under it.
        wait_for(
            lambda ran=ran: (
                (r := routines.require(routine_id)).consecutive_failures == ran
                and r.state == ACTIVE
            )
        )
        clock.advance(minutes * 60)
        daemon.app.state.routine_loop.wake()
    wait_for(lambda: daemon.client.get("/brief").json()["notices"])
    [card] = daemon.client.get("/brief").json()["notices"]
    assert name in card["gist"]
    assert daemon.launcher.started == []


def test_a_command_job_does_not_overlap_itself(daemon, agent_cli, tmp_path):
    home = tmp_path / "agents" / "assistant"
    (home / "scripts").mkdir(parents=True)
    rel = script(
        home,
        "slow.sh",
        "while [ ! -f release ]; do sleep 0.02; done; echo x >> runs.txt",
    )
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    added = ea(
        "routine", "add", "--json", "--at", "2030-01-02T09:00Z", "--command", rel,
        "--timeout", "10",
    )  # fmt: skip
    routine = json.loads(added.output)

    first = ea("routine", "run", routine["id"])
    second = ea("routine", "run", routine["id"])  # the first is still going
    (home / "release").touch()
    wait_for(lambda: len(daemon.ledger.list_runs()) == 1)

    assert first.exit_code == 0
    assert second.exit_code == exitcodes.NEEDS_DECISION
    assert (home / "runs.txt").read_text() == "x\n"
    shown = json.loads(ea("routine", "show", routine["id"], "--json").output)
    assert len(shown["skips"]) == 1


def run_command_routine(daemon, agent_cli, tmp_path, body, *output):
    """A command routine of the Assistant, run now; returns `ea`, its thread, the shown routine."""
    home = tmp_path / "agents" / "assistant"
    (home / "scripts").mkdir(parents=True, exist_ok=True)
    rel = script(home, "say.sh", body)
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    added = ea(
        "routine",
        "add",
        "--json",
        "--at",
        "2030-01-02T09:00Z",
        "--command",
        rel,
        *output,
    )
    routine = json.loads(added.output)
    assert ea("routine", "run", routine["id"]).exit_code == 0

    def shown():
        return json.loads(ea("routine", "show", routine["id"], "--json").output)

    wait_for(lambda: [r for r in shown()["runs"] if r["delivery"]])
    return thread, shown()


def messages(daemon, thread):
    return [i for i in daemon.store.list_items(thread.id) if i.type == "message"]


def test_a_command_jobs_output_is_delivered_to_the_routines_output(
    daemon, agent_cli, tmp_path
):
    thread, shown = run_command_routine(daemon, agent_cli, tmp_path, "echo boiler ok")

    assert [r["delivery"] for r in shown["runs"]] == ["delivered"]
    assert [i.gist for i in messages(daemon, thread)] == ["boiler ok"]


def test_a_command_job_that_prints_nothing_is_quiet_and_none_posts_nothing(
    daemon, agent_cli, tmp_path
):
    thread, quiet = run_command_routine(daemon, agent_cli, tmp_path, "true")
    _, none = run_command_routine(
        daemon, agent_cli, tmp_path, "echo hi", "--output", "none"
    )

    assert [r["delivery"] for r in quiet["runs"]] == ["quiet"]
    assert [r["delivery"] for r in none["runs"]] == ["none"]
    assert messages(daemon, thread) == []
