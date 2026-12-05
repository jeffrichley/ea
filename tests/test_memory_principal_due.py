"""A commitment the principal owes by a date is an item on the ledger, and one action
settles both sides: driven through the verbs and the daemon's principal routes.

Internals, with reason: the ledger and the Store file are read directly to see what the
verbs and routes left behind; every change under test is made through `ea` or the API."""

import sqlite3
from types import SimpleNamespace

import pytest

from ea import exitcodes

OWED = ("--owed-by", "principal", "--due", "2026-12-24")


@pytest.fixture
def dana(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "my dentist", "--source", "chat")
    return memory_ea


def commit(ea, title, *extra):
    return ea(
        "write",
        "commitment",
        "--title",
        title,
        "--about",
        "Dana",
        "--source",
        "chat",
        *extra,
    )


def rid(result):
    assert result.exit_code == 0, result.output
    return result.output.split()[0]


def items(daemon):
    return [t for t in daemon.ledger.tasks() if t.assignee == "principal"]


def record(memory_db, ref):
    with sqlite3.connect(memory_db) as db:
        return db.execute(
            "SELECT valid_to, fields FROM records WHERE id = ?", (int(ref[1:]),)
        ).fetchone()


def ending_reasons(memory_db):
    with sqlite3.connect(memory_db) as db:
        return [
            row[0]
            for row in db.execute(
                "SELECT reason FROM change_log WHERE action = 'end' ORDER BY id"
            )
        ]


def test_an_owed_commitment_with_a_due_date_is_a_principal_task_linked_to_its_record(
    dana, daemon
):
    ref = rid(commit(dana, "Send Dana the lease", *OWED))

    (task,) = items(daemon)
    assert (task.name, task.requester, task.status) == (
        "Send Dana the lease",
        "assistant",
        "open",
    )
    assert task.due.startswith("2026-12-24")
    assert ref in task.brief
    assert "assistant" in task.brief


def test_the_debtor_is_stored_beside_the_due_date(dana, memory_db):
    ref = rid(commit(dana, "Send Dana the lease", *OWED))

    assert '"owed_by": "principal"' in record(memory_db, ref)[1]


@pytest.mark.parametrize(
    "flags",
    [
        ("--owed-by", "principal"),
        ("--due", "2026-12-24"),
    ],
    ids=["owed without a date", "a date without an owner"],
)
def test_only_owed_by_the_principal_and_dated_makes_an_item(dana, daemon, flags):
    assert commit(dana, "Send Dana the lease", *flags).exit_code == 0

    assert items(daemon) == []


def test_owed_by_anyone_but_the_principal_is_a_usage_error(dana, daemon):
    result = commit(
        dana, "Send Dana the lease", "--owed-by", "dana", "--due", "2026-12-24"
    )

    assert result.exit_code == exitcodes.USAGE
    assert items(daemon) == []


def test_owed_by_on_another_kind_is_a_usage_error(dana):
    result = dana(
        "write",
        "fact",
        "--title",
        "Dana is a dentist",
        "--about",
        "Dana",
        "--source",
        "chat",
        "--owed-by",
        "principal",
    )

    assert result.exit_code == exitcodes.USAGE


def test_the_principal_finishing_the_task_ends_the_record(dana, daemon, memory_db):
    ref = rid(commit(dana, "Send Dana the lease", *OWED))
    (task,) = items(daemon)

    done = daemon.client.post(f"/tasks/{task.id}/done", json={})

    assert done.status_code == 200
    assert record(memory_db, ref)[0] is not None
    assert ending_reasons(memory_db) == ["done by the principal"]


def test_cancelling_the_task_ends_the_record(dana, daemon, memory_db):
    ref = rid(commit(dana, "Send Dana the lease", *OWED))
    (task,) = items(daemon)

    assert dana("task", "cancel", task.id).exit_code == 0

    assert record(memory_db, ref)[0] is not None
    assert ending_reasons(memory_db) == ["cancelled"]


def test_superseding_moves_the_task_instead_of_making_a_second(dana, daemon):
    old = rid(commit(dana, "Send Dana the lease", *OWED))
    (before,) = items(daemon)

    new = rid(
        commit(
            dana,
            "Send Dana the signed lease",
            "--owed-by",
            "principal",
            "--due",
            "2027-01-10",
            "--supersedes",
            old,
        )
    )

    (after,) = items(daemon)
    assert after.id == before.id
    assert (after.name, after.status) == ("Send Dana the signed lease", "open")
    assert after.due.startswith("2027-01-10")
    assert new in after.brief


def test_the_moved_task_still_ends_the_new_record(dana, daemon, memory_db):
    old = rid(commit(dana, "Send Dana the lease", *OWED))
    new = rid(
        commit(
            dana,
            "Send Dana the signed lease",
            *OWED,
            "--supersedes",
            old,
        )
    )
    (task,) = items(daemon)

    daemon.client.post(f"/tasks/{task.id}/done", json={})

    assert record(memory_db, new)[0] is not None
    assert record(memory_db, old)[0] is None


def test_superseding_by_something_the_principal_does_not_owe_cancels_the_task(
    dana, daemon
):
    old = rid(commit(dana, "Send Dana the lease", *OWED))

    commit(dana, "Dana sends the lease herself", "--supersedes", old)

    assert [t.status for t in items(daemon)] == ["cancelled"]


def test_ending_the_commitment_cancels_the_task_once(dana, daemon, memory_db):
    ref = rid(commit(dana, "Send Dana the lease", *OWED))

    assert dana("end", ref, "--reason", "Dana dropped it").exit_code == 0

    assert [t.status for t in items(daemon)] == ["cancelled"]
    assert ending_reasons(memory_db) == ["Dana dropped it"]


def test_ending_a_commitment_the_principal_does_not_owe_leaves_the_ledger_alone(
    dana, daemon
):
    ref = rid(commit(dana, "Bring Dana a gift", "--due", "2026-12-24"))

    assert dana("end", ref, "--reason", "done").exit_code == 0

    assert items(daemon) == []


def test_forgetting_the_record_cancels_its_task(dana, daemon, agent_cli):
    ref = rid(commit(dana, "Send Dana the lease", *OWED))
    terminal = agent_cli(daemon)

    result = terminal("forget", ref, "--store", "assistant")

    assert result.exit_code == 0, result.output
    assert [t.status for t in items(daemon)] == ["cancelled"]


def test_forgetting_the_entity_cancels_the_tasks_of_its_commitments(
    dana, daemon, agent_cli
):
    commit(dana, "Send Dana the lease", *OWED)
    terminal = agent_cli(daemon)

    result = terminal("forget", "Dana", "--store", "assistant")

    assert result.exit_code == 0, result.output
    assert [t.status for t in items(daemon)] == ["cancelled"]


def test_when_the_daemon_cannot_be_told_forget_fails_and_names_what_is_left(
    dana, daemon, agent_cli, memory_db
):
    ref = rid(commit(dana, "Send Dana the lease", *OWED))
    gone = SimpleNamespace(url="http://127.0.0.1:9")

    result = agent_cli(gone)("forget", ref, "--store", "assistant")

    assert result.exit_code == exitcodes.FAILED
    assert "still on your list" in result.output
    assert record(memory_db, ref) is None
    assert [t.status for t in items(daemon)] == ["open"]
