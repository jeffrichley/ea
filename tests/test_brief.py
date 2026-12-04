"""The Home brief: what needs the principal, what is moving, what got done.

Served at `/brief` from the ledger, the asks in threads and the unthreaded notices, and
followed live at `/brief/stream`, which says "changed" whenever the store is written.
"""

import contextlib
import threading

import httpx

from ea.ledger import NewTask, RunEnd
from helpers import ManualClock, sse_events, wait_for

APPROVE = (
    "ask",
    "approval",
    "Email Dr. Okafor to move the appointment",
    "--kind",
    "mail.send",
    "--target",
    "Dr. Okafor's office",
    "--why",
    "Tuesday clashes",
)


def brief(daemon):
    response = daemon.client.get("/brief")
    assert response.status_code == 200
    return response.json()


def agent_task(daemon, name="Read the papers", **fields):
    return daemon.ledger.create(
        NewTask(name=name, assignee="wren", requester="assistant", **fields)
    )


def run_to_end(daemon, task, outcome, error=None):
    run = daemon.ledger.begin_run(task, "task")
    assert run is not None
    daemon.ledger.end_run(run.id, RunEnd(outcome, error_gist=error))
    return run


def fail(daemon, task, outcome="cap_turns", error="the run hit its turn cap"):
    run = run_to_end(daemon, task, outcome, error)
    daemon.ledger.fail(task.id, error)
    return run


def test_an_empty_install_has_an_empty_brief(daemon):
    assert brief(daemon) == {
        "asks": [],
        "held": [],
        "failures": [],
        "notices": [],
        "moving": [],
        "done": [],
        "handled": 0,
        "wakes": [],
    }


def test_an_open_approval_request_needs_the_principal(daemon, agent_cli):
    thread = daemon.store.create_thread("a topic", "assistant")
    session = daemon.tokens.issue("assistant", thread.id)
    assert agent_cli(daemon, session)(*APPROVE).exit_code == 0

    [ask] = brief(daemon)["asks"]

    assert (ask["type"], ask["thread_id"], ask["body"]["state"]) == (
        "approval_request",
        thread.id,
        "open",
    )


def test_an_answered_approval_no_longer_needs_the_principal(daemon, agent_cli):
    thread = daemon.store.create_thread("a topic", "assistant")
    session = daemon.tokens.issue("assistant", thread.id)
    agent_cli(daemon, session)(*APPROVE)
    [ask] = brief(daemon)["asks"]

    daemon.client.post(
        f"/threads/{thread.id}/items/{ask['id']}/answer", json={"decision": "declined"}
    )

    assert brief(daemon)["asks"] == []


def test_an_overdue_approval_still_needs_the_principal(daemon, agent_cli):
    thread = daemon.store.create_thread("a topic", "assistant")
    session = daemon.tokens.issue("assistant", thread.id)
    agent_cli(daemon, session)(*APPROVE, "--needed-by", "2026-01-01T00:00:01Z")
    daemon.app.state.asks.sweep_overdue()

    [ask] = brief(daemon)["asks"]

    assert ask["body"]["state"] == "overdue"


def test_an_ask_filed_without_a_thread_is_a_needs_you_ask_on_home(daemon, agent_cli):
    session = daemon.tokens.issue("assistant", None)
    assert agent_cli(daemon, session)(*APPROVE).exit_code == 0

    brief_now = brief(daemon)

    [ask] = brief_now["asks"]
    assert (ask["type"], ask["body"]["state"], ask["thread_id"]) == (
        "approval_request",
        "open",
        "",
    )
    assert brief_now["held"] == []


def test_an_ask_filed_without_a_needed_by_carries_none_for_home(daemon, agent_cli):
    session = daemon.tokens.issue("assistant", None)
    assert agent_cli(daemon, session)(*APPROVE).exit_code == 0

    [ask] = brief(daemon)["asks"]

    assert ask["body"]["needed_by"] is None


def test_a_task_for_the_principal_is_held(daemon):
    daemon.ledger.create(
        NewTask(
            name="Sign the lease",
            assignee="principal",
            requester="assistant",
            due=daemon.store.now(),
        )
    )

    assert [t["name"] for t in brief(daemon)["held"]] == ["Sign the lease"]


def test_a_capped_run_is_a_failure_naming_what_failed(daemon):
    task = agent_task(daemon)
    fail(daemon, task)

    [failure] = brief(daemon)["failures"]

    assert failure["task"]["name"] == "Read the papers"
    assert failure["outcome"] == "cap_turns"
    assert failure["what"]


def test_a_task_the_agent_blocked_itself_is_not_a_failure(daemon):
    task = agent_task(daemon)
    run_to_end(daemon, task, "blocked")
    daemon.ledger.block(task, "waiting for the dates")

    assert brief(daemon)["failures"] == []


