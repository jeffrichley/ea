"""Reminders: a routine whose job puts a task for the principal on the ledger and pushes."""

import json

import pytest

from ea import exitcodes
from ea.launcher import FakeLauncher
from ea.store import PushSubscription
from helpers import ManualClock, wait_for

AT = "2026-01-01T01:00Z"
DUE = "2026-01-01T01:00:00+00:00"


@pytest.fixture
def clock():
    return ManualClock()


@pytest.fixture
def reminding(make_daemon, agent_cli, clock):
    """`ea` run as the Assistant against a daemon whose clock the test moves."""
    daemon = make_daemon(FakeLauncher(), clock=clock)
    thread = daemon.store.create_thread("a topic", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    ea.daemon = daemon
    return ea


def remind(ea, title="call the plumber", at=AT):
    result = ea("routine", "add", "--json", "--at", at, "--remind", title)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def fire(ea, clock, seconds=3600):
    clock.advance(seconds)
    ea.daemon.app.state.routine_loop.wake()
    wait_for(lambda: ea.daemon.ledger.list_runs())  # the last thing a fire writes


def test_add_remind_makes_a_one_shot_reminder_routine(reminding):
    routine = remind(reminding)

    assert routine["job"] == {"type": "remind", "title": "call the plumber"}
    assert routine["trigger"]["type"] == "at"
    assert routine["next_fire_at"] == DUE


def test_a_routine_is_a_prompt_or_a_reminder_not_both_nor_neither(reminding):
    both = reminding("routine", "add", "--at", AT, "--prompt", "x", "--remind", "y")
    neither = reminding("routine", "add", "--at", AT)

    assert both.exit_code == exitcodes.USAGE
    assert neither.exit_code == exitcodes.USAGE


def test_a_reminder_has_no_output_and_refuses_one(reminding):
    routine = remind(reminding)
    given = reminding("routine", "add", "--at", AT, "--remind", "y", "--output", "new")

    assert routine["output"] == {"type": "none"}
    assert given.exit_code == exitcodes.USAGE
    assert "--output" in given.output


def test_at_fire_a_task_for_the_principal_is_due_at_the_fire_time(reminding, clock):
    routine = remind(reminding)

    fire(reminding, clock)

    [task] = reminding.daemon.ledger.tasks()
    assert (task.name, task.assignee) == ("call the plumber", "principal")
    assert (task.due, task.routine_id) == (DUE, routine["id"])
    assert task.status == "open"


def test_the_reminder_task_shows_on_home_as_needing_the_principal(reminding, clock):
    remind(reminding)

    fire(reminding, clock)

    brief = reminding.daemon.client.get("/brief").json()
    assert [t["name"] for t in brief["held"]] == ["call the plumber"]


def test_at_fire_one_high_urgency_push_opens_home(reminding, clock):
    reminding.daemon.store.add_push_subscription(
        PushSubscription("https://push.example/1", "k", "a")
    )
    remind(reminding)

    fire(reminding, clock)

    wait_for(lambda: reminding.daemon.sender.sent)
    [(_, message)] = reminding.daemon.sender.sent
    assert (message.urgency, message.url) == ("high", "#/home")
    assert "call the plumber" in message.body


def test_a_reminder_starts_no_session_and_records_its_fire_as_a_reminder_run(
    reminding, clock
):
    remind(reminding)

    fire(reminding, clock)

    daemon = reminding.daemon
    assert daemon.launcher.started == []
    [run] = daemon.ledger.list_runs()
    assert (run.kind, run.agent, run.outcome) == ("reminder", "assistant", "ok")
    assert run.task_id == daemon.ledger.tasks()[0].id


def reminds(ea, *schedule):
    result = ea("routine", "add", "--json", *schedule, "--remind", "stretch")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def fire_nth(ea, clock, seconds, runs):
    clock.advance(seconds)
    ea.daemon.app.state.routine_loop.wake()
    wait_for(lambda: len(ea.daemon.ledger.list_runs()) == runs)
    # A reminder's fire is claimed after its run is written, from the clock's time then:
    # wait for the claim, or the next advance lands inside this pass.
    wait_for(lambda: not ea.daemon.app.state.routines.due())


@pytest.mark.parametrize(
    "schedule",
    [
        ("--every", "1h"),
        ("--cron", "0 * * * *"),
        ("--silence", "task.done", "--for", "1d"),
    ],
)
def test_a_repeating_reminder_puts_a_task_for_the_principal_at_each_fire(
    reminding, clock, schedule
):
    reminds(reminding, *schedule)
    day = 24 * 3600

    fire_nth(reminding, clock, 2 * day, 1)
    fire_nth(reminding, clock, day, 2)

    tasks = reminding.daemon.ledger.tasks()
    assert [t.assignee for t in tasks] == ["principal", "principal"]
    assert len({t.due for t in tasks}) == 2  # one task for each slot, never doubled


def test_a_reminder_run_by_hand_does_not_swallow_its_scheduled_fire(reminding, clock):
    routine = reminds(reminding, "--every", "1h")

    assert reminding("routine", "run", routine["id"]).exit_code == 0
    wait_for(lambda: len(reminding.daemon.ledger.list_runs()) == 1)
    fire_nth(reminding, clock, 3600, 2)

    assert len(reminding.daemon.ledger.tasks()) == 2


def test_a_crash_between_claiming_the_fire_and_running_it_still_reminds_once(
    make_bench, monkeypatch
):
    from ea.routine_jobs import RemindJob
    from ea.routine_triggers import AtTrigger
    from ea.routines import NewRoutine

    bench = make_bench()
    bench.routines.create(
        NewRoutine(
            owner="assistant",
            trigger=AtTrigger(at=bench.clock.at(60)),
            job=RemindJob(title="call the plumber"),
        )
    )
    bench.clock.advance(60)

    def crash(routine):
        raise SystemExit("the daemon died")

    real_claim = bench.routines.claim_fire
    monkeypatch.setattr(bench.routines, "claim_fire", crash)
    with pytest.raises(SystemExit):
        bench.loop.fire_due()
    monkeypatch.setattr(bench.routines, "claim_fire", real_claim)

    bench.loop.fire_due()  # the restarted daemon
    bench.loop.fire_due()

    assert [t.name for t in bench.ledger.tasks()] == ["call the plumber"]
    assert len(bench.ledger.list_runs()) == 1
