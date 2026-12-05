"""The principal closes their own task over `POST /tasks/{id}/done`, with an optional note
that reaches the requesting agent as a notice."""

from datetime import UTC, datetime

from ea.ledger import PRINCIPAL, NewTask


def principals_task(daemon, requester="assistant", thread_id=None, **fields):
    return daemon.ledger.create(
        NewTask(
            name="call the plumber",
            assignee=PRINCIPAL,
            requester=requester,
            thread_id=thread_id,
            due=datetime(2026, 12, 5, 9, tzinfo=UTC),
            **fields,
        )
    )


def close(daemon, task, **body):
    return daemon.client.post(f"/tasks/{task.id}/done", json=body)


def test_the_principal_closes_their_task_and_it_is_done(daemon):
    task = principals_task(daemon)

    response = close(daemon, task)

    assert response.status_code == 200
    assert response.json()["status"] == "done"
    assert daemon.ledger.require(task.id).status == "done"


def test_closing_emits_the_task_done_signal(daemon):
    task = principals_task(daemon)

    close(daemon, task)

    assert "task.done" in {s.type for s in daemon.ledger.signals.list_all()}


def test_the_note_reaches_the_requester_as_a_notice(daemon):
    thread = daemon.store.create_thread("plumbing", "assistant")
    task = principals_task(daemon, thread_id=thread.id)

    close(daemon, task, note="he comes Tuesday")

    [notice] = daemon.ledger.list_notices("assistant")
    assert "he comes Tuesday" in notice.gist
    assert notice.task_id == task.id
    assert notice.thread_id == thread.id


def test_with_no_note_the_requester_is_still_told_it_is_done(daemon):
    task = principals_task(daemon)

    close(daemon, task)

    [notice] = daemon.ledger.list_notices("assistant")
    assert task.name in notice.gist


def test_a_blank_note_counts_as_no_note(daemon):
    task = principals_task(daemon)

    close(daemon, task, note="   ")

    [notice] = daemon.ledger.list_notices("assistant")
    assert notice.gist == f"{task.name} is done"


def test_the_notice_goes_to_the_agent_that_owns_the_reminders_routine(daemon):
    task = principals_task(daemon, requester="researcher")

    close(daemon, task, note="done early")

    assert [n.agent for n in daemon.ledger.list_notices()] == ["researcher"]


def test_a_task_the_principal_asked_of_themselves_tells_no_one(daemon):
    task = principals_task(daemon, requester=PRINCIPAL)

    close(daemon, task, note="ok")

    assert daemon.ledger.list_notices() == []


def test_a_long_note_is_kept_to_the_gist_limit_in_the_notice(daemon):
    task = principals_task(daemon)

    close(daemon, task, note="x" * 500)

    [notice] = daemon.ledger.list_notices("assistant")
    assert len(notice.gist) <= 200


def test_an_agents_task_is_refused_with_the_next_step(daemon):
    task = daemon.ledger.create(
        NewTask(name="report", assignee="researcher", requester="assistant")
    )

    response = close(daemon, task)

    assert response.status_code == 403
    assert "ea task" in response.json()["detail"]
    assert daemon.ledger.require(task.id).status == "open"


def test_a_closed_task_is_refused_and_tells_no_one_twice(daemon):
    task = principals_task(daemon)
    close(daemon, task)

    again = close(daemon, task)

    assert again.status_code == 403
    assert len(daemon.ledger.list_notices()) == 1


def test_an_unknown_task_is_refused(daemon):
    response = daemon.client.post("/tasks/nope/done", json={})

    assert response.status_code == 404
