"""Recall matching through `ea find`: the synthetic recall test (aliases, stems, typos on
names, date ranges, ambiguity, common-word aliases) and the settings that steer it.

What a session knows ("touched this session") and the clock are not reachable from the
CLI, so those cases call `recall` itself on a real Store with a fixed clock."""

import json
import sqlite3
from datetime import UTC, datetime

import pytest

from ea.home import EaHome
from ea.memory.recall import Context, recall
from ea.memory.settings import MemorySettings
from ea.memory.store import MemoryStore
from ea.memory.write import add_entity

SOURCE = ("--source", "chat")


def _entity(ea, name, gist="a thing", kind="person"):
    assert ea("add", kind, name, "--gist", gist, *SOURCE).exit_code == 0


def _record(ea, title, about, body="", kind="note"):
    out = ea(
        "write", kind, "--title", title, "--about", about, "--body", body, "--new",
        *SOURCE,
    )  # fmt: skip
    assert out.exit_code == 0, out.output
    return out.output.split()[0]


def _sql(path, statement, *args):
    with sqlite3.connect(path) as db:
        db.execute(statement, args)


def _refs(ea, *query):
    return [h["ref"] for h in json.loads(ea("find", *query, "--json").output)]


def _settings(memory):
    EaHome.from_env().settings_file.write_text(json.dumps({"memory": memory}))


@pytest.fixture
def people(memory_ea):
    _entity(memory_ea, "Dana Reyes", "my dentist")
    _entity(memory_ea, "Dana Whitfield", "an accountant")
    _entity(memory_ea, "Acme", "a client", kind="organization")
    return memory_ea


def test_an_alias_finds_its_entity(memory_ea):
    _entity(memory_ea, "Danielle Reyes", "my dentist")
    memory_ea("alias", "add", "Danielle Reyes", "the dentist")

    assert _refs(memory_ea, "when", "is", "the", "dentist", "coming") == ["e1"]


def test_a_longer_name_beats_the_shorter_one_inside_it(memory_ea):
    _entity(memory_ea, "Dana", "a friend")
    _entity(memory_ea, "Dana Whitfield", "an accountant")
    _entity(memory_ea, "Whit", "a dog", kind="person")

    assert _refs(memory_ea, "Dana Whitfield")[0] == "e2"


def test_a_strict_alias_does_not_match_alone(memory_ea):
    _entity(memory_ea, "Dana Reyes", "my dentist")
    memory_ea("alias", "add", "Dana Reyes", "doc")
    memory_ea("alias", "strict", "Dana Reyes", "doc", "--reason", "too common")

    assert _refs(memory_ea, "doc") == []


def test_keywords_match_by_stem(memory_ea):
    _entity(memory_ea, "Kitchen", "a room", kind="place")
    record = _record(memory_ea, "Dripping tap", "Kitchen")

    assert _refs(memory_ea, "the", "tap", "drips") == [record]
    assert _refs(memory_ea, "replacing", "taps") == [record]


def test_a_misspelt_name_finds_the_entity(memory_ea):
    _entity(memory_ea, "Whitfield", "an accountant")

    assert _refs(memory_ea, "Whitfeld") == ["e1"]


def test_typos_are_not_corrected_in_keywords(memory_ea):
    _entity(memory_ea, "Kitchen", "a room", kind="place")
    _record(memory_ea, "Invoice paid", "Kitchen")

    assert _refs(memory_ea, "invoce") == []


def test_a_word_with_an_exact_hit_is_not_fuzzed(memory_ea):
    _entity(memory_ea, "Dana", "a friend")
    _entity(memory_ea, "Danna", "someone else")

    assert _refs(memory_ea, "Dana") == ["e1"]


def test_a_misspelling_of_two_names_returns_both(people):
    assert sorted(_refs(people, "Danaa")) == ["e1", "e2"]


def test_a_month_finds_the_records_of_that_month(memory_ea, memory_db):
    _entity(memory_ea, "Kitchen", "a room", kind="place")
    march = _record(memory_ea, "Fixed the tap", "Kitchen")
    july = _record(memory_ea, "Painted the wall", "Kitchen")
    _sql(memory_db, "UPDATE records SET created_at = '2026-03-14T09:00:00+00:00' "
         "WHERE id = 1")  # fmt: skip
    _sql(memory_db, "UPDATE records SET created_at = '2026-07-01T09:00:00+00:00' "
         "WHERE id = 2")  # fmt: skip

    assert _refs(memory_ea, "what", "happened", "in", "March", "2026") == [march]
    assert _refs(memory_ea, "2026-07-01") == [july]


