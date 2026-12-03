"""Approval requests and choices: filed by agents, answered by the principal.

They run through `ea ask ...` as an agent session, and through the daemon's answer route
as the principal, on `FakeLauncher`. An ask is an item in a thread over a task on the
ledger assigned to the principal.
"""

import json

import pytest

from ea.launcher import FakeLauncher, TextDelta
from helpers import make_session, run_ea, wait_for

APPROVE = (
    "ask",
    "approval",
    "Email Dr. Okafor to move the appointment",
    "--kind",
    "mail.send",
    "--target",
    "Dr. Okafor's office",
    "--payload",
    "Hello, can we move to Friday?",
    "--as",
    "you",
    "--why",
    "Tuesday clashes with the board call",
)
CHOOSE = (
    "ask",
    "choice",
    "Which flight?",
    "--option",
    "Morning | 07:10, direct",
    "--option",
    "Evening | 19:40, one stop",
    "--recommend",
    "1",
    "--something-else",
)


def thread_items(daemon, thread, type_):
    return [i for i in daemon.store.list_items(thread.id) if i.type == type_]


def file_approval(daemon, agent_cli, extra=()):
    session, thread = make_session(daemon)
    result = agent_cli(daemon, session)(*APPROVE, *extra)
    assert result.exit_code == 0, result.output
    [item] = thread_items(daemon, thread, "approval_request")
    return session, thread, item


def file_choice(daemon, agent_cli):
    session, thread = make_session(daemon)
    result = agent_cli(daemon, session)(*CHOOSE)
    assert result.exit_code == 0, result.output
    [item] = thread_items(daemon, thread, "choice")
    return session, thread, item


def answer(daemon, thread, item, **body):
    return daemon.client.post(f"/threads/{thread.id}/items/{item.id}/answer", json=body)


def current(daemon, thread, item):
    return next(i for i in daemon.store.list_items(thread.id) if i.id == item.id)


def test_an_approval_request_files_a_principal_task_and_an_item(daemon, agent_cli):
    _, thread, item = file_approval(daemon, agent_cli, ("--needed-by", "2026-12-05"))

    [task] = daemon.ledger.tasks(assignee="principal")
    assert (task.kind, task.requester, task.thread_id) == (
        "approval",
        "assistant",
        thread.id,
    )
    assert item.body["task_id"] == task.id
    assert item.author == "assistant"
    assert item.body["state"] == "open"
    assert item.body["action"] == {
        "kind": "mail.send",
        "summary": "Email Dr. Okafor to move the appointment",
        "target": "Dr. Okafor's office",
        "acts_as": "you",
        "payload": "Hello, can we move to Friday?",
        "payload_editable": True,
    }
    assert item.body["why"] == "Tuesday clashes with the board call"
    assert item.body["needed_by"].startswith("2026-12-05")


def test_an_approval_without_a_needed_by_still_gets_a_due_date(daemon, agent_cli):
    file_approval(daemon, agent_cli)

    [task] = daemon.ledger.tasks(assignee="principal")
    assert task.due is not None


def test_an_approval_with_no_why_is_refused_with_a_usage_exit(daemon, agent_cli):
    session, thread = make_session(daemon)

    result = agent_cli(daemon, session)(*APPROVE[:-2])

    assert result.exit_code == 2
    assert daemon.ledger.tasks() == []


def test_an_agent_cannot_file_an_ask_through_the_generic_task_commands(
    daemon, agent_cli
):
    session, _ = make_session(daemon)

    result = agent_cli(daemon, session)(
        "task",
        "create",
        "sneaky",
        "--assignee",
        "principal",
        "--kind",
        "approval",
        "--due",
        "2026-12-05",
    )

    assert result.exit_code == 4


