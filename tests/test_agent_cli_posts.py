import json

import pytest

from ea.launcher import FakeLauncher, Hang, TextDelta
from helpers import make_session, run_ea


def items(daemon, thread):
    return daemon.store.list_items(thread.id)


def test_the_holder_posts_a_message_that_lands_in_its_thread(daemon, agent_cli):
    session, thread = make_session(daemon)

    result = agent_cli(daemon, session)("post", "message", "hello there")

    assert result.exit_code == 0, result.output
    [item] = items(daemon, thread)
    assert (item.type, item.author, item.body["text"]) == (
        "message",
        "assistant",
        "hello there",
    )


def test_an_agent_that_is_not_the_holder_cannot_post_a_message(daemon, agent_cli):
    session, thread = make_session(daemon, agent="researcher")

    result = agent_cli(daemon, session)("post", "message", "hi")

    assert result.exit_code == 4
    assert items(daemon, thread) == []


@pytest.mark.parametrize("kind", ["answer", "event"])
def test_agents_can_never_post_answers_or_events(daemon, agent_cli, kind):
    session, thread = make_session(daemon)

    result = agent_cli(daemon, session)("post", kind, "approved")

    assert result.exit_code == 4
    assert items(daemon, thread) == []


@pytest.mark.parametrize("kind", ["answer", "event"])
def test_the_daemon_refuses_a_raw_answer_or_event_post(daemon, kind):
    session, thread = make_session(daemon)

    response = daemon.client.post(  # no `ea`: the request a curl would send
        "/agent/items",
        json={"type": kind, "text": "approved"},
        headers={"Authorization": f"Bearer {session.token}"},
    )

    assert response.status_code == 403
    assert items(daemon, thread) == []


def test_progress_updates_one_item_in_place_until_it_settles(daemon, agent_cli):
    session, thread = make_session(daemon)
    ea = agent_cli(daemon, session)

    ea("post", "progress", "starting", "--task", "report")
    first = items(daemon, thread)[0]
    ea("post", "progress", "half way", "--task", "report")
    ea("post", "progress", "finished", "--task", "report", "--state", "done")

    [item] = items(daemon, thread)
    assert item.id == first.id and item.seq == first.seq
    assert item.body["state"] == "done"
    assert item.gist == "finished"


def test_progress_for_two_tasks_keeps_two_live_items(daemon, agent_cli):
    session, thread = make_session(daemon)
    ea = agent_cli(daemon, session)

    ea("post", "progress", "one", "--task", "a")
    ea("post", "progress", "two", "--task", "b")
    ea("post", "progress", "one more", "--task", "a")

    assert [i.body["task"] for i in items(daemon, thread)] == ["a", "b"]


def test_progress_after_a_task_settled_starts_a_new_item(daemon, agent_cli):
    session, thread = make_session(daemon)
    ea = agent_cli(daemon, session)

    ea("post", "progress", "oops", "--task", "a", "--state", "failed")
    ea("post", "progress", "again", "--task", "a")

    states = [i.body["state"] for i in items(daemon, thread)]
    assert states == ["failed", "running"]


def test_progress_on_a_ledger_task_names_it_by_id_and_name(make_daemon, agent_cli):
    # Sessions hang: a worker that finished the task would settle its progress item
    # between the two posts, and the second would start a new one.
    daemon = make_daemon(FakeLauncher(lambda _r: [Hang()]))
    session, thread = make_session(daemon)
    ea = agent_cli(daemon, session)
    task_id = ea("task", "create", "Draft the plan").output.strip()

    ea("post", "progress", "by name", "--task", "Draft the plan")
    ea("post", "progress", "by id", "--task", task_id)

    [item] = [i for i in items(daemon, thread) if i.type == "progress"]
    assert item.body["task"] == task_id
    assert item.body["task_name"] == "Draft the plan"
    assert item.gist == "by id"


