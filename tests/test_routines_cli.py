"""`ea routine ...` through the CLI against a real daemon on a temp store."""

import json

import pytest

from ea import exitcodes
from ea.launcher import FakeLauncher, Hang, TextDelta
from helpers import ManualClock, wait_for


@pytest.fixture
def assistant(daemon, agent_cli):
    """`ea` run as the Assistant, inside a thread it holds; also `.thread`."""
    thread = daemon.store.create_thread("a topic", "assistant")
    session = daemon.tokens.issue("assistant", thread.id)
    run = agent_cli(daemon, session)
    run.thread = thread
    return run


def add(ea, *args):
    result = ea("routine", "add", "--json", *args)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_add_makes_a_routine_owned_by_the_calling_agent_in_its_thread(assistant):
    routine = add(
        assistant, "--at", "2030-01-02T09:00Z", "--prompt", "call the plumber back"
    )

    assert routine["owner"] == "assistant"
    assert routine["thread_id"] == assistant.thread.id
    assert routine["trigger"]["type"] == "at"
    assert routine["job"] == {
        "type": "run",
        "prompt": "call the plumber back",
        "playbook": None,
        "max_turns": None,
        "max_seconds": None,
    }
    assert routine["output"]["type"] == "thread"
    assert routine["state"] == "active"
    assert routine["next_fire_at"] == "2030-01-02T09:00:00+00:00"


def test_list_shows_routines_and_show_one_by_id(assistant):
    first = add(assistant, "--at", "2030-01-02T09:00Z", "--prompt", "one")
    add(assistant, "--at", "2030-01-03T09:00Z", "--prompt", "two")

    listed = json.loads(assistant("routine", "list", "--json").output)
    shown = json.loads(assistant("routine", "show", first["id"], "--json").output)

    assert [r["job"]["prompt"] for r in listed] == ["one", "two"]
    assert shown == {**first, "runs": []}


def test_rm_removes_a_routine(assistant):
    routine = add(assistant, "--at", "2030-01-02T09:00Z", "--prompt", "one")

    assert assistant("routine", "rm", routine["id"]).exit_code == 0

    assert json.loads(assistant("routine", "list", "--json").output) == []
    assert assistant("routine", "show", routine["id"]).exit_code == exitcodes.FAILED


def test_a_prompt_over_500_characters_is_refused_as_usage(assistant):
    result = assistant(
        "routine", "add", "--at", "2030-01-02T09:00Z", "--prompt", "x" * 501
    )

    assert result.exit_code == exitcodes.USAGE


def test_a_time_that_is_not_a_time_is_refused_as_usage(assistant):
    result = assistant("routine", "add", "--at", "tuesday-ish", "--prompt", "x")

    assert result.exit_code == exitcodes.USAGE


def test_only_the_owner_or_the_assistant_removes_a_routine(
    daemon, agent_cli, assistant
):
    routine = add(assistant, "--at", "2030-01-02T09:00Z", "--prompt", "one")
    other = agent_cli(daemon, daemon.tokens.issue("researcher", assistant.thread.id))
    own = add(other, "--at", "2030-01-02T09:00Z", "--prompt", "mine")

    assert other("routine", "rm", routine["id"]).exit_code == exitcodes.NOT_ALLOWED
    assert assistant("routine", "rm", own["id"]).exit_code == 0


def test_a_routine_added_through_the_cli_fires_into_a_worker_session(
    make_daemon, agent_cli
):
    clock = ManualClock()
    box = {}

    def finish(_request):  # a run that finishes its task is not a failed one
        [task] = box["daemon"].ledger.tasks()
        box["daemon"].ledger.done(task, "watered", [])
        return [TextDelta("done")]

    daemon = box["daemon"] = make_daemon(FakeLauncher(finish), clock=clock)
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    routine = add(ea, "--at", "2026-01-01T01:00Z", "--prompt", "water the plants")

    clock.advance(3600)
    daemon.app.state.routine_loop.wake()

    wait_for(lambda: daemon.launcher.started)
    [request] = daemon.launcher.started
    assert request.agent == "assistant"
    assert "water the plants" in request.prompt
    [task] = daemon.ledger.tasks()
    assert (task.routine_id, task.thread_id) == (routine["id"], thread.id)
    assert (
        json.loads(ea("routine", "show", routine["id"], "--json").output)["state"]
        == "spent"
    )