def test_a_choice_files_a_principal_task_and_an_item_with_a_recommendation(
    daemon, agent_cli
):
    _, thread, item = file_choice(daemon, agent_cli)

    [task] = daemon.ledger.tasks(assignee="principal")
    assert task.kind == "choice"
    assert item.body["question"] == "Which flight?"
    assert [(o["label"], o["detail"]) for o in item.body["options"]] == [
        ("Morning", "07:10, direct"),
        ("Evening", "19:40, one stop"),
    ]
    assert item.body["recommended_option_id"] == item.body["options"][0]["id"]
    assert item.body["allow_something_else"] is True


@pytest.mark.parametrize(
    "options",
    [
        ["--option", "Only one"],
        [x for n in range(7) for x in ("--option", f"Option {n}")],
    ],
)
def test_a_choice_takes_two_to_six_options(daemon, agent_cli, options):
    session, _ = make_session(daemon)

    result = agent_cli(daemon, session)(
        "ask", "choice", "Which?", *options, "--recommend", "1"
    )

    assert result.exit_code == 2
    assert daemon.ledger.tasks() == []


def test_a_choice_needs_one_recommended_option_that_exists(daemon, agent_cli):
    session, _ = make_session(daemon)
    base = ("ask", "choice", "Which?", "--option", "A", "--option", "B")

    missing = agent_cli(daemon, session)(*base)
    out_of_range = agent_cli(daemon, session)(*base, "--recommend", "3")

    assert (missing.exit_code, out_of_range.exit_code) == (2, 2)


def test_an_ask_from_a_session_with_no_thread_holds_a_task_for_home(daemon, agent_cli):
    session = daemon.tokens.issue("assistant", None)

    result = agent_cli(daemon, session)(*APPROVE)

    assert result.exit_code == 0, result.output
    [task] = daemon.ledger.tasks(assignee="principal")
    assert task.thread_id is None


def test_the_requester_can_withdraw_an_open_ask(daemon, agent_cli):
    session, thread, item = file_approval(daemon, agent_cli)

    result = agent_cli(daemon, session)(
        "ask", "withdraw", "Email Dr. Okafor to move the appointment"
    )

    assert result.exit_code == 0, result.output
    assert current(daemon, thread, item).body["state"] == "withdrawn"
    assert daemon.ledger.tasks(assignee="principal")[0].status == "cancelled"
    assert answer(daemon, thread, item, decision="approved").status_code == 409


def test_only_the_requester_can_withdraw(daemon, agent_cli):
    _, thread, item = file_approval(daemon, agent_cli)
    other = daemon.tokens.issue("researcher", thread.id)

    result = agent_cli(daemon, other)(
        "ask", "withdraw", "Email Dr. Okafor to move the appointment"
    )

    assert result.exit_code == 4
    assert current(daemon, thread, item).body["state"] == "open"


def test_an_approval_cannot_be_cancelled_around_withdraw(daemon, agent_cli):
    session, thread, item = file_approval(daemon, agent_cli)

    result = agent_cli(daemon, session)(
        "task", "cancel", "Email Dr. Okafor to move the appointment"
    )

    assert result.exit_code == 4
    assert current(daemon, thread, item).body["state"] == "open"


def test_approving_closes_the_task_and_starts_a_worker_with_the_exact_payload(
    daemon, agent_cli
):
    _, thread, item = file_approval(daemon, agent_cli)

    response = answer(daemon, thread, item, decision="approved", via="pwa")

    assert response.status_code == 200
    saved = current(daemon, thread, item)
    assert saved.body["state"] == "answered"
    assert saved.body["answer"]["decision"] == "approved"
    assert saved.body["answer"]["edited_payload"] is None
    [ask] = daemon.ledger.tasks(assignee="principal")
    assert ask.status == "done"
    wait_for(lambda: daemon.launcher.started)
    [request] = daemon.launcher.started
    assert request.agent == "assistant"
    assert "Hello, can we move to Friday?" in request.prompt
    assert "mail.send" in request.prompt


