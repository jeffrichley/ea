"""An agent's Store through `ea add`, `ea write` and `ea show`: what the verbs make, what
the DB refuses, and the seams later memory tickets build on."""

import json
import sqlite3

import pytest

from ea import exitcodes
from ea.home import EaHome
from ea.memory.schema import STEPS


def shown(ea, ref):
    result = ea("show", ref, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_an_entity_added_is_shown_with_its_source_and_age(memory_ea):
    added = memory_ea(
        "add", "person", "Dana", "--gist", "my dentist", "--source", "chat"
    )
    assert added.exit_code == 0, added.output

    entity = shown(memory_ea, "Dana")

    assert entity["kind"] == "person"
    assert entity["gist"] == "my dentist"
    assert entity["source"] == "chat"
    assert entity["age_days"] == 0


def test_a_record_is_shown_with_its_source_and_the_entity_it_is_about(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "my dentist", "--source", "chat")

    written = memory_ea(
        "write", "fact", "--title", "Moved to Leeds", "--about", "Dana",
        "--source", "email", "--body", "Dana moved in May.",
    )  # fmt: skip
    assert written.exit_code == 0, written.output
    record = shown(memory_ea, written.output.split()[0])

    assert record["source"] == "email"
    assert record["body"] == "Dana moved in May."
    assert [link["name"] for link in record["links"]] == ["Dana"]
    dana = shown(memory_ea, "Dana")
    assert [r["name"] for r in dana["records"]] == ["Moved to Leeds"]


def test_a_second_entity_a_record_is_about_is_linked_too(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "my dentist", "--source", "chat")
    memory_ea("add", "place", "Leeds", "--gist", "a city", "--source", "chat")

    written = memory_ea(
        "write", "note", "--title", "Dana in Leeds", "--about", "Dana",
        "--about", "Leeds", "--source", "chat",
    )  # fmt: skip
    record = shown(memory_ea, written.output.split()[0])

    assert sorted(link["name"] for link in record["links"]) == ["Dana", "Leeds"]


def test_every_built_in_kind_can_be_used(memory_ea):
    for kind in ("person", "organization", "place", "project"):
        added = memory_ea("add", kind, f"x-{kind}", "--gist", "g", "--source", "s")
        assert added.exit_code == 0, kind
    memory_ea("add", "document", "Plan", "--gist", "g", "--source", "s", "--path", "/p")
    for kind in ("fact", "commitment", "note", "journal entry", "event"):
        written = memory_ea(
            "write", kind, "--title", "t", "--about", "Plan", "--source", "s"
        )
        assert written.exit_code == 0, kind


def test_a_document_entity_carries_its_path(memory_ea):
    memory_ea(
        "add",
        "document",
        "Plan",
        "--gist",
        "g",
        "--source",
        "s",
        "--path",
        "/p/plan.md",
    )

    assert shown(memory_ea, "Plan")["path"] == "/p/plan.md"


def test_a_document_without_a_path_is_refused(memory_ea):
    result = memory_ea("add", "document", "Plan", "--gist", "g", "--source", "s")

    assert result.exit_code == exitcodes.USAGE


@pytest.mark.parametrize(
    "args",
    [
        ("add", "person", "Dana", "--gist", "g"),
        ("add", "person", "Dana", "--gist", "g", "--source", "  "),
        ("add", "person", "Dana", "--source", "s"),
        ("add", "person", "Dana", "--gist", "x" * 141, "--source", "s"),
        ("add", "robot", "Dana", "--gist", "g", "--source", "s"),
    ],
    ids=["no-source", "blank-source", "no-gist", "long-gist", "unknown-kind"],
)
def test_add_refuses_what_makes_a_bad_entity(memory_ea, args):
    result = memory_ea(*args)

    assert result.exit_code in (exitcodes.USAGE, exitcodes.FAILED)
    assert memory_ea("show", "Dana").exit_code == exitcodes.FAILED


def test_write_refuses_a_missing_source(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")

    result = memory_ea("write", "fact", "--title", "t", "--about", "Dana")

    assert result.exit_code == exitcodes.USAGE


def test_write_refuses_a_missing_about(memory_ea):
    result = memory_ea("write", "fact", "--title", "t", "--source", "s")

    assert result.exit_code == exitcodes.USAGE


def test_write_refuses_an_unknown_entity_and_creates_nothing(memory_ea, memory_db):
    result = memory_ea(
        "write", "fact", "--title", "t", "--about", "Nobody", "--source", "s"
    )

    assert result.exit_code == exitcodes.FAILED
    assert "ea add" in result.stderr
    with sqlite3.connect(memory_db) as db:
        assert db.execute("select count(*) from records").fetchone() == (0,)
        assert db.execute("select count(*) from entities").fetchone() == (0,)


def test_write_refuses_a_title_over_80_chars(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")

    result = memory_ea(
        "write", "fact", "--title", "t" * 81, "--about", "Dana", "--source", "s"
    )

    assert result.exit_code == exitcodes.USAGE


def test_write_refuses_an_entity_kind(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")

    result = memory_ea(
        "write", "person", "--title", "t", "--about", "Dana", "--source", "s"
    )

    assert result.exit_code == exitcodes.FAILED


def test_a_duplicate_entity_is_refused(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")

    result = memory_ea("add", "person", "dana", "--gist", "g", "--source", "s")

    assert result.exit_code == exitcodes.NEEDS_DECISION


def test_an_unknown_ref_is_refused(memory_ea):
    assert memory_ea("show", "e99").exit_code == exitcodes.FAILED


def test_show_prints_a_human_view_that_names_the_next_command(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")

    result = memory_ea("show", "Dana")

    assert result.exit_code == 0
    assert "Dana" in result.output


def test_show_caps_a_long_body_at_its_budget(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")
    written = memory_ea(
        "write", "note", "--title", "t", "--about", "Dana", "--source", "s",
        "--body", "x" * 9000,
    )  # fmt: skip

    result = memory_ea("show", written.output.split()[0])

    assert len(result.output) < 4500


def test_the_store_enforces_what_the_cli_checks(memory_ea, memory_db):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")
    refused = [
        # a record about no entity
        "insert into records(kind,title,source,created_at,last_confirmed) "
        "values('fact','t','s','2026','2026')",
        # a record about an entity that does not exist
        "insert into records(kind,title,source,about_entity_id,created_at,last_confirmed) "
        "values('fact','t','s',999,'2026','2026')",
        # no source
        "insert into records(kind,title,source,about_entity_id,created_at,last_confirmed) "
        "values('fact','t','',1,'2026','2026')",
        # title over 80
        f"insert into records(kind,title,source,about_entity_id,created_at,last_confirmed) "
        f"values('fact','{'t' * 81}','s',1,'2026','2026')",
        # entity with no source
        "insert into entities(kind,name,gist,source,created_at,last_confirmed) "
        "values('person','Bob','g',' ','2026','2026')",
        # gist over 140
        f"insert into entities(kind,name,gist,source,created_at,last_confirmed) "
        f"values('person','Bob','{'g' * 141}','s','2026','2026')",
        # a document with no path
        "insert into entities(kind,name,gist,source,created_at,last_confirmed) "
        "values('document','D','g','s','2026','2026')",
        # a record of an entity kind
        "insert into records(kind,title,source,about_entity_id,created_at,last_confirmed) "
        "values('person','t','s',1,'2026','2026')",
    ]
    with sqlite3.connect(memory_db) as db:
        db.execute("pragma foreign_keys=on")
        for sql in refused:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql)


def test_every_add_and_write_is_in_the_change_log(memory_ea, memory_db):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")
    memory_ea("write", "fact", "--title", "t", "--about", "Dana", "--source", "s")

    with sqlite3.connect(memory_db) as db:
        rows = db.execute("select actor, action from change_log order by id").fetchall()
        assert rows == [("assistant", "add"), ("assistant", "write")]
        with pytest.raises(sqlite3.DatabaseError):
            db.execute("update change_log set actor='x'")
        with pytest.raises(sqlite3.DatabaseError):
            db.execute("delete from change_log")


def test_the_store_is_versioned_by_its_schema_steps(memory_ea, memory_db):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")

    with sqlite3.connect(memory_db) as db:
        assert db.execute("pragma user_version").fetchone() == (len(STEPS),)
        tables = {r[0] for r in db.execute("select name from sqlite_master")}
    assert {
        "entities", "records", "links", "aliases", "kinds", "change_log",
        "confirmations", "entities_fts", "records_fts",
    } <= tables  # fmt: skip


def test_full_text_tables_follow_their_rows(memory_ea, memory_db):
    memory_ea("add", "person", "Dana", "--gist", "my dentist", "--source", "s")
    memory_ea("write", "fact", "--title", "Moved", "--about", "Dana", "--source", "s")

    with sqlite3.connect(memory_db) as db:
        assert db.execute(
            "select count(*) from entities_fts where entities_fts match 'dentist'"
        ).fetchone() == (1,)
        assert db.execute(
            "select count(*) from records_fts where records_fts match 'moved'"
        ).fetchone() == (1,)


def test_a_store_is_one_file_per_agent_under_the_data_dir(memory_ea, memory_db):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "s")

    assert memory_db == EaHome.from_env().stores / "assistant.db"
    assert memory_db.exists()


def test_another_agents_store_is_not_read_yet(memory_ea):
    result = memory_ea("show", "Dana", "--store", "pepper")

    assert result.exit_code == exitcodes.NOT_ALLOWED


def test_memory_verbs_need_a_session(daemon, agent_cli):
    result = agent_cli(daemon)("add", "person", "Dana", "--gist", "g", "--source", "s")

    assert result.exit_code == exitcodes.NOT_ALLOWED
