"""Notices (delivered at a chat session's next turn by the `notices` hook) and threads
an agent opens. The hook is tested by feeding it stdin JSON; the rest end to end on
`FakeLauncher`."""

import json

from ea.hooks import CATALOGUE
from ea.launcher import FakeLauncher, TextDelta
from ea.ledger import NewTask
from helpers import run_ea, wait_for

HOOK_INPUT = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "hi"})


def injected(result) -> str:
    """The context a hook run adds to the prompt ('' when it adds none)."""
    if not result.output.strip():
        return ""
    return json.loads(result.output)["hookSpecificOutput"]["additionalContext"]


def chat(daemon, holder="assistant"):
    thread = daemon.store.create_thread("a topic", holder)
    return daemon.tokens.issue(holder, thread.id), thread


def test_the_notices_hook_is_catalogued_on_user_prompt_submit():
    spec = CATALOGUE["notices"]

    assert spec.event == "UserPromptSubmit"
    assert spec.test == "test_notices.py"


def test_a_chat_session_gets_its_threads_notices_at_its_next_turn(daemon, agent_cli):
    session, thread = chat(daemon)
    daemon.ledger.add_notice(
        "assistant", "report is blocked", urgent=False, thread_id=thread.id
    )

    result = agent_cli(daemon, session)("hook", "notices", input=HOOK_INPUT)

    assert result.exit_code == 0, result.output
    assert "report is blocked" in injected(result)


def test_a_notice_is_delivered_once(daemon, agent_cli):
    session, thread = chat(daemon)
    daemon.ledger.add_notice("assistant", "once", urgent=False, thread_id=thread.id)
    ea = agent_cli(daemon, session)

    ea("hook", "notices", input=HOOK_INPUT)
    again = ea("hook", "notices", input=HOOK_INPUT)

    assert injected(again) == ""
    [notice] = daemon.ledger.list_notices("assistant")
    assert notice.delivered_at is not None


def test_an_urgent_notice_is_marked_urgent(daemon, agent_cli):
    session, thread = chat(daemon)
    daemon.ledger.add_notice("assistant", "late", urgent=True, thread_id=thread.id)

    result = agent_cli(daemon, session)("hook", "notices", input=HOOK_INPUT)

    assert "urgent" in injected(result).lower()


def test_a_notice_of_another_thread_is_not_delivered(daemon, agent_cli):
    session, _ = chat(daemon)
    other = daemon.store.create_thread("elsewhere", "assistant")
    daemon.ledger.add_notice("assistant", "not yours", urgent=False, thread_id=other.id)

    result = agent_cli(daemon, session)("hook", "notices", input=HOOK_INPUT)

    assert injected(result) == ""
    assert daemon.ledger.list_notices("assistant")[0].delivered_at is None


def test_an_unthreaded_notice_is_kept_for_home(daemon, agent_cli):
    session, _ = chat(daemon)
    daemon.ledger.add_notice("assistant", "no thread", urgent=False)

    result = agent_cli(daemon, session)("hook", "notices", input=HOOK_INPUT)

    assert injected(result) == ""
    assert [n.gist for n in daemon.ledger.home_notices()] == ["no thread"]


def test_a_worker_session_never_takes_a_notice(daemon, agent_cli):
    thread = daemon.store.create_thread("a topic", "assistant")
    task = daemon.ledger.create(
        NewTask(
            name="job", assignee="assistant", requester="assistant", thread_id=thread.id
        )
    )
    worker = daemon.tokens.issue("assistant", thread.id, task.id)
    daemon.ledger.add_notice(
        "assistant", "chat only", urgent=False, thread_id=thread.id
    )

    result = agent_cli(daemon, worker)("hook", "notices", input=HOOK_INPUT)

    assert injected(result) == ""
    assert daemon.ledger.list_notices("assistant")[0].delivered_at is None


def test_the_hook_outside_a_session_adds_nothing_and_never_blocks(daemon, agent_cli):
    result = agent_cli(daemon)("hook", "notices", input=HOOK_INPUT)

    assert result.exit_code == 0
    assert injected(result) == ""


def test_the_hook_survives_garbage_on_stdin(daemon, agent_cli):
    session, thread = chat(daemon)
    daemon.ledger.add_notice(
        "assistant", "still here", urgent=False, thread_id=thread.id
    )

    result = agent_cli(daemon, session)("hook", "notices", input="not json")

    assert "still here" in injected(result)


def test_a_notice_never_wakes_a_chat_session(make_daemon):
    daemon = make_daemon(FakeLauncher(lambda r: [TextDelta("x")]))
    thread = daemon.store.create_thread("a topic", "assistant")

    daemon.ledger.add_notice("assistant", "fyi", urgent=False, thread_id=thread.id)
    daemon.workers_idle()

    assert daemon.launcher.started == []