def test_edit_and_approve_carries_the_edited_text(daemon, agent_cli):
    _, thread, item = file_approval(daemon, agent_cli)

    answer(
        daemon, thread, item, decision="approved", edited_payload="Friday works better."
    )

    saved = current(daemon, thread, item)
    assert saved.body["answer"]["edited_payload"] == "Friday works better."
    wait_for(lambda: daemon.launcher.started)
    [request] = daemon.launcher.started
    assert "Friday works better." in request.prompt
    assert "Hello, can we move to Friday?" not in request.prompt


def test_declining_closes_the_task_without_a_worker_and_tells_the_requester(
    daemon, agent_cli
):
    _, thread, item = file_approval(daemon, agent_cli)

    answer(daemon, thread, item, decision="declined")

    assert current(daemon, thread, item).body["answer"]["decision"] == "declined"
    assert daemon.ledger.tasks(assignee="principal")[0].status == "done"
    [notice] = daemon.ledger.list_notices("assistant")
    assert notice.thread_id == thread.id
    daemon.workers_idle()
    assert daemon.launcher.started == []


def test_an_answer_records_who_when_and_from_where(daemon, agent_cli):
    _, thread, item = file_approval(daemon, agent_cli)

    answer(daemon, thread, item, decision="approved", via="pwa")

    recorded = current(daemon, thread, item).body["answer"]
    assert recorded["by"] == "principal"
    assert recorded["via"] == "pwa"
    assert recorded["at"]


def test_an_answered_item_cannot_be_answered_again(daemon, agent_cli):
    _, thread, item = file_approval(daemon, agent_cli)
    answer(daemon, thread, item, decision="approved")

    again = answer(daemon, thread, item, decision="declined")

    assert again.status_code == 409
    assert current(daemon, thread, item).body["answer"]["decision"] == "approved"


def test_an_answer_must_fit_the_item(daemon, agent_cli):
    _, thread, approval = file_approval(daemon, agent_cli)
    _, other, choice = file_choice(daemon, agent_cli)

    assert answer(daemon, thread, approval, option_id="x").status_code == 422
    assert answer(daemon, other, choice, decision="approved").status_code == 422
    assert answer(daemon, other, choice, option_id="nope").status_code == 422
    assert current(daemon, thread, approval).body["state"] == "open"


def test_answering_a_message_is_refused(daemon):
    thread = daemon.store.create_thread("t", "assistant")
    message = daemon.store.add_item(thread.id, "message", "hi", {"text": "hi"}, "x")

    assert answer(daemon, thread, message, decision="approved").status_code == 422


def test_picking_an_option_closes_the_task_and_carries_the_pick_to_a_worker(
    daemon, agent_cli
):
    _, thread, item = file_choice(daemon, agent_cli)
    evening = item.body["options"][1]

    response = answer(daemon, thread, item, option_id=evening["id"])

    assert response.status_code == 200
    saved = current(daemon, thread, item)
    assert saved.body["answer"]["option_id"] == evening["id"]
    assert daemon.ledger.tasks(assignee="principal")[0].status == "done"
    wait_for(lambda: daemon.launcher.started)
    assert "Evening" in daemon.launcher.started[0].prompt


def test_something_else_carries_the_words_to_a_worker_and_posts_no_message(
    daemon, agent_cli
):
    """The card shows the answer; the thread gets no second copy of it."""
    _, thread, item = file_choice(daemon, agent_cli)

    answer(daemon, thread, item, something_else="The 13:00 one")

    assert current(daemon, thread, item).body["answer"]["something_else"] == (
        "The 13:00 one"
    )
    wait_for(lambda: daemon.launcher.started)
    assert "The 13:00 one" in daemon.launcher.started[0].prompt
    assert not [
        i
        for i in daemon.store.list_items(thread.id)
        if i.type == "message" and i.author == "principal"
    ]


def test_something_else_is_refused_when_the_choice_does_not_allow_it(daemon, agent_cli):
    session, thread = make_session(daemon)
    agent_cli(daemon, session)(
        "ask", "choice", "Which?", "--option", "A", "--option", "B", "--recommend", "1"
    )
    [item] = thread_items(daemon, thread, "choice")

    assert answer(daemon, thread, item, something_else="C").status_code == 422