def test_pause_holds_a_routine_and_show_says_who_paused_it(assistant):
    routine = add(assistant, "--at", "2030-01-02T09:00Z", "--prompt", "one")

    assert assistant("routine", "pause", routine["id"]).exit_code == 0

    shown = json.loads(assistant("routine", "show", routine["id"], "--json").output)
    assert shown["state"] == "paused"
    assert "assistant" in shown["pause_reason"]
    text = assistant("routine", "show", routine["id"]).output
    assert "paused by assistant" in text


def test_resume_makes_a_paused_routine_active_again(assistant):
    routine = add(assistant, "--at", "2030-01-02T09:00Z", "--prompt", "one")
    assistant("routine", "pause", routine["id"])

    assert assistant("routine", "resume", routine["id"]).exit_code == 0

    shown = json.loads(assistant("routine", "show", routine["id"], "--json").output)
    assert (shown["state"], shown["pause_reason"]) == ("active", None)


def test_pausing_a_paused_routine_and_resuming_an_active_one_are_refused(assistant):
    routine = add(assistant, "--at", "2030-01-02T09:00Z", "--prompt", "one")

    assert (
        assistant("routine", "resume", routine["id"]).exit_code
        == exitcodes.NEEDS_DECISION
    )
    assistant("routine", "pause", routine["id"])
    assert (
        assistant("routine", "pause", routine["id"]).exit_code
        == exitcodes.NEEDS_DECISION
    )


def test_only_the_owner_or_the_assistant_controls_a_routine(
    daemon, agent_cli, assistant
):
    routine = add(assistant, "--at", "2030-01-02T09:00Z", "--prompt", "one")
    other = agent_cli(daemon, daemon.tokens.issue("researcher", assistant.thread.id))

    for verb in ("pause", "resume", "run"):
        assert other("routine", verb, routine["id"]).exit_code == exitcodes.NOT_ALLOWED


def test_run_fires_now_and_leaves_the_next_scheduled_fire(make_daemon, agent_cli):
    clock = ManualClock()
    daemon = make_daemon(FakeLauncher(lambda r: [TextDelta("done")]), clock=clock)
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    routine = add(ea, "--at", "2030-01-02T09:00Z", "--prompt", "water the plants")

    assert ea("routine", "run", routine["id"]).exit_code == 0

    wait_for(lambda: daemon.launcher.started)
    shown = json.loads(ea("routine", "show", routine["id"], "--json").output)
    assert shown["next_fire_at"] == routine["next_fire_at"]
    assert shown["state"] == "active"


def test_run_while_the_last_run_is_going_is_skipped_and_show_lists_the_skip(
    make_daemon, agent_cli
):
    daemon = make_daemon(FakeLauncher(lambda r: [Hang()]))
    thread = daemon.store.create_thread("a topic", "assistant")
    assistant = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    routine = add(assistant, "--at", "2030-01-02T09:00Z", "--prompt", "one")
    assistant("routine", "run", routine["id"])
    wait_for(lambda: daemon.launcher.started)  # its session hangs: still going

    result = assistant("routine", "run", routine["id"])

    assert result.exit_code == exitcodes.NEEDS_DECISION
    assert len(daemon.ledger.tasks()) == 1
    shown = json.loads(assistant("routine", "show", routine["id"], "--json").output)
    assert len(shown["skips"]) == 1
    assert "skipped" in assistant("routine", "show", routine["id"]).output
