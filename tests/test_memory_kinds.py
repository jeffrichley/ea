"""Agent-defined kinds through `ea kind list` and `ea kind create`, and the guard that
keeps them from multiplying."""

import json
import sqlite3

import pytest

from ea import exitcodes


def create(ea, name, *extra, applies_to="record"):
    return ea(
        "kind",
        "create",
        name,
        "--applies-to",
        applies_to,
        "--description",
        "something an agent tracks",
        *extra,
    )


def fields(*names):
    return [arg for name in names for arg in ("--field", name)]


def kinds(ea):
    result = ea("kind", "list", "--json")
    assert result.exit_code == 0, result.output
    return {kind["name"]: kind for kind in json.loads(result.output)}


def log_rows(memory_db, action):
    db = sqlite3.connect(memory_db)
    return db.execute(
        "SELECT subject_id, reason, detail FROM change_log WHERE action = ?",
        (action,),
    ).fetchall()


def test_kind_list_shows_built_in_and_agent_kinds_with_fields(memory_ea):
    assert create(memory_ea, "bill", *fields("amount", "due date")).exit_code == 0

    listed = kinds(memory_ea)

    assert listed["person"]["builtin"] is True
    assert listed["bill"]["builtin"] is False
    assert listed["bill"]["description"] == "something an agent tracks"
    assert listed["bill"]["fields"] == ["amount", "due date"]
    assert listed["bill"]["applies_to"] == "record"


def test_kind_list_prints_text_without_json(memory_ea):
    create(memory_ea, "bill")

    result = memory_ea("kind", "list")

    assert result.exit_code == 0
    assert "bill" in result.output
    assert "person" in result.output


@pytest.mark.parametrize("name", ["Fact", "facts", " FACTS ", "f-a-c-t", "f_act"])
def test_a_name_that_normalizes_to_an_existing_kind_is_refused(memory_ea, name):
    result = create(memory_ea, name)

    assert result.exit_code == exitcodes.NEEDS_DECISION
    assert "--override" in result.output
    assert name.strip() not in kinds(memory_ea)


def test_a_refusal_says_when_overriding_is_right_and_wrong(memory_ea):
    result = create(memory_ea, "facts")

    assert "right" in result.output
    assert "wrong" in result.output


def test_a_name_one_edit_from_a_short_kind_is_refused(memory_ea):
    assert create(memory_ea, "bill").exit_code == 0

    assert create(memory_ea, "bil").exit_code == exitcodes.NEEDS_DECISION


def test_a_name_two_edits_from_a_long_kind_is_refused(memory_ea):
    assert create(memory_ea, "appointment").exit_code == 0

    assert create(memory_ea, "apointmant").exit_code == exitcodes.NEEDS_DECISION


def test_a_name_just_past_the_spelling_distance_is_made(memory_ea):
    assert create(memory_ea, "appointment").exit_code == 0

    assert create(memory_ea, "apointmint-x").exit_code == 0


def test_a_short_name_two_edits_away_is_made(memory_ea):
    assert create(memory_ea, "bill").exit_code == 0

    assert create(memory_ea, "bullx").exit_code == 0


def test_seventy_percent_field_overlap_is_refused(memory_ea):
    """Overlap is intersection over union: 7 shared of 10 in all is exactly 70%."""
    ten = [f"f{i}" for i in range(10)]
    assert create(memory_ea, "alpha", *fields(*ten)).exit_code == 0

    result = create(memory_ea, "omega", *fields(*ten[:7]))

    assert result.exit_code == exitcodes.NEEDS_DECISION
    assert "alpha" in result.output


def test_overlap_under_seventy_percent_of_the_union_is_made(memory_ea):
    """Seven shared fields of eleven in all is 64%: a subset plus extras is not a twin."""
    ten = [f"f{i}" for i in range(10)]
    assert create(memory_ea, "alpha", *fields(*ten)).exit_code == 0

    result = create(memory_ea, "omega", *fields(*ten[:7], "x1"))

    assert result.exit_code == 0


def test_field_overlap_is_not_asked_of_a_kind_with_no_fields(memory_ea):
    assert create(memory_ea, "alpha").exit_code == 0

    assert create(memory_ea, "omega", *fields("a", "b")).exit_code == 0


def test_override_without_a_reason_is_refused(memory_ea):
    result = create(memory_ea, "facts", "--override")

    assert result.exit_code == exitcodes.USAGE
    assert "--reason" in result.output
    assert "facts" not in kinds(memory_ea)


def test_override_with_a_reason_creates_the_kind(memory_ea):
    result = create(
        memory_ea, "facts", "--override", "--reason", "plural for a bundle of facts"
    )

    assert result.exit_code == 0, result.output
    assert "facts" in kinds(memory_ea)


def test_a_reason_without_override_does_not_bypass_the_guard(memory_ea):
    result = create(memory_ea, "facts", "--reason", "because")

    assert result.exit_code == exitcodes.NEEDS_DECISION


def test_a_created_kind_writes_a_change_log_entry(memory_ea, memory_db):
    create(memory_ea, "bill", *fields("amount"))

    [(subject, reason, detail)] = log_rows(memory_db, "kind_create")

    assert subject == "bill"
    assert reason is None
    assert json.loads(detail)["applies_to"] == "record"


def test_an_override_writes_its_reason_to_the_change_log(memory_ea, memory_db):
    create(memory_ea, "facts", "--override", "--reason", "a different grouping")

    [(subject, reason, detail)] = log_rows(memory_db, "kind_override")

    assert subject == "facts"
    assert reason == "a different grouping"
    assert "fact" in json.loads(detail)["similar"]


def test_a_refused_kind_writes_nothing_to_the_change_log(memory_ea, memory_db):
    create(memory_ea, "facts")

    assert log_rows(memory_db, "kind_create") == []
    assert log_rows(memory_db, "kind_override") == []


def test_records_of_an_agent_kind_are_written_and_read_like_built_in_ones(memory_ea):
    create(memory_ea, "bill")
    memory_ea(
        "add", "organization", "Power Co", "--gist", "utility", "--source", "chat"
    )

    written = memory_ea(
        "write",
        "bill",
        "--title",
        "March power",
        "--about",
        "Power Co",
        "--source",
        "chat",
    )
    assert written.exit_code == 0, written.output
    shown = memory_ea("show", "r1", "--json")

    assert json.loads(shown.output)["kind"] == "bill"


def test_entities_of_an_agent_entity_kind_are_added(memory_ea):
    create(memory_ea, "vehicle", applies_to="entity")

    added = memory_ea("add", "vehicle", "Civic", "--gist", "my car", "--source", "chat")

    assert added.exit_code == 0, added.output


def test_a_record_kind_is_not_taken_for_an_entity_kind(memory_ea):
    create(memory_ea, "bill")

    added = memory_ea("add", "bill", "X", "--gist", "g", "--source", "chat")

    assert added.exit_code == exitcodes.FAILED


def test_a_kind_needs_a_description_and_a_valid_scope(memory_ea):
    missing = memory_ea("kind", "create", "bill", "--applies-to", "record")
    bad = memory_ea(
        "kind", "create", "bill", "--applies-to", "thing", "--description", "d"
    )

    assert missing.exit_code == exitcodes.USAGE
    assert bad.exit_code == exitcodes.USAGE