def test_past_its_needed_by_an_ask_shows_overdue_and_the_agent_gets_a_notice(
    daemon, agent_cli
):
    _, thread, item = file_approval(
        daemon, agent_cli, ("--needed-by", "2026-01-01T12:00Z")
    )

    daemon.app.state.asks.sweep_overdue(now=_time("2026-01-02T00:00Z"))

    saved = current(daemon, thread, item)
    assert saved.body["state"] == "overdue"
    [notice] = daemon.ledger.list_notices("assistant")
    assert notice.task_id == item.body["task_id"]
    daemon.app.state.asks.sweep_overdue(now=_time("2026-01-03T00:00Z"))
    assert len(daemon.ledger.list_notices("assistant")) == 1
    assert answer(daemon, thread, item, decision="approved").status_code == 200


def test_an_ask_with_no_needed_by_never_shows_overdue(daemon, agent_cli):
    _, thread, item = file_approval(daemon, agent_cli)

    daemon.app.state.asks.sweep_overdue(now=_time("2030-01-01T00:00Z"))

    assert current(daemon, thread, item).body["state"] == "open"
    assert daemon.ledger.list_notices("assistant") == []


def test_an_ask_not_yet_due_stays_open(daemon, agent_cli):
    _, thread, item = file_approval(
        daemon, agent_cli, ("--needed-by", "2026-01-01T12:00Z")
    )

    daemon.app.state.asks.sweep_overdue(now=_time("2026-01-01T06:00Z"))

    assert current(daemon, thread, item).body["state"] == "open"


def _time(text):
    from datetime import datetime

    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def held_answer(daemon, task_id, **body):
    return daemon.client.post(f"/tasks/{task_id}/answer", json=body)


def file_held(daemon, agent_cli, *args):
    """File an ask from a session with no thread; return its task."""
    session = daemon.tokens.issue("assistant", None)
    result = agent_cli(daemon, session)(*(args or APPROVE))
    assert result.exit_code == 0, result.output
    [task] = daemon.ledger.tasks(assignee="principal")
    return task


def test_an_ask_with_no_thread_is_answered_by_its_task_and_work_carries_on(
    daemon, agent_cli
):
    task = file_held(daemon, agent_cli)

    response = held_answer(daemon, task.id, decision="approved")

    assert response.status_code == 200
    assert response.json()["body"]["state"] == "answered"
    assert daemon.ledger.require(task.id).status == "done"
    assert [t.name for t in daemon.ledger.tasks(assignee="assistant")] == [
        f"Carry on: {task.name}"
    ]


def test_an_ask_with_no_thread_takes_one_answer_only(daemon, agent_cli):
    task = file_held(daemon, agent_cli)
    held_answer(daemon, task.id, decision="declined")

    assert held_answer(daemon, task.id, decision="approved").status_code == 409


def test_an_answer_for_a_task_with_no_held_ask_is_a_404(daemon):
    assert held_answer(daemon, "nope", decision="approved").status_code == 404


def test_a_choice_with_no_thread_is_answered_by_picking_an_option(daemon, agent_cli):
    task = file_held(daemon, agent_cli, *CHOOSE)

    response = held_answer(daemon, task.id, option_id="2")

    assert response.status_code == 200
    [carry] = daemon.ledger.tasks(assignee="assistant")
    assert "Evening" in carry.brief


def test_something_else_for_an_ask_with_no_thread_goes_to_the_requester(
    daemon, agent_cli
):
    task = file_held(daemon, agent_cli, *CHOOSE)

    response = held_answer(daemon, task.id, something_else="the train")

    assert response.status_code == 200
    [carry] = daemon.ledger.tasks(assignee="assistant")
    assert "the train" in carry.brief


