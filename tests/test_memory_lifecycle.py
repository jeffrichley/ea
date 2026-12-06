"""Records stay fresh and unduplicated: the similar-check on write, supersede, confirm and
end, driven through the verbs on a real Store."""

import json
import sqlite3
from datetime import UTC, datetime

import pytest

from ea import exitcodes
from ea.memory.store import MemoryStore


def shown(ea, ref):
    result = ea("show", ref, "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def write(ea, title, *extra, kind="fact", about="Dana"):
    return ea(
        "write", kind, "--title", title, "--about", about, "--source", "chat", *extra
    )


def rid(result):
    assert result.exit_code == 0, result.output
    return result.output.split()[0]


def current_ids(memory_db):
    store = MemoryStore.open(memory_db, lambda: datetime.now(UTC))  # noqa: TID251 -- the CLI wrote with the real clock
    ids = store.current_record_ids()
    store.close()
    return {f"r{i}" for i in ids}


@pytest.fixture
def dana(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "my dentist", "--source", "chat")
    memory_ea("add", "place", "Leeds", "--gist", "a city", "--source", "chat")
    return memory_ea


def test_a_similar_current_record_refuses_the_write_and_lists_it(dana):
    first = rid(write(dana, "Dana lives in Leeds"))

    again = write(dana, "Dana lives in Leeds now")

    assert again.exit_code == exitcodes.NEEDS_DECISION
    assert first in again.output


def test_marking_the_write_new_writes_it_anyway(dana):
    write(dana, "Dana lives in Leeds")

    again = write(dana, "Dana lives in Leeds now", "--new")

    assert again.exit_code == 0, again.output


def test_an_unlike_record_or_another_entity_or_kind_is_not_similar(dana):
    write(dana, "Dana lives in Leeds")

    assert write(dana, "Prefers morning appointments").exit_code == 0
    assert write(dana, "Dana lives in Leeds", about="Leeds").exit_code == 0
    assert write(dana, "Dana lives in Leeds", kind="note").exit_code == 0


def test_superseding_links_both_ways_and_shows_in_both_records(dana):
    old = rid(write(dana, "Dana lives in Leeds"))

    new = rid(write(dana, "Dana lives in York", "--supersedes", old))

    old_view, new_view = shown(dana, old), shown(dana, new)
    assert ("superseded_by", new) in [(e["type"], e["ref"]) for e in old_view["links"]]
    assert ("supersedes", old) in [(e["type"], e["ref"]) for e in new_view["links"]]


def test_a_superseded_record_leaves_the_current_views_but_stays_in_show(
    dana, memory_db
):
    old = rid(write(dana, "Dana lives in Leeds"))
    new = rid(write(dana, "Dana lives in York", "--supersedes", old))

    assert current_ids(memory_db) == {new}
    assert shown(dana, old)["title"] == "Dana lives in Leeds"


def test_superseding_what_is_already_superseded_needs_a_decision(dana):
    old = rid(write(dana, "Dana lives in Leeds"))
    write(dana, "Dana lives in York", "--supersedes", old)

    again = write(dana, "Dana lives in Hull", "--supersedes", old)

    assert again.exit_code == exitcodes.NEEDS_DECISION


def test_superseding_a_record_that_does_not_exist_is_refused_and_writes_nothing(
    dana, memory_db
):
    result = write(dana, "Dana lives in York", "--supersedes", "r99")

    assert result.exit_code == exitcodes.FAILED
    assert current_ids(memory_db) == set()


def test_superseding_and_marking_new_together_is_a_usage_error(dana):
    old = rid(write(dana, "Dana lives in Leeds"))

    result = write(dana, "Dana lives in York", "--supersedes", old, "--new")

    assert result.exit_code == exitcodes.USAGE


def test_confirm_resets_the_age_shown(dana, memory_db):
    record = rid(write(dana, "Dana lives in Leeds"))
    with sqlite3.connect(memory_db) as db:
        db.execute("UPDATE records SET last_confirmed = '2020-01-01T00:00:00+00:00'")
    assert shown(dana, record)["age_days"] > 365

    confirmed = dana("confirm", record, "--source", "email")

    assert confirmed.exit_code == 0, confirmed.output
    assert shown(dana, record)["age_days"] == 0


def test_confirm_without_a_source_is_a_usage_error(dana):
    record = rid(write(dana, "Dana lives in Leeds"))

    assert dana("confirm", record).exit_code == exitcodes.USAGE


def test_confirm_of_a_record_that_does_not_exist_is_refused(dana):
    assert dana("confirm", "r99", "--source", "x").exit_code == exitcodes.FAILED


def test_ending_a_record_removes_it_from_current_views_but_not_from_show(
    dana, memory_db
):
    record = rid(write(dana, "Dana lives in Leeds"))

    ended = dana("end", record, "--reason", "she moved")

    assert ended.exit_code == 0, ended.output
    assert current_ids(memory_db) == set()
    view = shown(dana, record)
    assert view["valid_to"] is not None
    assert view["title"] == "Dana lives in Leeds"


def test_ending_on_a_future_date_keeps_it_current_until_then(dana, memory_db):
    record = rid(write(dana, "Dana lives in Leeds"))

    dana("end", record, "--reason", "lease ends", "--on", "2999-01-01")

    assert current_ids(memory_db) == {record}
    assert shown(dana, record)["valid_to"].startswith("2999-01-01")


def test_ending_on_a_past_date_ends_it_now(dana, memory_db):
    record = rid(write(dana, "Dana lives in Leeds"))

    dana("end", record, "--reason", "moved", "--on", "2020-05-01")

    assert current_ids(memory_db) == set()


def test_ending_needs_a_reason_and_cannot_end_twice(dana):
    record = rid(write(dana, "Dana lives in Leeds"))

    assert dana("end", record).exit_code == exitcodes.USAGE
    dana("end", record, "--reason", "moved")
    assert (
        dana("end", record, "--reason", "again").exit_code == exitcodes.NEEDS_DECISION
    )


def test_an_ended_record_no_longer_blocks_a_similar_write(dana):
    record = rid(write(dana, "Dana lives in Leeds"))
    dana("end", record, "--reason", "moved")

    assert write(dana, "Dana lives in Leeds again").exit_code == 0


def test_confirm_and_end_are_in_the_change_log(dana, memory_db):
    record = rid(write(dana, "Dana lives in Leeds"))
    dana("confirm", record, "--source", "email")
    dana("end", record, "--reason", "moved")

    with sqlite3.connect(memory_db) as db:
        rows = db.execute(
            "SELECT action, reason FROM change_log WHERE subject_kind = 'record'"
        ).fetchall()

    assert ("end", "moved") in rows
    assert "confirm" in [action for action, _ in rows]
