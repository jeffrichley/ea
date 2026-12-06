"""`ea task ...` through the CLI against a real daemon on a temp store."""

import json

import pytest

from ea.launcher import FakeLauncher, Hang, TextDelta
from helpers import run_ea, wait_for


@pytest.fixture
def assistant(daemon, agent_cli):
    """`ea` run as the Assistant, inside a thread it holds; also `.thread`."""
    thread = daemon.store.create_thread("a topic", "assistant")
    session = daemon.tokens.issue("assistant", thread.id)
    run = agent_cli(daemon, session)
    run.thread = thread
    return run


@pytest.fixture
def idle(make_daemon, agent_cli):
    """The Assistant on a daemon whose sessions hang, so a task stays as created."""
    daemon = make_daemon(FakeLauncher(lambda _r: [Hang()]))
    thread = daemon.store.create_thread("a topic", "assistant")
    run = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    run.thread, run.daemon = thread, daemon
    return run


def create(ea, name, *args):
    result = ea("task", "create", name, "--json", *args)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def show(ea, ref):
    result = ea("task", "show", ref, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def runs_ended(daemon, count=1):
    return wait_for(
        lambda: (
            (r := daemon.ledger.list_runs())
            and len(r) >= count
            and all(x.ended_at for x in r)
        )
    )


def test_a_task_carries_its_kind_assignee_requester_thread_and_dates(assistant):
    task = create(
        assistant,
        "plan trip",
        "--assignee",
        "principal",
        "--kind",
        "question",
        "--due",
        "2026-12-05T09:00Z",
        "--brief",
        "where to?",
    )

    assert (task["kind"], task["assignee"], task["requester"]) == (
        "question",
        "principal",
        "assistant",
    )
    assert task["thread_id"] == assistant.thread.id
    assert task["due"].startswith("2026-12-05T09:00")
    assert task["status"] == "open" and task["blocked_by"] == []


def test_list_and_show_find_a_task_by_name_or_id(assistant):
    task = create(
        assistant, "plan trip", "--assignee", "principal", "--due", "2026-12-05"
    )

    listed = json.loads(assistant("task", "list", "--json").output)
    assert [t["id"] for t in listed] == [task["id"]]
    assert show(assistant, "plan trip")["id"] == show(assistant, task["id"])["id"]


def test_list_narrows_by_assignee_and_status(assistant):
    create(assistant, "mine", "--assignee", "principal", "--due", "2026-12-05")
    create(assistant, "theirs", "--assignee", "principal", "--due", "2026-12-05")
    assistant("task", "cancel", "theirs")

    out = assistant("task", "list", "--status", "cancelled", "--json").output

    assert [t["name"] for t in json.loads(out)] == ["theirs"]


def test_a_principal_task_needs_a_due_date(assistant):
    result = assistant("task", "create", "call mum", "--assignee", "principal")

    assert result.exit_code == 2


def test_a_principal_task_starts_no_session(daemon, assistant):
    create(assistant, "call mum", "--assignee", "principal", "--due", "2026-12-05")

    assert daemon.launcher.started == []


def test_a_delayed_start_is_refused_with_the_routine_that_does_it(daemon, assistant):
    result = assistant(
        "task", "create", "later", "--assignee", "x", "--not-before", "2030-01-01"
    )

    assert result.exit_code != 0
    assert "ea routine add --at" in result.output
    assert daemon.ledger.tasks() == []


def test_a_startable_task_starts_its_assignees_worker_session_at_once(
    daemon, assistant
):
    task = create(assistant, "report", "--assignee", "researcher", "--brief", "go")

    wait_for(lambda: daemon.launcher.started)

    request = daemon.launcher.started[0]
    assert request.agent == "researcher" and task["id"] in request.prompt


def test_a_task_created_with_a_model_starts_its_worker_on_that_model(daemon, assistant):
    task = create(assistant, "report", "--assignee", "researcher", "--model", "haiku")

    wait_for(lambda: daemon.launcher.started)

    assert daemon.launcher.started[0].model == "haiku"
    assert show(assistant, task["id"])["model"] == "haiku"


def test_a_task_without_a_model_leaves_the_agents_own(daemon, assistant):
    create(assistant, "report", "--assignee", "researcher")

    wait_for(lambda: daemon.launcher.started)

    assert daemon.launcher.started[0].model is None


def test_a_task_waiting_on_another_task_starts_no_session(daemon, assistant):
    gate = create(assistant, "gate", "--assignee", "principal", "--due", "2099-01-01")
    create(assistant, "later", "--assignee", "researcher", "--blocked-by", gate["id"])

    daemon.settled()

    assert daemon.launcher.started == []


def test_a_task_waits_for_its_blocker_and_starts_when_it_closes(daemon, assistant):
    blocker = create(
        assistant, "gather", "--assignee", "principal", "--due", "2026-12-05"
    )
    create(assistant, "write", "--assignee", "researcher", "--blocked-by", "gather")
    daemon.settled()
    assert daemon.launcher.started == []

    assistant("task", "cancel", blocker["id"])

    wait_for(lambda: daemon.launcher.started)


def test_depend_makes_a_task_wait_and_a_cycle_is_refused(assistant):
    create(assistant, "a", "--assignee", "principal", "--due", "2026-12-05")
    create(assistant, "b", "--assignee", "principal", "--due", "2026-12-05")
    create(assistant, "c", "--assignee", "principal", "--due", "2026-12-05")

    assert assistant("task", "depend", "b", "--on", "a").exit_code == 0
    assert assistant("task", "depend", "c", "--on", "b").exit_code == 0
    assert assistant("task", "depend", "a", "--on", "c").exit_code == 2
    assert assistant("task", "depend", "a", "--on", "a").exit_code == 2
    assert show(assistant, "c")["blocked_by"] == [show(assistant, "b")["id"]]


def test_done_records_the_result_gist_and_refs_and_never_reopens(daemon, agent_cli):
    thread = daemon.store.create_thread("t", "assistant")
    worker = agent_cli(daemon, daemon.tokens.issue("researcher", thread.id))
    task = create(worker, "report")  # for itself, so no one else starts it
    wait_for(lambda: daemon.launcher.started)
    runs_ended(daemon)

    done = worker(
        "task", "done", "report", "--gist", "found it", "--ref", "a.md", "--json"
    )

    # the self-assigned task's own worker already ran; its session ended unfinished,
    # so the task is blocked, and finishing it from another session is allowed
    assert done.exit_code == 0, done.output
    closed = show(worker, task["id"])
    assert (closed["status"], closed["result_gist"], closed["result_refs"]) == (
        "done",
        "found it",
        ["a.md"],
    )
    assert worker("task", "done", "report", "--gist", "again").exit_code == 4
    assert worker("task", "assign", "report", "researcher").exit_code == 4


def test_a_result_gist_over_200_is_refused(idle, agent_cli):
    daemon = idle.daemon
    thread = daemon.store.create_thread("t", "assistant")
    worker = agent_cli(daemon, daemon.tokens.issue("researcher", thread.id))
    create(worker, "report")

    result = worker("task", "done", "report", "--gist", "x" * 201)

    assert result.exit_code == 2


def test_only_the_assignee_finishes_a_task(daemon, assistant, agent_cli):
    create(assistant, "report", "--assignee", "principal", "--due", "2026-12-05")

    assert assistant("task", "done", "report", "--gist", "x").exit_code == 4


def test_cancel_closes_a_task_without_a_result(assistant):
    create(assistant, "oops", "--assignee", "principal", "--due", "2026-12-05")

    assert assistant("task", "cancel", "oops").exit_code == 0
    task = show(assistant, "oops")
    assert (task["status"], task["result_gist"]) == ("cancelled", None)
    assert assistant("task", "cancel", "oops").exit_code == 4


def test_a_stranger_may_not_cancel_or_reassign(daemon, assistant, agent_cli):
    create(assistant, "mine", "--assignee", "principal", "--due", "2026-12-05")
    thread = daemon.store.create_thread("t", "assistant")
    stranger = agent_cli(daemon, daemon.tokens.issue("stranger", thread.id))

    assert stranger("task", "cancel", "mine").exit_code == 4
    assert stranger("task", "assign", "mine", "stranger").exit_code == 4


def test_assign_hands_a_task_over_and_starts_the_new_assignee(daemon, assistant):
    create(assistant, "report", "--assignee", "principal", "--due", "2026-12-05")
    daemon.settled()

    assert assistant("task", "assign", "report", "researcher").exit_code == 0

    wait_for(lambda: daemon.launcher.started)
    assert daemon.launcher.started[0].agent == "researcher"


def test_assigning_to_the_principal_needs_a_due_date(idle):
    assistant = idle
    gate = create(assistant, "gate", "--assignee", "principal", "--due", "2099-01-01")
    create(assistant, "report", "--assignee", "researcher", "--blocked-by", gate["id"])

    assert assistant("task", "assign", "report", "principal").exit_code == 2
    assert (
        assistant(
            "task", "assign", "report", "principal", "--due", "2030-01-01"
        ).exit_code
        == 0
    )


def test_block_is_the_assignees_and_not_the_assistants_to_do_for_the_principal(
    assistant,
):
    create(assistant, "report", "--assignee", "principal", "--due", "2026-12-05")
    # the principal's task is not the assistant's to block
    assert assistant("task", "block", "report", "--reason", "x").exit_code == 4


def test_a_worker_blocks_its_task_on_another_and_starts_again_when_it_closes(
    make_daemon, agent_cli
):
    box = {}

    def script(request):
        if request.agent == "researcher" and "block" not in box:
            box["block"] = True
            run_ea(
                request,
                "task",
                "block",
                "write",
                "--reason",
                "needs data",
                "--on",
                "gather",
            )
        elif request.agent == "researcher":
            run_ea(request, "task", "done", "write", "--gist", "written")
        return []

    daemon = make_daemon(FakeLauncher(script))
    thread = daemon.store.create_thread("t", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    create(ea, "gather", "--assignee", "principal", "--due", "2026-12-05")
    create(ea, "write", "--assignee", "researcher")
    wait_for(lambda: show(ea, "write")["blocked_by"])
    runs_ended(daemon)
    assert show(ea, "write")["status"] == "open"

    ea("task", "cancel", "gather")

    wait_for(lambda: show(ea, "write")["status"] == "done")
    assert len(daemon.launcher.started) == 2


def test_block_without_a_reason_is_a_usage_error(idle, agent_cli):
    daemon = idle.daemon
    thread = daemon.store.create_thread("t", "assistant")
    me = agent_cli(daemon, daemon.tokens.issue("researcher", thread.id))
    create(me, "report")

    assert me("task", "block", "report", "--reason", " ").exit_code == 2


def test_the_principals_task_list_carries_each_tasks_runs(make_daemon, agent_cli):
    def script(request):
        run_ea(request, "task", "done", "report", "--gist", "shipped")
        return [TextDelta("bye")]

    daemon = make_daemon(FakeLauncher(script))
    thread = daemon.store.create_thread("t", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    create(ea, "report", "--assignee", "researcher")
    create(ea, "for you", "--assignee", "principal", "--due", "2026-12-05T09:00Z")
    runs_ended(daemon)

    tasks = {t["name"]: t for t in daemon.client.get("/tasks").json()}

    assert [r["outcome"] for r in tasks["report"]["runs"]] == ["done"]
    assert tasks["for you"]["runs"] == []


def test_a_scripted_worker_finishes_with_ea_task_done(make_daemon, agent_cli):
    def script(request):
        run_ea(request, "task", "done", "report", "--gist", "shipped", "--ref", "r.md")
        return [TextDelta("bye")]

    daemon = make_daemon(FakeLauncher(script))
    thread = daemon.store.create_thread("t", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    create(ea, "report", "--assignee", "researcher")

    wait_for(lambda: show(ea, "report")["status"] == "done")
    runs_ended(daemon)

    task = show(ea, "report")
    assert task["result_gist"] == "shipped"
    assert [r["outcome"] for r in task["runs"]] == ["done"]


def test_worker_progress_defaults_to_its_task_in_the_tasks_thread(
    make_daemon, agent_cli
):
    def script(request):
        run_ea(request, "post", "progress", "half way")
        run_ea(request, "task", "done", "report", "--gist", "ok")
        return []

    daemon = make_daemon(FakeLauncher(script))
    thread = daemon.store.create_thread("t", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    task = create(ea, "report", "--assignee", "researcher")

    wait_for(lambda: show(ea, "report")["status"] == "done")

    [item] = [i for i in daemon.store.list_items(thread.id) if i.type == "progress"]
    assert (item.author, item.body["task"]) == ("researcher", task["id"])


def test_a_failed_run_reaches_the_assistant_as_a_notice(make_daemon, agent_cli):
    daemon = make_daemon(FakeLauncher(lambda r: [TextDelta("no luck")]))
    thread = daemon.store.create_thread("t", "assistant")
    ea = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))
    task = create(ea, "report", "--assignee", "researcher")

    notices = wait_for(lambda: daemon.ledger.list_notices("assistant"))

    assert notices[0].task_id == task["id"]
    assert show(ea, "report")["status"] == "blocked"


def progress_card(daemon, thread):
    [card] = [i for i in daemon.store.list_items(thread.id) if i.type == "progress"]
    return card.body


def started(assistant, name):
    create(assistant, name)
    assistant("post", "progress", "under way", "--task", name)


def test_finishing_a_task_settles_its_progress_card_with_the_result(idle):
    daemon, assistant = idle.daemon, idle
    started(assistant, "report")

    assistant("task", "done", "report", "--gist", "shipped")

    card = progress_card(daemon, assistant.thread)
    assert (card["state"], card["text"]) == ("done", "shipped")


def test_cancelling_a_task_settles_its_progress_card_as_cancelled(idle):
    daemon, assistant = idle.daemon, idle
    started(assistant, "report")

    assistant("task", "cancel", "report")

    assert progress_card(daemon, assistant.thread)["state"] == "cancelled"


def test_blocking_a_task_settles_its_progress_card_with_the_reason(idle):
    daemon, assistant = idle.daemon, idle
    started(assistant, "report")

    assistant("task", "block", "report", "--reason", "no access")

    card = progress_card(daemon, assistant.thread)
    assert (card["state"], card["text"]) == ("blocked", "no access")


def test_assigning_a_task_leaves_its_progress_card_running(idle):
    # Created for the principal, so no session has it yet; the assignee's session then
    # hangs. A launcher that returns at once ends the worker unfinished, which settles
    # the card as blocked, and the test raced that.
    create(idle, "report", "--assignee", "principal", "--due", "2030-01-01")
    idle("post", "progress", "under way", "--task", "report")

    assert idle("task", "assign", "report", "researcher").exit_code == 0

    assert progress_card(idle.daemon, idle.thread)["state"] == "running"


def test_list_shows_only_live_tasks_unless_all(idle):
    assistant = idle
    for name in ("live", "finished", "dropped"):
        create(assistant, name)
    assistant("task", "done", "finished", "--gist", "ok")
    assistant("task", "cancel", "dropped")

    live = json.loads(assistant("task", "list", "--json").output)
    every = json.loads(assistant("task", "list", "--all", "--json").output)

    assert [t["name"] for t in live] == ["live"]
    assert [t["name"] for t in every] == ["live", "finished", "dropped"]


def test_show_says_whether_each_blocker_is_still_open(idle):
    assistant = idle
    create(assistant, "A")
    create(assistant, "B")
    assistant("task", "depend", "B", "--on", "A")

    before = show(assistant, "B")["blockers"]
    assistant("task", "done", "A", "--gist", "ok")
    after = show(assistant, "B")["blockers"]

    assert [(b["name"], b["status"]) for b in before] == [("A", "running")]
    assert [(b["name"], b["status"]) for b in after] == [("A", "done")]


def test_show_names_blockers_and_prints_the_brief(idle):
    assistant = idle
    create(assistant, "A")
    create(assistant, "B", "--brief", "write it up", "--blocked-by", "A")

    out = assistant("task", "show", "B").output

    assert "A (running)" in out
    assert "write it up" in out