def test_a_withdrawn_ask_with_no_thread_takes_no_answer(daemon, agent_cli):
    session = daemon.tokens.issue("assistant", None)
    run = agent_cli(daemon, session)
    assert run(*APPROVE).exit_code == 0
    [task] = daemon.ledger.tasks(assignee="principal")
    assert run("ask", "withdraw", task.id).exit_code == 0

    assert held_answer(daemon, task.id, decision="approved").status_code == 409


def test_an_ask_with_no_thread_past_its_needed_by_is_overdue_and_still_answerable(
    daemon, agent_cli
):
    task = file_held(daemon, agent_cli, *APPROVE, "--needed-by", "2026-01-01T12:00Z")

    daemon.app.state.asks.sweep_overdue(now=_time("2026-01-02T00:00Z"))

    assert daemon.store.get_held_ask(task.id).body["state"] == "overdue"
    assert held_answer(daemon, task.id, decision="approved").status_code == 200


def test_the_filing_session_is_told_to_end(daemon, agent_cli):
    session, _ = make_session(daemon)

    result = agent_cli(daemon, session)(*APPROVE, "--json")

    body = json.loads(result.output)
    assert body["task_id"]
    assert body["item_id"]


def test_a_real_fake_session_files_an_ask_end_to_end(make_daemon):
    from helpers import run_ea

    def script(request):
        if "carry on" in request.prompt.lower():
            return [TextDelta("done")]
        run_ea(request, *APPROVE)
        return [TextDelta("asked")]

    daemon = make_daemon(FakeLauncher(script))
    thread = daemon.client.post("/threads", json={"text": "please"}).json()

    items = wait_for(
        lambda: [
            i
            for i in daemon.store.list_items(thread["id"])
            if i.type == "approval_request"
        ]
    )

    assert items[0].body["state"] == "open"


def test_the_demo_fake_files_asks_and_finishes_the_work_it_is_handed(make_daemon):
    from ea.demo import demo_script

    daemon = make_daemon(FakeLauncher(demo_script))
    thread = daemon.client.post("/threads", json={"text": "ask approval please"}).json()
    [item] = wait_for(
        lambda: [
            i
            for i in daemon.store.list_items(thread["id"])
            if i.type == "approval_request"
        ]
    )

    daemon.client.post(
        f"/threads/{thread['id']}/items/{item.id}/answer",
        json={"decision": "approved"},
    )

    wait_for(
        lambda: any(
            t.name.startswith("Carry on") and t.status == "done"
            for t in daemon.ledger.tasks()
        )
    )


def carry_on_script(result):
    """A worker that finishes its carry-on task with `result`."""

    def script(request):
        if request.prompt.startswith("You have a task on the ledger: Carry on"):
            name = "Carry on: Email Dr. Okafor to move the appointment"
            run_ea(request, "task", "done", name, "--gist", result)
        return [TextDelta("ok")]

    return script


def test_a_finished_carry_on_reports_its_result_in_the_thread(make_daemon, agent_cli):
    daemon = make_daemon(FakeLauncher(carry_on_script("Sent the Friday email")))
    _, thread, item = file_approval(daemon, agent_cli)

    answer(daemon, thread, item, decision="approved")

    [report] = wait_for(
        lambda: [
            i
            for i in thread_items(daemon, thread, "message")
            if i.author != "principal"
        ]
    )
    assert report.author == "assistant"
    assert "Sent the Friday email" in report.body["text"]


def test_a_carry_on_that_cannot_finish_says_why_in_the_thread(make_daemon, agent_cli):
    daemon = make_daemon(FakeLauncher(lambda request: [TextDelta("gave up")]))
    _, thread, item = file_approval(daemon, agent_cli)

    answer(daemon, thread, item, decision="approved")

    [report] = wait_for(
        lambda: [
            i
            for i in thread_items(daemon, thread, "message")
            if i.author != "principal"
        ]
    )
    assert report.body["text"].startswith("Couldn't finish")
