"""Links, aliases and pins through `ea link`, `ea alias` and `ea pin`: the edges, names
and pins a Store holds, and the exit codes of what the verbs refuse."""

import json
import sqlite3

import pytest

from ea import exitcodes


def rows(db_path, sql, args=()):
    with sqlite3.connect(db_path) as db:
        return db.execute(sql, args).fetchall()


def shown(ea, ref):
    result = ea("show", ref, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


@pytest.fixture
def people(memory_ea):
    for kind, name in (("person", "Dana"), ("organization", "Acme"), ("person", "Sam")):
        memory_ea("add", kind, name, "--gist", f"{name} gist", "--source", "chat")
    memory_ea(
        "write", "fact", "--title", "Dana works at Acme", "--about", "Dana",
        "--source", "chat",
    )  # fmt: skip
    return memory_ea


def test_a_link_between_entities_is_stored_and_shown_from_both_ends(people, memory_db):
    result = people("link", "Dana", "works at", "Acme")

    assert result.exit_code == 0, result.output
    assert rows(
        memory_db,
        "SELECT from_kind, from_id, to_kind, to_id FROM links WHERE type = 'works at'",
    ) == [("entity", 1, "entity", 2)]
    assert {"ref": "e2", "kind": "organization", "name": "Acme"}.items() <= next(
        e for e in shown(people, "Dana")["links"] if e["type"] == "works at"
    ).items()
    [back] = [e for e in shown(people, "Acme")["links"] if e["type"] == "works at"]
    assert back["direction"] == "in"


def test_a_record_can_be_linked_to_an_entity(people, memory_db):
    people("link", "r1", "mentions", "Sam")

    assert rows(
        memory_db, "SELECT from_kind, to_kind FROM links WHERE type = 'mentions'"
    ) == [("record", "entity")]
    assert any(e["type"] == "mentions" for e in shown(people, "r1")["links"])


def test_linking_twice_keeps_one_edge(people, memory_db):
    people("link", "Dana", "knows", "Sam")
    again = people("link", "Dana", "knows", "Sam")

    assert again.exit_code == 0
    assert rows(memory_db, "SELECT count(*) FROM links WHERE type = 'knows'") == [(1,)]


def test_unlink_removes_only_that_edge(people, memory_db):
    people("link", "Dana", "knows", "Sam")
    people("link", "Dana", "works at", "Acme")

    result = people("unlink", "Dana", "knows", "Sam")

    assert result.exit_code == 0, result.output
    assert rows(memory_db, "SELECT type FROM links WHERE type != 'about'") == [
        ("works at",)
    ]


def test_unlinking_an_edge_that_is_not_there_exits_1(people):
    assert people("unlink", "Dana", "knows", "Sam").exit_code == exitcodes.FAILED


def test_linking_an_unknown_thing_exits_1(people, memory_db):
    assert people("link", "Dana", "knows", "Nobody").exit_code == exitcodes.FAILED
    assert people("link", "Dana", "knows", "r99").exit_code == exitcodes.FAILED
    assert rows(memory_db, "SELECT count(*) FROM links WHERE type = 'knows'") == [(0,)]


@pytest.mark.parametrize("reserved", ["about", "supersedes", "superseded_by"])
def test_the_types_other_verbs_own_are_refused(people, reserved):
    assert people("link", "Dana", reserved, "Sam").exit_code == exitcodes.USAGE
    assert people("unlink", "r1", reserved, "Dana").exit_code == exitcodes.USAGE


def test_an_alias_names_the_entity(people, memory_db):
    result = people("alias", "add", "Dana", "Dr Dana")

    assert result.exit_code == 0, result.output
    assert shown(people, "Dana")["aliases"] == ["Dr Dana"]
    assert rows(memory_db, "SELECT alias, strict FROM aliases") == [("Dr Dana", 0)]


def test_a_taken_bare_alias_warns_and_suggests_a_qualified_one_but_is_added(
    people, memory_db
):
    people("alias", "add", "Dana", "Doc")

    result = people("alias", "add", "Sam", "doc")

    assert result.exit_code == 0, result.output
    assert "e1" in result.output  # names who has it
    assert "doc Sam" in result.output  # the suggested qualified alias
    assert rows(memory_db, "SELECT count(*) FROM aliases") == [(2,)]


def test_an_alias_equal_to_another_entitys_name_warns_too(people, memory_db):
    result = people("alias", "add", "Sam", "Acme")

    assert result.exit_code == 0
    assert "Acme Sam" in result.output
    assert rows(memory_db, "SELECT count(*) FROM aliases") == [(1,)]


def test_an_alias_nobody_has_gives_no_warning(people):
    result = people("alias", "add", "Dana", "Dr Dana")

    assert "warn" not in result.output.lower()


def test_marking_an_alias_strict_logs_who_when_and_why(people, memory_db):
    people("alias", "add", "Dana", "Doc")

    result = people("alias", "strict", "Dana", "Doc", "--reason", "Sam is Doc too")

    assert result.exit_code == 0, result.output
    assert rows(memory_db, "SELECT strict FROM aliases") == [(1,)]
    [(actor, at, reason)] = rows(
        memory_db,
        "SELECT actor, at, reason FROM change_log WHERE action = 'alias strict'",
    )
    assert (actor, reason) == ("assistant", "Sam is Doc too")
    assert at


def test_strict_needs_a_reason(people, memory_db):
    people("alias", "add", "Dana", "Doc")

    assert people("alias", "strict", "Dana", "Doc").exit_code == exitcodes.USAGE
    assert rows(memory_db, "SELECT strict FROM aliases") == [(0,)]


def test_removing_an_alias(people, memory_db):
    people("alias", "add", "Dana", "Doc")

    result = people("alias", "rm", "Dana", "doc")

    assert result.exit_code == 0, result.output
    assert rows(memory_db, "SELECT count(*) FROM aliases") == [(0,)]


def test_strict_and_rm_of_an_alias_the_entity_lacks_exit_1(people):
    assert people("alias", "rm", "Dana", "Doc").exit_code == exitcodes.FAILED
    assert (
        people("alias", "strict", "Dana", "Doc", "--reason", "x").exit_code
        == exitcodes.FAILED
    )


def test_pin_sets_and_off_clears_it(people, memory_db):
    assert people("pin", "Dana").exit_code == 0
    assert rows(memory_db, "SELECT name, pin FROM entities ORDER BY id") == [
        ("Dana", 1), ("Acme", 0), ("Sam", 0),
    ]  # fmt: skip

    assert people("pin", "Dana", "--off").exit_code == 0
    assert rows(memory_db, "SELECT pin FROM entities WHERE name = 'Dana'") == [(0,)]


def test_pinning_an_unknown_entity_exits_1(people):
    assert people("pin", "Nobody").exit_code == exitcodes.FAILED


def test_forgetting_an_entity_removes_its_links_aliases_and_pin(people, cli, memory_db):
    people("link", "Dana", "works at", "Acme")
    people("alias", "add", "Dana", "Dr Dana")
    people("pin", "Dana")

    result = cli("forget", "Dana", "--store", "assistant")

    assert result.exit_code == 0, result.output
    assert rows(memory_db, "SELECT count(*) FROM links") == [(0,)]
    assert rows(memory_db, "SELECT count(*) FROM aliases") == [(0,)]
    assert rows(memory_db, "SELECT count(*) FROM entities WHERE pin = 1") == [(0,)]
