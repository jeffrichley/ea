"""Web push: who is reached, by what, and how urgently. The sender is a fake that
records instead of sending; the daemon is real on a temp store."""

import base64
import contextlib
import threading

import httpx

from ea.launcher import FakeLauncher, TextDelta
from ea.ledger import NewTask
from helpers import run_ea, wait_for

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
CHOOSE = (
    "ask",
    "choice",
    "Which venue?",
    "--option",
    "Hall | big",
    "--option",
    "Pub | small",
    "--recommend",
    "1",
)
DEVICE = {
    "endpoint": "https://push.example/device-1",
    "keys": {"p256dh": "k", "auth": "a"},
}


def subscribe(daemon, device=DEVICE):
    response = daemon.client.post("/push/subscriptions", json=device)
    assert response.status_code == 201
    return device["endpoint"]


def ask_session(daemon):
    thread = daemon.store.create_thread("a topic", "assistant")
    return thread, daemon.tokens.issue("assistant", thread.id)


def open_brief_stream(daemon):
    """Hold the PWA's brief stream open, as an open PWA does; returns a closer."""
    stop = threading.Event()
    opened = threading.Event()

    def hold():
        with (
            contextlib.suppress(httpx.HTTPError),
            httpx.stream("GET", f"{daemon.url}/brief/stream", timeout=None) as response,
        ):
            for line in response.iter_lines():
                if line.startswith("event: hello"):
                    opened.set()
                if stop.is_set():
                    break

    threading.Thread(target=hold, daemon=True).start()
    assert opened.wait(5)
    return stop.set


# --- the daemon's own keys ------------------------------------------------------


def test_the_daemon_makes_its_vapid_key_once_and_keeps_it(daemon):
    first = daemon.client.get("/push/key").json()["public_key"]
    second = daemon.client.get("/push/key").json()["public_key"]

    assert first == second
    raw = base64.urlsafe_b64decode(first + "=" * (-len(first) % 4))
    assert (len(raw), raw[0]) == (65, 4)  # an uncompressed P-256 point


def test_the_vapid_key_survives_a_restart(make_daemon, tmp_path):
    key = make_daemon().client.get("/push/key").json()["public_key"]

    again = make_daemon().client.get("/push/key").json()["public_key"]

    assert again == key


# --- opting in and out ----------------------------------------------------------


def test_a_device_that_opted_out_is_no_longer_pushed(daemon, agent_cli):
    endpoint = subscribe(daemon)
    _, session = ask_session(daemon)
    daemon.client.post("/push/subscriptions/remove", json={"endpoint": endpoint})

    agent_cli(daemon, session)(*APPROVE)

    assert daemon.pushed() == []


def test_subscribing_again_does_not_double_push(daemon, agent_cli):
    subscribe(daemon)
    subscribe(daemon)
    _, session = ask_session(daemon)

    agent_cli(daemon, session)(*APPROVE)

    assert len(daemon.pushed()) == 1


def test_every_subscribed_device_is_pushed(daemon, agent_cli):
    subscribe(daemon)
    subscribe(daemon, {**DEVICE, "endpoint": "https://push.example/device-2"})
    _, session = ask_session(daemon)

    agent_cli(daemon, session)(*APPROVE)
    daemon.pushed()

    assert {s.endpoint for s, _ in daemon.sender.sent} == {
        "https://push.example/device-1",
        "https://push.example/device-2",
    }


def test_a_device_the_push_service_reports_gone_is_forgotten(daemon, agent_cli):
    endpoint = subscribe(daemon)
    daemon.sender.gone.add(endpoint)
    _, session = ask_session(daemon)

    agent_cli(daemon, session)(*APPROVE)
    daemon.pushed()

    assert daemon.store.push_subscriptions() == []


def test_a_sender_that_fails_does_not_break_the_post(daemon, agent_cli):
    subscribe(daemon)

    class Broken:
        def send(self, sub, message):
            raise RuntimeError("push service down")

    daemon.app.state.push._sender = Broken()
    _, session = ask_session(daemon)

    result = agent_cli(daemon, session)(*APPROVE)

    assert result.exit_code == 0
    daemon.app.state.push.drain()