def test_a_failed_task_leaves_the_brief_once_it_is_cancelled(daemon):
    task = agent_task(daemon)
    fail(daemon, task, "error", "the run ended in error")

    daemon.ledger.cancel(daemon.ledger.require(task.id))

    assert brief(daemon)["failures"] == []


def test_a_dismissed_failure_leaves_the_brief_and_the_task_is_untouched(daemon):
    task = agent_task(daemon)
    fail(daemon, task)

    response = daemon.client.post(f"/brief/failures/{task.id}/seen")

    assert response.status_code == 200
    assert brief(daemon)["failures"] == []
    assert daemon.ledger.require(task.id).status == "blocked"
    assert daemon.ledger.require(task.id).block_reason is not None


def test_dismissing_a_task_that_has_not_failed_is_refused(daemon):
    task = agent_task(daemon)

    assert daemon.client.post(f"/brief/failures/{task.id}/seen").status_code == 404


def test_an_unthreaded_notice_needs_the_principal_until_seen(daemon):
    notice = daemon.ledger.add_notice("assistant", "The lease expired", urgent=True)

    [shown] = brief(daemon)["notices"]
    assert (shown["id"], shown["gist"], shown["urgent"]) == (
        notice.id,
        "The lease expired",
        True,
    )
    assert daemon.client.post(f"/brief/notices/{notice.id}/seen").status_code == 200
    assert brief(daemon)["notices"] == []


def test_marking_an_unknown_notice_seen_is_refused(daemon):
    assert daemon.client.post("/brief/notices/nope/seen").status_code == 404


def test_a_threaded_notice_is_not_on_home(daemon):
    thread = daemon.store.create_thread("a topic", "assistant")
    daemon.ledger.add_notice(
        "assistant", "in a thread", urgent=False, thread_id=thread.id
    )

    assert brief(daemon)["notices"] == []


def test_a_notice_about_a_failed_task_is_not_shown_twice(daemon):
    task = agent_task(daemon)
    fail(daemon, task)
    daemon.ledger.add_notice(
        "assistant", "Wren's run hit its cap", urgent=False, task_id=task.id
    )

    shown = brief(daemon)

    assert len(shown["failures"]) == 1
    assert shown["notices"] == []


def test_running_and_waiting_work_is_moving(daemon):
    running = agent_task(daemon, "Read the papers")
    daemon.ledger.begin_run(running, "task")
    agent_task(daemon, "Write it up", blocked_by=[running.id])

    names = {t["name"]: t["status"] for t in brief(daemon)["moving"]}

    assert names == {"Read the papers": "running", "Write it up": "open"}


def test_an_ask_and_a_principal_task_are_not_moving_work(daemon):
    daemon.ledger.create(
        NewTask(
            name="Sign the lease",
            assignee="principal",
            requester="assistant",
            due=daemon.store.now(),
        )
    )

    assert brief(daemon)["moving"] == []


def test_finished_work_is_done_newest_first_with_its_result(daemon):
    first = agent_task(daemon, "Read the papers")
    second = agent_task(daemon, "Write it up")
    daemon.ledger.done(first, "Six papers read", [])
    daemon.ledger.done(second, "Draft sent", [])

    done = brief(daemon)["done"]

    assert [(t["name"], t["result_gist"]) for t in done] == [
        ("Write it up", "Draft sent"),
        ("Read the papers", "Six papers read"),
    ]


def test_the_handled_count_covers_the_last_day_only(make_daemon):
    clock = ManualClock()
    daemon = make_daemon(clock=clock)
    old = agent_task(daemon, "Read the papers")
    daemon.ledger.done(old, "Six papers read", [])
    clock.advance(25 * 3600)
    recent = agent_task(daemon, "Write it up")
    daemon.ledger.done(recent, "Draft sent", [])

    shown = brief(daemon)

    assert shown["handled"] == 1
    assert len(shown["done"]) == 2  # the list still shows older work


def test_a_cancelled_task_is_not_done(daemon):
    task = agent_task(daemon)
    daemon.ledger.cancel(task)

    assert brief(daemon)["done"] == []


def follow(daemon, seen):
    """Follow /brief/stream on a thread, appending each event's name to `seen`."""

    def read():
        with contextlib.suppress(httpx.HTTPError):  # the daemon stops with the test
            with (
                httpx.Client(base_url=daemon.url, timeout=10) as client,
                client.stream("GET", "/brief/stream") as response,
            ):
                for event, _, _ in sse_events(response.iter_lines()):
                    seen.append(event)

    threading.Thread(target=read, daemon=True).start()


def test_the_stream_says_changed_when_the_ledger_changes(daemon):
    seen: list[str] = []
    follow(daemon, seen)
    wait_for(lambda: "hello" in seen)

    agent_task(daemon)

    wait_for(lambda: "changed" in seen)