def test_a_date_narrows_a_keyword_search(memory_ea, memory_db):
    _entity(memory_ea, "Kitchen", "a room", kind="place")
    _record(memory_ea, "Tap fixed", "Kitchen")
    later = _record(memory_ea, "Tap fixed again", "Kitchen")
    _sql(memory_db, "UPDATE records SET created_at = '2026-03-14T09:00:00+00:00' "
         "WHERE id = 1")  # fmt: skip
    _sql(memory_db, "UPDATE records SET created_at = '2026-07-01T09:00:00+00:00' "
         "WHERE id = 2")  # fmt: skip

    assert _refs(memory_ea, "tap", "in", "July", "2026") == [later]


def test_a_date_with_a_name_finds_that_entitys_records(memory_ea, memory_db):
    _entity(memory_ea, "Dana", "my dentist")
    _entity(memory_ea, "Sam", "a friend")
    dana = _record(memory_ea, "Check-up booked", "Dana")
    _record(memory_ea, "Lunch planned", "Sam")
    _sql(memory_db, "UPDATE records SET created_at = '2026-03-14T09:00:00+00:00'")

    assert _refs(memory_ea, "Dana", "March", "2026") == ["e1", dana]


def test_relative_dates_are_taken_from_the_stores_clock(tmp_path):
    def clock():
        return datetime(2026, 12, 5, 12, 0, tzinfo=UTC)

    store = MemoryStore.open(tmp_path / "s.db", clock)
    store.db.execute("INSERT INTO entities(kind, name, gist, source, created_at, "
                     "last_confirmed) VALUES ('place', 'Kitchen', 'a room', 'x', "
                     "'2026-01-01', '2026-01-01')")  # fmt: skip
    for number, day in enumerate(("2026-11-20", "2026-11-30", "2026-12-04"), 1):
        store.db.execute(
            "INSERT INTO records(kind, title, source, about_entity_id, created_at, "
            "last_confirmed) VALUES ('note', ?, 'x', 1, ?, ?)",
            (f"entry {number}", day, day),
        )

    last_week = [h.ref for h in recall(store, "what did I do last week")]
    yesterday = [h.ref for h in recall(store, "yesterday")]

    assert last_week == ["r3", "r2"]  # newest first
    assert yesterday == ["r3"]


def test_two_matching_names_come_back_together_not_one_picked(people):
    assert sorted(_refs(people, "dana")[:2]) == ["e1", "e2"]
    hits = json.loads(people("find", "dana", "--json").output)
    assert [h["ref"] for h in hits] == ["e2", "e1"] or [h["ref"] for h in hits] == [
        "e1",
        "e2",
    ]


def test_ambiguous_names_rank_by_most_recently_confirmed(people, memory_db):
    _sql(memory_db, "UPDATE entities SET last_confirmed = '2030-01-01' WHERE id = 2")

    assert _refs(people, "dana")[:2] == ["e2", "e1"]


def test_ambiguous_names_rank_a_link_to_another_matched_entity_above_confirmed(
    people, memory_db
):
    _sql(memory_db, "UPDATE entities SET last_confirmed = '2030-01-01' WHERE id = 1")
    people("link", "Dana Whitfield", "works for", "Acme")

    assert _refs(people, "dana", "from", "acme")[:2] == ["e2", "e1"]


def _fixed_store(tmp_path):
    return MemoryStore.open(tmp_path / "s.db", lambda: datetime(2026, 1, 1, tzinfo=UTC))


def _add(store, kind, name, gist):
    add_entity(store, kind=kind, name=name, gist=gist, source="x", actor="x")


def test_ambiguous_names_rank_touched_this_session_first(tmp_path):
    store = _fixed_store(tmp_path)
    _add(store, "person", "Dana Reyes", "x")
    _add(store, "person", "Dana Whitfield", "x")

    plain = [h.ref for h in recall(store, "dana")]
    touched = recall(store, "dana", context=Context(touched=frozenset({2})))

    assert plain == ["e1", "e2"]
    assert [h.ref for h in touched] == ["e2", "e1"]
    assert all(h.ambiguous for h in touched)