def test_a_failed_worker_run_reaches_the_threads_next_chat_turn(make_daemon):
    seen = {}

    def script(request):
        if "ledger" in request.prompt:
            raise RuntimeError("the worker crashes")
        hook = CATALOGUE["notices"].command.split()[1:]
        seen["context"] = injected_text(run_ea(request, *hook, stdin=HOOK_INPUT).stdout)
        return [TextDelta("noted")]

    def injected_text(out):
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    daemon = make_daemon(FakeLauncher(script))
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
    assert len(daemon.launcher.started) == 1  # the worker only

    daemon.client.post(f"/threads/{thread.id}/messages", json={"text": "status?"})
    wait_for(lambda: "context" in seen)

    assert "report" in seen["context"]


# --- agent-opened threads -------------------------------------------------------


def worker_for(daemon, name="report", agent="researcher"):
    task = daemon.ledger.create(
        NewTask(name=name, assignee=agent, requester="assistant")
    )
    return daemon.tokens.issue(agent, None, task.id), task


def test_ea_thread_open_posts_the_first_item_and_records_the_opener(daemon, agent_cli):
    worker, _ = worker_for(daemon)

    result = agent_cli(daemon, worker)(
        "thread", "open", "Need a decision on the venue", "--title", "Venue"
    )

    assert result.exit_code == 0, result.output
    [thread] = daemon.store.list_threads()
    assert (thread.title, thread.holder) == ("Venue", "assistant")
    [item] = daemon.store.list_items(thread.id)
    assert (item.type, item.author) == ("message", "researcher")
    assert item.body["opened_by"] == "researcher"
    assert item.body["text"] == "Need a decision on the venue"
    assert thread.id in result.output


def test_opening_a_thread_starts_no_chat_session(daemon, agent_cli):
    worker, _ = worker_for(daemon)

    agent_cli(daemon, worker)("thread", "open", "Need you")
    daemon.workers_idle()

    assert daemon.launcher.started == []


def test_opening_a_thread_ends_the_workers_task_and_session(make_daemon):
    def script(request):
        run_ea(request, "thread", "open", "Need a decision")
        return [TextDelta("and carrying on regardless")]

    daemon = make_daemon(FakeLauncher(script))
    task = daemon.ledger.create(
        NewTask(name="report", assignee="researcher", requester="assistant")
    )

    wait_for(lambda: daemon.ledger.require(task.id).status == "done")
    wait_for(lambda: daemon.launcher.stopped)
    wait_for(lambda: all(r.ended_at for r in daemon.ledger.list_runs(task.id)))

    [run] = daemon.ledger.list_runs(task.id)
    assert run.outcome == "done"
    assert daemon.ledger.list_notices("assistant") == []
    assert len(daemon.store.list_threads()) == 1


def test_the_principals_reply_starts_the_chat_session_with_the_gist_as_brief(
    daemon, agent_cli
):
    worker, _ = worker_for(daemon)
    agent_cli(daemon, worker)("thread", "open", "Which venue do you prefer?")
    [thread] = daemon.store.list_threads()

    daemon.client.post(f"/threads/{thread.id}/messages", json={"text": "NeurIPS"})
    wait_for(lambda: daemon.launcher.started)

    [request] = daemon.launcher.started
    assert request.agent == "assistant"
    assert "Which venue do you prefer?" in request.prompt
    assert "researcher" in request.prompt
    assert "NeurIPS" in request.prompt


def test_the_brief_is_given_once(daemon, agent_cli):
    worker, _ = worker_for(daemon)
    agent_cli(daemon, worker)("thread", "open", "Which venue do you prefer?")
    [thread] = daemon.store.list_threads()
    url = f"/threads/{thread.id}/messages"

    daemon.client.post(url, json={"text": "first"})
    wait_for(lambda: len(daemon.store.list_items(thread.id)) >= 3)
    daemon.client.post(url, json={"text": "second"})
    wait_for(lambda: len(daemon.launcher.started) == 2)

    assert daemon.launcher.started[1].prompt == "second"


def test_an_ordinary_thread_gets_no_brief(daemon):
    created = daemon.client.post("/threads", json={"text": "hello"}).json()
    wait_for(lambda: daemon.launcher.started)

    assert daemon.launcher.started[0].prompt == "hello"
    assert created["holder"] == "assistant"


def test_a_session_with_no_token_cannot_open_a_thread(daemon, agent_cli):
    assert agent_cli(daemon)("thread", "open", "hi").exit_code == 4
    assert daemon.store.list_threads() == []