# --- what is pushed -------------------------------------------------------------


def test_an_approval_request_is_pushed_with_its_gist(daemon, agent_cli):
    subscribe(daemon)
    thread, session = ask_session(daemon)

    agent_cli(daemon, session)(*APPROVE)

    [message] = daemon.pushed()
    [item] = daemon.store.list_items(thread.id)
    assert message.body == item.gist
    assert message.url == f"#/threads/{thread.id}"


def test_a_choice_is_pushed(daemon, agent_cli):
    subscribe(daemon)
    _, session = ask_session(daemon)

    agent_cli(daemon, session)(*CHOOSE)

    assert len(daemon.pushed()) == 1


def test_an_ask_filed_without_a_thread_is_still_pushed(daemon, agent_cli):
    subscribe(daemon)
    session = daemon.tokens.issue("assistant", None)

    agent_cli(daemon, session)(*APPROVE)

    [message] = daemon.pushed()
    assert message.url == "#/home"


def test_an_agent_opened_threads_first_item_is_pushed(daemon, agent_cli):
    subscribe(daemon)
    task = daemon.ledger.create(
        NewTask(name="report", assignee="researcher", requester="assistant")
    )
    worker = daemon.tokens.issue("researcher", None, task.id)

    agent_cli(daemon, worker)("thread", "open", "Need a decision on the venue")

    [message] = daemon.pushed()
    assert message.body == "Need a decision on the venue"


def test_a_failed_run_in_a_thread_is_pushed(make_daemon):
    def crash(request):
        raise RuntimeError("the worker crashes")

    daemon = make_daemon(FakeLauncher(crash))
    subscribe(daemon)
    thread = daemon.store.create_thread("a topic", "assistant")
    daemon.ledger.create(
        NewTask(
            name="report",
            assignee="researcher",
            requester="assistant",
            thread_id=thread.id,
        )
    )

    wait_for(lambda: daemon.ledger.list_notices("assistant"))

    [message] = daemon.pushed()
    assert "report" in message.body


def test_a_failed_run_with_no_thread_is_pushed(make_daemon):
    def crash(request):
        raise RuntimeError("the worker crashes")

    daemon = make_daemon(FakeLauncher(crash))
    subscribe(daemon)
    daemon.ledger.create(
        NewTask(name="report", assignee="researcher", requester="assistant")
    )

    wait_for(lambda: daemon.ledger.list_notices("assistant"))

    [message] = daemon.pushed()
    assert "report" in message.body


def test_a_task_an_agent_blocked_itself_is_not_pushed(make_daemon):
    def block(request):
        run_ea(request, "task", "block", "report", "--reason", "need the dates")
        return [TextDelta("blocked")]

    daemon = make_daemon(FakeLauncher(block))
    subscribe(daemon)
    daemon.ledger.create(
        NewTask(name="report", assignee="researcher", requester="assistant")
    )

    wait_for(lambda: daemon.ledger.list_notices("assistant"))

    assert daemon.pushed() == []


def test_progress_is_never_pushed(daemon, agent_cli):
    subscribe(daemon)
    thread, session = ask_session(daemon)

    result = agent_cli(daemon, session)(
        "post", "progress", "--task", "report", "halfway through"
    )

    assert result.exit_code == 0, result.output
    assert daemon.store.list_items(thread.id)[0].type == "progress"
    assert daemon.pushed() == []


def test_an_event_that_is_not_a_failure_is_never_pushed(daemon):
    subscribe(daemon)
    thread = daemon.store.create_thread("a topic", "assistant")

    daemon.app.state.sessions.append(
        thread.id, "event", "holder changed", {"kind": "holder_changed"}, "daemon"
    )

    assert daemon.pushed() == []


def test_a_task_blocked_event_is_not_a_failure(daemon):
    subscribe(daemon)
    thread = daemon.store.create_thread("a topic", "assistant")

    daemon.app.state.sessions.append(
        thread.id, "event", "report is blocked", {"kind": "task_blocked"}, "daemon"
    )

    assert daemon.pushed() == []


