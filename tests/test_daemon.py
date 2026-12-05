import json
import threading
import time
from pathlib import Path

import pytest

from ea.launcher import FakeLauncher, Hang, RateLimit, Result, TextDelta
from ea.sessions import SessionSettings
from helpers import Gate, sse_events, wait_for

OPENAPI = Path(__file__).parent.parent / "docs" / "openapi.json"


def items_of(daemon, thread_id):
    return daemon.client.get(f"/threads/{thread_id}/items").json()


def wait_for_item(daemon, thread_id, author, *, after=0):
    """Read the thread's SSE stream until an item by `author` arrives."""
    with daemon.client.stream(
        "GET", f"/threads/{thread_id}/stream", params={"after": after}
    ) as response:
        for event, _id, data in sse_events(response.iter_lines()):
            if event == "item" and data["author"] == author:
                return data
    raise AssertionError("stream ended")


def test_a_posted_message_gets_the_assistants_reply_over_sse_and_saved(daemon):
    created = daemon.client.post("/threads", json={"text": "hello there"})
    assert created.status_code == 201
    thread_id = created.json()["id"]

    reply = wait_for_item(daemon, thread_id, "assistant")

    assert reply["type"] == "message"
    assert reply["body"]["text"] == "You said: hello there"
    saved = items_of(daemon, thread_id)
    assert [(i["author"], i["type"]) for i in saved] == [
        ("principal", "message"),
        ("assistant", "message"),
    ]
    assert all(i["gist"] for i in saved)


def test_reply_text_streams_as_deltas_before_the_saved_item(make_daemon):
    daemon = make_daemon(
        FakeLauncher(lambda _r: [TextDelta("Good "), TextDelta("day"), Result("s1")])
    )
    thread_id = daemon.client.post("/threads", json={"text": "hi"}).json()["id"]
    first = wait_for_item(daemon, thread_id, "assistant")

    seen = []
    with daemon.client.stream(
        "GET", f"/threads/{thread_id}/stream", params={"after": first["seq"]}
    ) as response:
        lines = response.iter_lines()
        next(lines)  # the stream's opening comment: it is subscribed from here
        daemon.client.post(f"/threads/{thread_id}/messages", json={"text": "again"})
        for event, _id, data in sse_events(lines):
            seen.append((event, data.get("text") or data.get("author")))
            if event == "item" and data["author"] == "assistant":
                break

    deltas = [text for event, text in seen if event == "delta"]
    assert deltas == ["Good ", "day"]
    assert seen.index(("delta", "day")) < seen.index(("item", "assistant"))


def test_the_stream_replays_items_after_a_seq(daemon):
    thread_id = daemon.client.post("/threads", json={"text": "one"}).json()["id"]
    wait_for_item(daemon, thread_id, "assistant")

    items = items_of(daemon, thread_id)
    replayed = wait_for_item(daemon, thread_id, "assistant", after=items[0]["seq"])

    assert replayed["seq"] == items[1]["seq"]


def test_a_reconnect_replays_items_updated_in_place_since_the_last_seen(daemon):
    thread = daemon.store.create_thread("work", "assistant")
    progress = daemon.store.add_item(
        thread.id, "progress", "starting", {"task": "t", "state": "running"}, "agent"
    )
    daemon.store.update_progress(
        progress, "all done", {"task": "t", "state": "done", "text": "all done"}
    )

    with daemon.client.stream(
        "GET", f"/threads/{thread.id}/stream", params={"after": progress.seq}
    ) as response:
        data = next(d for e, _, d in sse_events(response.iter_lines()) if e == "item")

    assert (data["id"], data["body"]["state"]) == (progress.id, "done")


def test_a_second_message_resumes_the_threads_one_session(daemon):
    thread_id = daemon.client.post("/threads", json={"text": "one"}).json()["id"]
    first = wait_for_item(daemon, thread_id, "assistant")

    daemon.client.post(f"/threads/{thread_id}/messages", json={"text": "two"})
    wait_for_item(daemon, thread_id, "assistant", after=first["seq"])

    starts = daemon.launcher.started
    assert len(starts) == 2
    assert starts[0].resume_id is None
    assert starts[1].resume_id == daemon.launcher.session_ids[0]
    assert {s.agent for s in starts} == {"assistant"}


