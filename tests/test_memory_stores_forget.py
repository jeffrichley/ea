"""Reading across Stores (`--store`), and `ea forget`, the principal's hard delete.

Internals, with reason: another agent's Store is built directly (no verb makes one for a
non-Assistant agent yet); every behaviour under test is driven through the CLI."""

import json
import sqlite3

import pytest

from ea import exitcodes
from ea.home import EaHome
from ea.memory.store import MemoryStore
from ea.memory.write import add_entity, write_record
from helpers import SOURCE, fixed_clock


@pytest.fixture
def worker_db(memory_ea):
    """A second agent's Store, written directly (the Workforce has not landed)."""
    path = EaHome.from_env().store_path("worker")
    store = MemoryStore.open(path, fixed_clock())
    add_entity(
        store, kind="person", name="Wren", gist="a bird", source="chat", actor="worker"
    )
    write_record(
        store,
        kind="note",
        title="Pelican sighting",
        about=["Wren"],
        source="chat",
        actor="worker",
        body="saw a pelican",
    )
    store.close()
    return path


@pytest.fixture
def worker_ea(daemon, agent_cli):
    """`ea <args>` as a non-Assistant agent's session."""
    thread = daemon.store.create_thread("a topic", "assistant")
    return agent_cli(daemon, daemon.tokens.issue("worker", thread.id))


def _count(path, table):
    with sqlite3.connect(path) as db:
        return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def _own(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "my dentist", *SOURCE)


READ_VERBS = [
    ("show", "Wren"),
    ("find", "pelican"),
    ("timeline",),
]


@pytest.mark.parametrize("verb", READ_VERBS, ids=lambda v: v[0])
def test_the_assistant_reads_another_agents_store_with_store(
    memory_ea, worker_db, verb
):
    result = memory_ea(*verb, "--store", "worker", "--json")

    assert result.exit_code == 0
    assert "Wren" in result.output or "Pelican" in result.output


def test_store_reads_that_agent_and_not_the_assistants_own(memory_ea, worker_db):
    _own(memory_ea)

    own = json.loads(memory_ea("find", "dana", "--json").output)
    theirs = json.loads(memory_ea("find", "dana", "--store", "worker", "--json").output)

    assert [h["ref"] for h in own] == ["e1"]
    assert theirs == []


def test_a_read_across_stores_never_writes_the_other_file(memory_ea, worker_db):
    before = worker_db.read_bytes()

    memory_ea("show", "Wren", "--store", "worker")

    assert worker_db.read_bytes() == before


def test_the_assistant_naming_its_own_store_reads_its_own(memory_ea):
    _own(memory_ea)

    result = memory_ea("find", "dana", "--store", "assistant", "--json")

    assert [h["ref"] for h in json.loads(result.output)] == ["e1"]


def test_store_of_an_agent_with_no_store_is_refused(memory_ea):
    result = memory_ea("find", "x", "--store", "nobody")

    assert result.exit_code == exitcodes.FAILED


def test_a_store_name_that_is_a_path_is_refused(memory_ea, worker_db):
    result = memory_ea("find", "x", "--store", "../stores/worker")

    assert result.exit_code == exitcodes.USAGE


def test_a_write_naming_another_store_is_refused(memory_ea, worker_db):
    before = _count(worker_db, "entities")

    result = memory_ea(
        "add", "person", "Zed", "--gist", "g", *SOURCE, "--store", "worker"
    )

    assert result.exit_code != 0
    assert _count(worker_db, "entities") == before


def test_the_store_option_on_a_write_is_refused_at_the_seam(memory_ea):
    from ea.memory.cli_common import open_store

    with pytest.raises(Exception) as refused:  # noqa: PT011 -- the refusal's code is the fact
        open_store(write=True, store="worker")

    assert refused.value.code == exitcodes.NOT_ALLOWED


def test_another_agent_may_not_read_a_store(worker_ea, worker_db):
    result = worker_ea("show", "Wren", "--store", "worker2")

    assert result.exit_code == exitcodes.NOT_ALLOWED


def test_the_refusal_names_the_question_task_command(worker_ea, worker_db):
    result = worker_ea("find", "pelican", "--store", "assistant")

    assert result.exit_code == exitcodes.NOT_ALLOWED
    assert "ea task create" in result.output
    assert "--kind question" in result.output


def test_another_agent_reads_its_own_store_as_before(worker_ea, worker_db):
    result = worker_ea("find", "pelican", "--store", "worker", "--json")

    assert result.exit_code == 0


def test_the_principal_reads_any_store_with_no_token(cli, worker_db):
    result = cli("show", "Wren", "--store", "worker", "--json")

    assert result.exit_code == 0
    assert json.loads(result.output)["name"] == "Wren"


def test_with_no_token_and_no_store_there_is_no_store_to_read(cli, worker_db):
    result = cli("find", "pelican")

    assert result.exit_code == exitcodes.NOT_ALLOWED


# forget


def test_the_principal_forgets_a_record_with_its_history(cli, worker_db):
    result = cli("forget", "r1", "--store", "worker")

    assert result.exit_code == 0
    assert _count(worker_db, "records") == 0
    with sqlite3.connect(worker_db) as db:
        left = db.execute(
            "SELECT count(*) FROM change_log WHERE subject_kind = 'record'"
            " AND action != 'forget'"
        ).fetchone()[0]
        links = db.execute(
            "SELECT count(*) FROM links WHERE from_kind = 'record'"
        ).fetchone()[0]
        confirmations = db.execute(
            "SELECT count(*) FROM confirmations WHERE subject_kind = 'record'"
        ).fetchone()[0]
    assert (left, links, confirmations) == (0, 0, 0)