def test_progress_on_a_label_that_is_no_task_names_it_by_the_label(daemon, agent_cli):
    session, thread = make_session(daemon)

    agent_cli(daemon, session)("post", "progress", "going", "--task", "report")

    [item] = items(daemon, thread)
    assert (item.body["task"], item.body["task_name"]) == ("report", "report")


def test_a_settled_progress_item_cannot_be_changed_in_the_store(daemon):
    import sqlalchemy as sa

    session, thread = make_session(daemon)
    daemon.client.post(  # settle one through the API
        "/agent/items",
        json={"type": "progress", "text": "x", "task": "a", "state": "failed"},
        headers={"Authorization": f"Bearer {session.token}"},
    )
    item = items(daemon, thread)[0]

    with pytest.raises(sa.exc.DatabaseError):
        daemon.store.update_progress(item, "changed", {**item.body, "state": "running"})


def test_progress_needs_a_task(daemon):
    session, _ = make_session(daemon)

    response = daemon.client.post(
        "/agent/items",
        json={"type": "progress", "text": "x"},
        headers={"Authorization": f"Bearer {session.token}"},
    )

    assert response.status_code == 422


def test_thread_read_prints_items_as_json(daemon, agent_cli):
    session, thread = make_session(daemon)
    ea = agent_cli(daemon, session)
    ea("post", "message", "one")
    ea("post", "message", "two")

    result = ea("thread", "read", thread.id, "--json")

    assert result.exit_code == 0
    assert [i["body"]["text"] for i in json.loads(result.output)] == ["one", "two"]


def test_thread_read_since_an_item_returns_only_later_ones(daemon, agent_cli):
    session, thread = make_session(daemon)
    ea = agent_cli(daemon, session)
    ea("post", "message", "one")
    ea("post", "message", "two")
    first = items(daemon, thread)[0]

    result = ea("thread", "read", thread.id, "--since", first.id, "--json")

    assert [i["body"]["text"] for i in json.loads(result.output)] == ["two"]


def test_thread_read_since_an_unknown_item_is_a_usage_error(daemon, agent_cli):
    session, thread = make_session(daemon)

    result = agent_cli(daemon, session)("thread", "read", thread.id, "--since", "nope")

    assert result.exit_code == 2


def test_thread_read_of_an_unknown_thread_fails_with_1(daemon, agent_cli):
    session, _ = make_session(daemon)

    assert agent_cli(daemon, session)("thread", "read", "nope").exit_code == 1


def test_a_scripted_agent_shells_out_to_ea_with_its_token(make_daemon):
    def script(request):
        run_ea(request, "post", "message", "from the shell")
        run_ea(request, "post", "progress", "going", "--task", "t")
        return [TextDelta("done talking")]

    daemon = make_daemon(FakeLauncher(script))
    thread_id = daemon.client.post("/threads", json={"text": "go"}).json()["id"]

    wait_for_items(daemon, thread_id, count=4)

    got = [(i.author, i.type) for i in daemon.store.list_items(thread_id)]
    assert ("assistant", "message") in got
    assert ("assistant", "progress") in got
    texts = [i.body.get("text") for i in daemon.store.list_items(thread_id)]
    assert "from the shell" in texts and "done talking" in texts


def test_a_session_token_ends_with_its_turn(make_daemon):
    seen = {}

    def script(request):
        seen["token"] = request.env["EA_TOKEN"]
        return [TextDelta("ok")]

    daemon = make_daemon(FakeLauncher(script))
    thread_id = daemon.client.post("/threads", json={"text": "go"}).json()["id"]
    wait_for_items(daemon, thread_id, count=2)

    assert daemon.tokens.lookup(seen["token"]) is None


def wait_for_items(daemon, thread_id, count):
    import time

    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if len(daemon.store.list_items(thread_id)) >= count:
            return
        time.sleep(0.05)
    raise AssertionError("items did not arrive")