def test_each_thread_gets_its_own_session(daemon):
    a = daemon.client.post("/threads", json={"text": "a"}).json()["id"]
    b = daemon.client.post("/threads", json={"text": "b"}).json()["id"]
    wait_for_item(daemon, a, "assistant")
    wait_for_item(daemon, b, "assistant")

    assert len(set(daemon.launcher.session_ids)) == 2


def test_a_failed_run_is_recorded_as_an_event_item(make_daemon):
    daemon = make_daemon(FakeLauncher(lambda _r: [Result("s1", is_error=True)]))
    thread_id = daemon.client.post("/threads", json={"text": "hi"}).json()["id"]

    event = wait_for_item(daemon, thread_id, "daemon")

    assert event["type"] == "event"
    assert event["body"]["kind"] == "run_failed"


def test_threads_list_newest_activity_first(daemon):
    first = daemon.client.post("/threads", json={"text": "first"}).json()["id"]
    wait_for_item(daemon, first, "assistant")
    second = daemon.client.post("/threads", json={"text": "second"}).json()["id"]
    wait_for_item(daemon, second, "assistant")

    listed = daemon.client.get("/threads").json()

    assert [t["id"] for t in listed] == [second, first]


@pytest.mark.parametrize("payload", [{"text": ""}, {"text": "   "}, {}])
def test_an_empty_message_is_refused(daemon, payload):
    assert daemon.client.post("/threads", json=payload).status_code == 422


def test_a_message_to_an_unknown_thread_is_404(daemon):
    response = daemon.client.post("/threads/nope/messages", json={"text": "hi"})

    assert response.status_code == 404


def test_the_served_openapi_schema_matches_the_committed_one(daemon):
    served = daemon.client.get("/openapi.json").json()

    committed = json.loads(OPENAPI.read_text())

    assert json.loads(json.dumps(served, sort_keys=True)) == committed, (
        "run `just openapi` and commit docs/openapi.json"
    )


def test_health_answers(daemon):
    assert daemon.client.get("/health").json() == {"status": "ok"}


def test_a_thread_lists_the_gist_of_its_latest_item(daemon):
    created = daemon.client.post("/threads", json={"text": "hello there"}).json()
    wait_for_item(daemon, created["id"], "assistant")

    listed = daemon.client.get("/threads").json()

    assert [t["latest_gist"] for t in listed] == ["You said: hello there"]


@pytest.fixture
def web_root(tmp_path):
    """A stand-in for the PWA's build: an index page and an asset."""
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>ea</title>")
    (root / "assets" / "app.js").write_text("export {};")
    return root


def test_the_daemon_serves_the_pwa_build_at_its_root(make_daemon, web_root):
    daemon = make_daemon(web_root=web_root)

    page = daemon.client.get("/")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert daemon.client.get("/assets/app.js").status_code == 200


def test_the_api_still_answers_beside_the_pwa(make_daemon, web_root):
    daemon = make_daemon(web_root=web_root)

    assert daemon.client.get("/health").json() == {"status": "ok"}
    assert daemon.client.get("/threads").json() == []


def test_with_no_build_the_daemon_serves_only_its_api(daemon):
    assert daemon.client.get("/").status_code == 404


def test_stop_interrupts_the_running_turn_of_a_new_thread(make_daemon):
    daemon = make_daemon(FakeLauncher(lambda _r: [Hang()]))
    thread_id = daemon.client.post("/threads", json={"text": "go"}).json()["id"]
    deadline = time.monotonic() + 5
    while not daemon.launcher.started and time.monotonic() < deadline:
        time.sleep(0.01)

    stopped = daemon.client.post(f"/threads/{thread_id}/stop")

    assert stopped.json() == {"stopped": True}
    event = wait_for_item(daemon, thread_id, "daemon")
    assert event["body"]["kind"] == "run_stopped"


def test_stop_with_nothing_running_says_nothing_stopped(daemon):
    thread_id = daemon.client.post("/threads", json={"text": "hi"}).json()["id"]
    wait_for_item(daemon, thread_id, "assistant")

    assert daemon.client.post(f"/threads/{thread_id}/stop").json() == {"stopped": False}


def test_stopping_an_unknown_thread_is_404(daemon):
    assert daemon.client.post("/threads/nope/stop").status_code == 404


