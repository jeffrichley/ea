import json
import sqlite3

import pytest

SOURCE = ("--source", "chat")


def _entity(ea, name, gist="a thing"):
    ea("add", "person", name, "--gist", gist, *SOURCE)


def _record(ea, kind, title, about, body=""):
    out = ea("write", kind, "--title", title, "--about", about, "--body", body, *SOURCE)
    return out.output.split()[0]


def _sql(path, statement, *args):
    with sqlite3.connect(path) as db:
        db.execute(statement, args)


def _find(ea, *args):
    return json.loads(ea("find", *args, "--json").output)


def _timeline(ea, *args):
    return json.loads(ea("timeline", *args, "--json").output)


def test_find_matches_names_gists_titles_and_bodies(memory_ea):
    _entity(memory_ea, "Dana", "my dentist")
    _record(memory_ea, "fact", "Likes oat milk", "Dana", body="allergic to almonds")

    assert [h["ref"] for h in _find(memory_ea, "dana")] == ["e1"]
    assert [h["ref"] for h in _find(memory_ea, "dentist")] == ["e1"]
    assert [h["ref"] for h in _find(memory_ea, "oat")] == ["r1"]
    assert [h["ref"] for h in _find(memory_ea, "almonds")] == ["r1"]


def test_find_with_no_match_is_empty_and_succeeds(memory_ea):
    _entity(memory_ea, "Dana")

    result = memory_ea("find", "zebra")

    assert result.exit_code == 0
    assert _find(memory_ea, "zebra") == []


def test_find_returns_at_most_ten_hits(memory_ea):
    _entity(memory_ea, "Dana")
    for n in range(14):
        _record(memory_ea, "note", f"pelican {n}", "Dana")

    assert len(_find(memory_ea, "pelican")) == 10


def test_find_hits_are_about_150_characters(memory_ea):
    _entity(memory_ea, "Dana")
    _record(memory_ea, "note", "Long one", "Dana", body="pelican " + "word " * 200)

    [hit] = _find(memory_ea, "pelican")
    [line] = memory_ea("find", "pelican").output.splitlines()[:1]

    assert len(hit["text"]) <= 150
    assert len(line) <= 150


def test_find_ranks_the_better_match_first_with_a_snippet(memory_ea):
    _entity(memory_ea, "Dana")
    _record(memory_ea, "note", "pelican", "Dana", body="pelican pelican pelican")
    _record(memory_ea, "note", "other", "Dana", body="x " * 50 + "pelican")

    hits = _find(memory_ea, "pelican")

    assert [h["ref"] for h in hits] == ["r1", "r2"]
    assert "[pelican]" in hits[1]["snippet"]


def test_find_hides_superseded_and_ended_records_until_asked(memory_ea, memory_db):
    _entity(memory_ea, "Dana")
    old = _record(memory_ea, "fact", "pelican old", "Dana")
    _record(memory_ea, "fact", "pelican new", "Dana")
    ended = _record(memory_ea, "fact", "pelican ended", "Dana")
    _sql(
        memory_db,
        "INSERT INTO links(from_kind, from_id, to_kind, to_id, type, created_at)"
        " VALUES ('record', ?, 'record', 2, 'superseded_by', 'x')",
        int(old[1:]),
    )
    _sql(
        memory_db,
        "UPDATE records SET valid_to = '2020-01-01T00:00:00+00:00' WHERE id = ?",
        int(ended[1:]),
    )

    assert [h["ref"] for h in _find(memory_ea, "pelican")] == ["r2"]
    every = _find(memory_ea, "pelican", "--history")
    assert sorted(h["ref"] for h in every) == ["r1", "r2", "r3"]


def test_find_names_show_as_the_next_step(memory_ea):
    _entity(memory_ea, "Dana")

    out = memory_ea("find", "dana").output

    assert out.splitlines()[-1] == "next: `ea show e1`"


def test_find_without_a_query_is_a_usage_error(memory_ea):
    assert memory_ea("find", "   ").exit_code == 2


def test_find_punctuation_is_not_a_query_error(memory_ea):
    _entity(memory_ea, "Dana")

    assert memory_ea("find", 'dana" OR (*').exit_code == 0


def test_timeline_lists_records_in_date_order(memory_ea, memory_db):
    _entity(memory_ea, "Dana")
    _record(memory_ea, "event", "first", "Dana")
    _record(memory_ea, "event", "second", "Dana")
    _sql(memory_db, "UPDATE records SET valid_from = '2030-01-05' WHERE id = 1")
    _sql(memory_db, "UPDATE records SET valid_from = '2030-01-02' WHERE id = 2")

    assert [r["ref"] for r in _timeline(memory_ea)] == ["r2", "r1"]


def test_timeline_filters_by_entity(memory_ea):
    _entity(memory_ea, "Dana")
    _entity(memory_ea, "Sam")
    _record(memory_ea, "event", "about dana", "Dana")
    _record(memory_ea, "event", "about sam", "Sam")

    assert [r["ref"] for r in _timeline(memory_ea, "--about", "Dana")] == ["r1"]
    assert [r["ref"] for r in _timeline(memory_ea, "--about", "e2")] == ["r2"]


def test_timeline_filters_by_date_range_inclusive(memory_ea, memory_db):
    _entity(memory_ea, "Dana")
    for n, day in enumerate(["2030-01-01", "2030-02-01", "2030-03-01"], start=1):
        _record(memory_ea, "event", f"e{n}", "Dana")
        _sql(memory_db, "UPDATE records SET valid_from = ? WHERE id = ?", day, n)

    got = _timeline(memory_ea, "--since", "2030-02-01", "--until", "2030-03-01")

    assert [r["ref"] for r in got] == ["r2", "r3"]


def test_timeline_hides_superseded_and_ended_until_asked(memory_ea, memory_db):
    _entity(memory_ea, "Dana")
    _record(memory_ea, "fact", "kept", "Dana")
    _record(memory_ea, "fact", "ended", "Dana")
    _sql(memory_db, "UPDATE records SET valid_to = '2020-01-01' WHERE id = 2")

    assert [r["ref"] for r in _timeline(memory_ea)] == ["r1"]
    assert [r["ref"] for r in _timeline(memory_ea, "--history")] == ["r1", "r2"]


def test_timeline_names_show_as_the_next_step(memory_ea):
    _entity(memory_ea, "Dana")
    _record(memory_ea, "event", "first", "Dana")

    assert memory_ea("timeline").output.splitlines()[-1] == "next: `ea show r1`"


def test_timeline_of_an_unknown_entity_is_refused(memory_ea):
    assert memory_ea("timeline", "--about", "Nobody").exit_code == 1


@pytest.mark.parametrize("flag", ["--since", "--until"])
def test_timeline_refuses_a_bad_date(memory_ea, flag):
    assert memory_ea("timeline", flag, "tomorrow-ish").exit_code == 2