def test_forgetting_a_record_leaves_the_entity(cli, worker_db):
    cli("forget", "r1", "--store", "worker")

    assert _count(worker_db, "entities") == 1


def test_forgetting_removes_the_full_text_rows(cli, worker_db):
    cli("forget", "r1", "--store", "worker")

    with sqlite3.connect(worker_db) as db:
        hits = db.execute(
            "SELECT count(*) FROM records_fts WHERE records_fts MATCH 'pelican'"
        ).fetchone()[0]
    assert hits == 0
    found = json.loads(
        cli("find", "pelican", "--history", "--store", "worker", "--json").output
    )
    assert found == []


def test_the_principal_forgets_an_entity_and_what_hangs_on_it(cli, worker_db):
    result = cli("forget", "Wren", "--store", "worker")

    assert result.exit_code == 0
    assert (_count(worker_db, "entities"), _count(worker_db, "records")) == (0, 0)
    assert _count(worker_db, "links") == 0
    with sqlite3.connect(worker_db) as db:
        hits = db.execute(
            "SELECT count(*) FROM entities_fts WHERE entities_fts MATCH 'wren'"
        ).fetchone()[0]
    assert hits == 0


def test_a_record_about_another_entity_too_is_re_pointed_not_deleted(cli, worker_db):
    store = MemoryStore.open(worker_db, fixed_clock())
    add_entity(
        store, kind="person", name="Pip", gist="a pup", source="chat", actor="worker"
    )
    write_record(
        store,
        kind="note",
        title="Shared walk",
        about=["Wren", "Pip"],
        source="chat",
        actor="worker",
        body="walked together",
    )
    store.close()

    assert cli("forget", "Wren", "--store", "worker").exit_code == 0

    shown = json.loads(cli("show", "r2", "--store", "worker", "--json").output)
    assert shown["title"] == "Shared walk"
    with sqlite3.connect(worker_db) as db:
        about = db.execute(
            "SELECT e.name FROM records r JOIN entities e ON e.id = r.about_entity_id"
            " WHERE r.id = 2"
        ).fetchall()
        gone = db.execute("SELECT count(*) FROM records WHERE id = 1").fetchone()[0]
    assert (about, gone) == ([("Pip",)], 0)


def test_forgetting_leaves_a_tombstone_with_no_content(cli, worker_db):
    cli("forget", "r1", "--store", "worker")

    with sqlite3.connect(worker_db) as db:
        rows = db.execute(
            "SELECT actor, action, subject_id FROM change_log WHERE subject_kind = 'record'"
        ).fetchall()
    assert rows == [("principal", "forget", "1")]


def test_forget_refuses_when_the_change_log_stays_append_only_after(cli, worker_db):
    cli("forget", "r1", "--store", "worker")

    with sqlite3.connect(worker_db) as db, pytest.raises(sqlite3.DatabaseError):
        db.execute("DELETE FROM change_log")


def test_an_unknown_thing_is_refused_and_nothing_changes(cli, worker_db):
    result = cli("forget", "r99", "--store", "worker")

    assert result.exit_code == exitcodes.FAILED
    assert _count(worker_db, "records") == 1


def test_forget_needs_the_store_to_act_on(cli, worker_db):
    result = cli("forget", "r1")

    assert result.exit_code == exitcodes.USAGE


def test_forget_does_not_create_a_store(cli, ea_home):
    result = cli("forget", "r1", "--store", "nobody")

    assert result.exit_code == exitcodes.FAILED
    assert not EaHome.from_env().store_path("nobody").exists()


def test_an_agent_token_may_not_forget(worker_ea, worker_db):
    result = worker_ea("forget", "r1", "--store", "worker")

    assert result.exit_code == exitcodes.NOT_ALLOWED
    assert _count(worker_db, "records") == 1


def test_even_the_assistants_token_may_not_forget(memory_ea, worker_db):
    result = memory_ea("forget", "r1", "--store", "worker")

    assert result.exit_code == exitcodes.NOT_ALLOWED
    assert _count(worker_db, "records") == 1


def test_the_forget_refusal_names_the_way_to_ask(memory_ea, worker_db):
    result = memory_ea("forget", "r1", "--store", "worker")

    assert "ea ask approval" in result.output


def test_kind_list_reads_another_agents_store_with_store(memory_ea, worker_db):
    result = memory_ea("kind", "list", "--store", "worker", "--json")

    assert result.exit_code == 0
    assert any(k["name"] == "person" for k in json.loads(result.output))


def test_forgetting_a_superseded_record_drops_its_links_and_confirmations(
    cli, worker_db
):
    cli(
        "write", "note", "--title", "Pelican sighting two", "--about", "Wren",
        "--source", "chat", "--supersedes", "r1", "--store", "worker",
    )  # fmt: skip
    cli("confirm", "r2", "--store", "worker")
    assert _count(worker_db, "links") > 0

    cli("forget", "r1", "--store", "worker")
    cli("forget", "r2", "--store", "worker")

    with sqlite3.connect(worker_db) as db:
        records_confirmed = db.execute(
            "SELECT count(*) FROM confirmations WHERE subject_kind = 'record'"
        ).fetchone()[0]
    assert _count(worker_db, "links") == 0
    assert records_confirmed == 0