def test_a_common_word_alias_ranks_below_supported_matches(memory_ea):
    _entity(memory_ea, "William Hart", "a neighbour")
    memory_ea("alias", "add", "William Hart", "Will")
    _entity(memory_ea, "Kitchen", "a room", kind="place")
    record = _record(memory_ea, "Invoice for the tap", "Kitchen")

    assert _refs(memory_ea, "will", "the", "invoice", "be", "ready") == [record, "e1"]


def test_a_common_word_alias_is_not_demoted_when_a_link_supports_it(memory_ea):
    _entity(memory_ea, "William Hart", "a neighbour")
    memory_ea("alias", "add", "William Hart", "Will")
    _entity(memory_ea, "Acme", "a client", kind="organization")
    memory_ea("link", "William Hart", "works for", "Acme")
    record = _record(memory_ea, "Acme invoice", "Acme")

    assert _refs(memory_ea, "will", "acme", "invoice") == ["e1", "e2", record]


def test_a_common_word_alias_is_not_demoted_when_the_session_touched_it(tmp_path):
    store = _fixed_store(tmp_path)
    _add(store, "place", "Kitchen", "invoice room")
    _add(store, "person", "Will", "a neighbour")

    cold = [h.ref for h in recall(store, "will the invoice")]
    touched = Context(frozenset({2}))
    warm = [h.ref for h in recall(store, "will the invoice", context=touched)]

    assert cold == ["e1", "e2"]
    assert warm == ["e2", "e1"]


def test_a_query_with_no_words_is_refused(memory_ea):
    assert memory_ea("find", "?!").exit_code == 2


def test_the_language_setting_changes_stemming_without_code(memory_ea):
    _entity(memory_ea, "Kitchen", "a room", kind="place")
    record = _record(memory_ea, "Dripping tap", "Kitchen")
    assert _refs(memory_ea, "drips") == [record]

    _settings({"language": ""})
    _entity(
        memory_ea, "Garden", "a place", kind="place"
    )  # the next write-open re-stems

    assert _refs(memory_ea, "drips") == []
    assert _refs(memory_ea, "dripping") == [record]

    _settings({"language": "en"})
    _entity(memory_ea, "Shed", "a place", kind="place")

    assert _refs(memory_ea, "drips") == [record]


def test_the_language_setting_changes_the_stopwords(memory_ea):
    _entity(memory_ea, "Kitchen", "a room", kind="place")
    record = _record(memory_ea, "Is the tap fixed", "Kitchen")

    assert _refs(memory_ea, "is") == []  # English stopword: nothing to look for
    _settings({"language": "fr"})
    _entity(memory_ea, "Garden", "a place", kind="place")

    assert _refs(memory_ea, "is") == [record]


def test_an_agents_own_setting_overrides_the_installs(memory_ea):
    _entity(memory_ea, "Kitchen", "a room", kind="place")
    record = _record(memory_ea, "Dripping tap", "Kitchen")

    _settings({"language": "", "agents": {"assistant": {"language": "en"}}})
    _entity(memory_ea, "Garden", "a place", kind="place")

    assert _refs(memory_ea, "drips") == [record]


def test_memory_settings_default_and_merge_the_agent_over_the_install():
    raw = {
        "memory": {
            "language": "de",
            "recall": {"cards": 4, "chars": 900},
            "agents": {"pepper": {"language": "en", "recall": {"cards": 3}}},
        }
    }

    install = MemorySettings.from_raw(raw, "assistant")
    pepper = MemorySettings.from_raw(raw, "pepper")
    default = MemorySettings.from_raw({}, "assistant")

    assert (install.language, install.recall.cards, install.recall.chars) == (
        "de",
        4,
        900,
    )
    assert (pepper.language, pepper.recall.cards, pepper.recall.chars) == ("en", 3, 900)
    assert (default.recall.cards, default.recall.chars, default.recall.timeout_ms) == (
        5,
        1500,
        200,
    )


def test_an_install_with_no_settings_file_gets_the_defaults(ea_home):
    assert EaHome.from_env().memory_settings("assistant") == MemorySettings()