def limited_launcher():
    """A launcher whose every turn is rejected by the subscription's usage limit."""
    return FakeLauncher(
        lambda _r: [
            RateLimit("rejected", "2026-01-01T12:00:00+00:00", "seven_day"),
            Result("fake-limit", is_error=True),
        ]
    )


def event_kinds(daemon, thread_id):
    return [
        i["body"]["kind"] for i in items_of(daemon, thread_id) if i["type"] == "event"
    ]


def test_a_usage_limit_holds_the_message_and_the_thread_is_told_when_it_resets(
    make_daemon,
):
    daemon = make_daemon(limited_launcher())

    thread_id = daemon.client.post("/threads", json={"text": "hello"}).json()["id"]
    event = wait_for_item(daemon, thread_id, "daemon")

    assert event["body"]["kind"] == "limit_hit"
    assert event["body"]["resets_at"] == "2026-01-01T12:00:00+00:00"
    assert "run_failed" not in event_kinds(daemon, thread_id)
    assert [i["author"] for i in items_of(daemon, thread_id)] == ["principal", "daemon"]


def test_a_message_sent_while_limited_is_answered_with_the_limit_and_starts_nothing(
    make_daemon,
):
    daemon = make_daemon(limited_launcher())
    first = daemon.client.post("/threads", json={"text": "hello"}).json()["id"]
    wait_for_item(daemon, first, "daemon")

    other = daemon.client.post("/threads", json={"text": "anyone there?"}).json()["id"]
    wait_for_item(daemon, other, "daemon")

    assert event_kinds(daemon, other) == ["limit_hit"]
    assert len(daemon.launcher.started) == 1


def test_messages_in_one_thread_are_answered_in_the_order_they_were_sent(make_daemon):
    gate = Gate()
    daemon = make_daemon(FakeLauncher(gate.script))
    thread_id = daemon.client.post("/threads", json={"text": "one"}).json()["id"]
    wait_for(lambda: gate.entered == ["one"])
    daemon.client.post(f"/threads/{thread_id}/messages", json={"text": "two"})
    daemon.client.post(f"/threads/{thread_id}/messages", json={"text": "three"})

    for prompt in ("one", "two", "three"):
        gate.open(prompt)
    wait_for(lambda: len(gate.entered) == 3)

    assert gate.entered == ["one", "two", "three"]


def test_a_session_cap_holds_the_second_threads_turn_until_the_first_finishes(
    make_daemon,
):
    gate = Gate()
    daemon = make_daemon(
        FakeLauncher(gate.script), settings=SessionSettings(max_sessions=1)
    )
    daemon.client.post("/threads", json={"text": "first"})
    wait_for(lambda: gate.entered == ["first"])
    second = daemon.client.post("/threads", json={"text": "second"}).json()["id"]
    daemon.settled()
    assert gate.entered == ["first"]  # held back by the cap

    gate.open("first")
    wait_for(lambda: gate.entered == ["first", "second"])
    gate.open("second")

    assert wait_for_item(daemon, second, "assistant")["body"]["text"] == "ok"


def turn_states(daemon, thread_id, until_false=True):
    """The `turn` events the stream sends, up to the first that says not running."""
    states = []
    with daemon.client.stream(
        "GET", f"/threads/{thread_id}/stream", params={"after": 10**9}
    ) as response:
        for event, _id, data in sse_events(response.iter_lines()):
            if event == "turn":
                states.append(data["running"])
                if until_false and not data["running"]:
                    return states
    return states


def test_the_stream_says_a_turn_is_running_and_when_it_ends(make_daemon):
    gate = Gate()
    daemon = make_daemon(FakeLauncher(gate.script))
    thread_id = daemon.client.post("/threads", json={"text": "one"}).json()["id"]
    wait_for(lambda: gate.entered == ["one"])

    def open_soon():
        time.sleep(0.3)
        gate.open("one")

    threading.Thread(target=open_soon).start()

    assert turn_states(daemon, thread_id) == [True, False]


def test_the_stream_says_no_turn_runs_in_an_idle_thread(daemon):
    thread_id = daemon.client.post("/threads", json={"text": "hi"}).json()["id"]
    wait_for_item(daemon, thread_id, "assistant")

    assert turn_states(daemon, thread_id) == [False]