def test_the_principals_own_message_is_never_pushed(daemon):
    subscribe(daemon)
    thread = daemon.store.create_thread("a topic", "assistant")

    daemon.client.post(f"/threads/{thread.id}/messages", json={"text": "hello"})

    assert [m for m in daemon.pushed() if m.body == "hello"] == []


# --- holder messages: only when the PWA is not open ------------------------------


def holder_reply(make_daemon):
    return make_daemon(FakeLauncher(lambda request: [TextDelta("Here is the answer")]))


def test_a_holder_message_is_pushed_when_the_pwa_is_not_open(make_daemon):
    daemon = holder_reply(make_daemon)
    subscribe(daemon)
    thread = daemon.store.create_thread("a topic", "assistant")

    daemon.client.post(f"/threads/{thread.id}/messages", json={"text": "hello"})
    wait_for(lambda: len(daemon.store.list_items(thread.id)) == 2)

    assert [m.body for m in daemon.pushed()] == ["Here is the answer"]


def test_a_holder_message_is_not_pushed_while_the_pwa_is_open(make_daemon):
    daemon = holder_reply(make_daemon)
    subscribe(daemon)
    thread = daemon.store.create_thread("a topic", "assistant")
    close = open_brief_stream(daemon)

    daemon.client.post(f"/threads/{thread.id}/messages", json={"text": "hello"})
    wait_for(lambda: len(daemon.store.list_items(thread.id)) == 2)
    close()

    assert daemon.pushed() == []


def test_an_approval_is_pushed_even_while_the_pwa_is_open(daemon, agent_cli):
    subscribe(daemon)
    _, session = ask_session(daemon)
    close = open_brief_stream(daemon)

    agent_cli(daemon, session)(*APPROVE)
    close()

    assert len(daemon.pushed()) == 1


# --- urgency is the daemon's ------------------------------------------------------


def urgencies(daemon):
    return [m.urgency for m in daemon.pushed()]


def test_an_approval_needed_soon_is_pushed_high(daemon, agent_cli):
    subscribe(daemon)
    _, session = ask_session(daemon)

    agent_cli(daemon, session)(*APPROVE, "--needed-by", "2026-01-01T06:00:00Z")

    assert urgencies(daemon) == ["high"]


def test_an_approval_with_no_deadline_is_pushed_normal(daemon, agent_cli):
    subscribe(daemon)
    _, session = ask_session(daemon)

    agent_cli(daemon, session)(*APPROVE)

    assert urgencies(daemon) == ["normal"]


def test_an_agent_cannot_raise_a_pushs_urgency_through_what_it_posts(
    make_daemon, agent_cli
):
    daemon = holder_reply(make_daemon)
    subscribe(daemon)
    task = daemon.ledger.create(
        NewTask(name="report", assignee="researcher", requester="assistant")
    )
    worker = daemon.tokens.issue("researcher", None, task.id)

    agent_cli(daemon, worker)(
        "thread", "open", "URGENT urgent=true urgency=high drop everything"
    )

    assert urgencies(daemon) == ["normal"]


def test_a_failed_run_of_an_urgent_task_is_pushed_high(make_daemon):
    def crash(request):
        raise RuntimeError("the worker crashes")

    daemon = make_daemon(FakeLauncher(crash))
    subscribe(daemon)
    thread = daemon.store.create_thread("a topic", "assistant")
    daemon.ledger.create(
        NewTask(
            name="report",
            assignee="researcher",
            requester="assistant",
            thread_id=thread.id,
            due=daemon.store.now(),
        )
    )

    wait_for(lambda: daemon.ledger.list_notices("assistant"))

    assert urgencies(daemon) == ["high"]


def test_the_push_carries_only_the_items_gist(daemon, agent_cli):
    subscribe(daemon)
    thread, session = ask_session(daemon)
    agent_cli(daemon, session)(*APPROVE, "--payload", "SECRET BODY " * 40)

    [message] = daemon.pushed()

    assert "SECRET BODY" not in message.body
