"""`ea index` (L0), `ea about` (L1) and the `index` SessionStart hook: what an agent
knows at the start, computed from the Store at read time, within a hard size cap."""

import json
import sqlite3
from datetime import timedelta

import pytest

from ea import exitcodes
from ea.agent_cli import NOT_YET_IN_STORE
from ea.home import EaHome
from ea.hooks import CATALOGUE, HOME_HOOKS, settings_hooks
from ea.setup import assistant_settings
from helpers import SOURCE, memory_add, sql, today

HARD_CAP = 4000


def write(ea, kind, title, about, *extra):
    result = ea("write", kind, "--title", title, "--about", about, *SOURCE, *extra)
    assert result.exit_code == 0, result.output
    return result.output.split()[0]


def backdate(db_path, days=400):
    """Move every write and confirm to `days` ago, so only what a test adds is recent."""
    then = (today() - timedelta(days=days)).isoformat() + "T00:00:00+00:00"
    sql(db_path, "UPDATE confirmations SET at = ?", then)


def index(ea):
    result = ea("index", "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def order(ea):
    return [e["name"] for e in index(ea)["entities"]]


@pytest.fixture
def pair(memory_ea, memory_db):
    """Dana (e1) and Sam (e2), both last active long ago."""
    memory_add(memory_ea, "person", "Dana")
    memory_add(memory_ea, "person", "Sam")
    backdate(memory_db)
    return memory_ea


def test_the_index_shows_kinds_with_counts_commitments_entities_and_next_commands(
    memory_ea,
):
    memory_add(memory_ea, "person", "Dana", "my dentist")
    write(memory_ea, "fact", "Likes oat milk", "Dana")
    soon = (today() + timedelta(days=3)).isoformat()
    write(memory_ea, "commitment", "Send Dana the form", "Dana", "--due", soon)

    result = memory_ea("index")

    assert result.exit_code == 0
    view = index(memory_ea)
    assert {"kind": "person", "applies_to": "entity", "count": 1} in view["kinds"]
    assert {"kind": "fact", "applies_to": "record", "count": 1} in view["kinds"]
    assert [c["title"] for c in view["commitments"]] == ["Send Dana the form"]
    assert [e["name"] for e in view["entities"]] == ["Dana"]
    for next_command in ("ea about", "ea find", "ea show", "ea timeline"):
        assert next_command in result.output


def test_a_due_date_is_a_field_not_the_records_validity_start(memory_ea, memory_db):
    memory_add(memory_ea, "person", "Dana", "my dentist")
    due = (today() + timedelta(days=3)).isoformat()
    ref = write(memory_ea, "commitment", "Send Dana the form", "Dana", "--due", due)

    shown = json.loads(memory_ea("show", ref, "--json").output)
    row = sql(
        memory_db, "SELECT valid_from, json_extract(fields, '$.due') FROM records"
    )
    on_timeline = json.loads(memory_ea("timeline", "--json").output)

    assert (shown["valid_from"], row) == (None, [(None, due)])
    assert [r["ref"] for r in on_timeline] == [ref]
    assert due not in json.dumps(on_timeline)  # filed by when it was written
    assert [c["due"] for c in index(memory_ea)["commitments"]] == [due]


def test_show_gives_a_commitments_due_date(memory_ea):
    memory_add(memory_ea, "person", "Dana")
    due = (today() + timedelta(days=3)).isoformat()
    ref = write(memory_ea, "commitment", "Send Dana the form", "Dana", "--due", due)

    shown = json.loads(memory_ea("show", ref, "--json").output)
    text = memory_ea("show", ref).output

    assert shown["due"] == due
    assert due in text


def test_only_commitments_due_within_seven_days_or_overdue_are_listed(memory_ea):
    memory_add(memory_ea, "person", "Dana")
    for title, days in (("Overdue", -5), ("Soon", 7), ("Later", 8), ("Much later", 60)):
        due = (today() + timedelta(days=days)).isoformat()
        write(memory_ea, "commitment", title, "Dana", "--due", due, "--new")
    write(memory_ea, "commitment", "No date", "Dana", "--new")

    titles = [c["title"] for c in index(memory_ea)["commitments"]]

    assert titles == ["Overdue", "Soon"]


def test_an_ended_or_superseded_commitment_is_not_listed(memory_ea):
    memory_add(memory_ea, "person", "Dana")
    soon = (today() + timedelta(days=2)).isoformat()
    ended = write(memory_ea, "commitment", "Ended one", "Dana", "--due", soon)
    old = write(memory_ea, "commitment", "Old one", "Dana", "--due", soon, "--new")
    write(
        memory_ea, "commitment", "New one", "Dana", "--due", soon, "--supersedes", old
    )
    memory_ea("end", ended, "--reason", "done")

    titles = [c["title"] for c in index(memory_ea)["commitments"]]

    assert titles == ["New one"]


def test_an_empty_store_has_an_index_that_still_names_the_next_commands(memory_ea):
    result = memory_ea("index")

    assert result.exit_code == 0
    assert "ea add" in result.output
    assert "ea find" in result.output


@pytest.mark.parametrize("entities", [0, 1, 1000, 20000])
def test_the_index_stays_under_the_hard_cap_however_large_the_store(
    memory_ea, memory_db, entities
):
    memory_add(memory_ea, "person", "Seed")
    long_name = "n" * 300
    with sqlite3.connect(memory_db) as db:
        for n in range(300):  # 300 agent kinds
            db.execute(
                "INSERT INTO kinds(name, applies_to, description) VALUES (?, 'entity', '')",
                (f"{'k' * 100}{n}",),
            )
        db.executemany(
            "INSERT INTO entities(kind, name, gist, source, created_at, last_confirmed)"
            " VALUES (?, ?, ?, 'x', '2026-01-01', '2026-01-01')",
            [
                (f"{'k' * 100}{n % 300}", f"{long_name}{n}", "g" * 140)
                for n in range(entities)
            ],
        )
        db.execute(
            "INSERT INTO records(kind, title, source, about_entity_id, valid_from,"
            " created_at, last_confirmed) SELECT 'commitment', ?||id, 'x', id,"
            " '2000-01-01', '2026-01-01', '2026-01-01' FROM entities LIMIT 500",
            ("t" * 70,),
        )

    result = memory_ea("index")

    assert result.exit_code == 0
    assert len(result.output.strip()) <= HARD_CAP
    assert "ea about" in result.output  # the header is never cut


def test_an_ordinary_large_store_fits_the_soft_budget(memory_ea, memory_db):
    for n in range(60):
        memory_add(
            memory_ea, "person", f"Person number {n}", "someone I know well enough"
        )
    assert len(memory_ea("index").output.strip()) <= 3000


def test_a_recently_written_entity_outranks_an_old_one(pair):
    write(pair, "fact", "Moved house", "Sam")

    assert order(pair)[0] == "Sam"


def test_a_confirm_raises_an_entity(pair):
    assert order(pair) == ["Dana", "Sam"]  # a tie: the lower id first

    assert pair("confirm", "e2", "--source", "chat").exit_code == 0

    assert order(pair)[0] == "Sam"


def test_more_write_days_outrank_fewer(pair, memory_db):
    write(pair, "fact", "One thing", "Dana")
    write(pair, "fact", "Another thing", "Sam")
    write(pair, "fact", "A third", "Sam", "--new")
    sql(  # Sam's second write was a different day than his first
        memory_db,
        "UPDATE confirmations SET at = ? WHERE id = (SELECT max(id) FROM confirmations)",
        (today() - timedelta(days=1)).isoformat() + "T00:00:00+00:00",
    )

    assert order(pair)[0] == "Sam"


def test_link_degree_raises_an_entity(pair, memory_db):
    memory_add(pair, "organization", "Acme")
    pair("link", "Sam", "works at", "Acme")
    backdate(memory_db)

    assert order(pair)[:2] == ["Sam", "Acme"]


def test_an_open_commitment_due_soon_raises_an_entity(pair, memory_db):
    soon = (today() + timedelta(days=5)).isoformat()
    write(pair, "commitment", "Call Sam", "Sam", "--due", soon)
    backdate(memory_db)

    assert order(pair)[0] == "Sam"


def test_a_commitment_due_far_off_does_not_raise_an_entity(pair, memory_db):
    far = (today() + timedelta(days=90)).isoformat()
    write(pair, "commitment", "Call Sam", "Sam", "--due", far)
    backdate(memory_db)

    scores = {e["name"]: e["score"] for e in index(pair)["entities"]}
    assert scores["Sam"] < 1.5  # its link degree only, nowhere near the due weight


def test_a_pin_raises_an_entity(pair):
    assert pair("pin", "Sam").exit_code == 0

    assert order(pair)[0] == "Sam"


def test_reads_do_not_raise_an_entity(pair):
    before = {e["name"]: e["score"] for e in index(pair)["entities"]}

    for _ in range(5):
        pair("show", "Sam")
        pair("find", "Sam")
        pair("about", "Sam")

    after = {e["name"]: e["score"] for e in index(pair)["entities"]}
    assert after == before
    assert order(pair) == ["Dana", "Sam"]


def test_ranking_weights_are_install_settings(pair):
    pair("pin", "Sam")
    assert order(pair)[0] == "Sam"

    EaHome.from_env().settings_file.write_text(
        json.dumps({"memory": {"index": {"weights": {"pin": 0}}}})
    )

    assert order(pair)[0] == "Dana"  # a tie again: the lower id first


def test_an_agents_weights_override_the_installs(pair):
    pair("pin", "Sam")
    EaHome.from_env().settings_file.write_text(
        json.dumps(
            {
                "memory": {
                    "index": {"weights": {"pin": 10}},
                    "agents": {"assistant": {"index": {"weights": {"pin": 0}}}},
                }
            }
        )
    )

    assert order(pair)[0] == "Dana"


def test_about_gives_a_card_that_names_show_and_find(memory_ea):
    memory_add(memory_ea, "person", "Dana", "my dentist")
    memory_ea("alias", "add", "Dana", "Dr D")
    write(memory_ea, "fact", "Likes oat milk", "Dana")

    result = memory_ea("about", "Dana")

    assert result.exit_code == 0
    card = json.loads(memory_ea("about", "Dana", "--json").output)
    assert card["gist"] == "my dentist"
    assert card["aliases"] == ["Dr D"]
    assert [r["title"] for r in card["records"]] == ["Likes oat milk"]
    assert "ea show e1" in result.output
    assert "ea find" in result.output


def test_about_leaves_out_superseded_records(memory_ea):
    memory_add(memory_ea, "person", "Dana")
    old = write(memory_ea, "fact", "Lives in Leeds", "Dana")
    write(memory_ea, "fact", "Lives in York", "Dana", "--supersedes", old)

    card = json.loads(memory_ea("about", "Dana", "--json").output)

    assert [r["title"] for r in card["records"]] == ["Lives in York"]


def test_about_stays_within_its_budget_for_an_entity_with_many_records(
    memory_ea, memory_db
):
    memory_add(memory_ea, "person", "Dana")
    for n in range(150):
        write(memory_ea, "fact", f"{'long title ' * 7}{n}", "Dana", "--new")
    for n in range(50):
        memory_add(memory_ea, "person", f"Friend {n}")
        memory_ea("link", "Dana", "knows", f"Friend {n}")

    result = memory_ea("about", "Dana")

    assert result.exit_code == 0
    assert len(result.output.strip()) <= 1500
    assert "ea show" in result.output
    assert "ea find" in result.output


def test_about_an_unknown_entity_is_refused_as_unknown(memory_ea):
    assert memory_ea("about", "Nobody").exit_code == exitcodes.FAILED


def test_a_commitment_due_date_must_be_a_date_on_a_commitment(memory_ea):
    memory_add(memory_ea, "person", "Dana")

    bad_date = memory_ea(
        "write",
        "commitment",
        "--title",
        "x",
        "--about",
        "Dana",
        *SOURCE,
        "--due",
        "soon",
    )
    wrong_kind = memory_ea(
        "write",
        "fact",
        "--title",
        "x",
        "--about",
        "Dana",
        *SOURCE,
        "--due",
        "2030-01-01",
    )

    assert bad_date.exit_code == exitcodes.USAGE
    assert wrong_kind.exit_code == exitcodes.USAGE


def test_the_index_hook_is_catalogued_for_session_start_and_the_home():
    spec = CATALOGUE["index"]

    assert spec.event == "SessionStart"
    assert set(spec.matcher.split("|")) == {"startup", "compact"}
    assert spec.test == "test_memory_index.py"
    assert "index" in HOME_HOOKS
    assert assistant_settings()["hooks"] == settings_hooks(HOME_HOOKS)


def hook_input(source):
    return json.dumps({"hook_event_name": "SessionStart", "source": source})


def injected(result):
    return json.loads(result.output)["hookSpecificOutput"]


@pytest.mark.parametrize("source", ["startup", "compact"])
def test_the_hook_injects_the_index_on_startup_and_compact(memory_ea, source):
    memory_add(memory_ea, "person", "Dana", "my dentist")

    result = memory_ea("hook", "index", input=hook_input(source))

    assert result.exit_code == 0
    out = injected(result)
    assert out["hookEventName"] == "SessionStart"
    assert out["additionalContext"].startswith(memory_ea("index").output.strip())
    assert "Dana" in out["additionalContext"]


def test_after_compaction_the_hook_adds_a_line_to_save_what_the_summary_lists(
    memory_ea,
):
    startup = injected(memory_ea("hook", "index", input=hook_input("startup")))
    compact = injected(memory_ea("hook", "index", input=hook_input("compact")))

    extra = compact["additionalContext"].removeprefix(startup["additionalContext"])
    assert NOT_YET_IN_STORE in extra
    assert "ea add" in extra
    assert "ea write" in extra
    assert len(compact["additionalContext"]) <= HARD_CAP + len(extra)


@pytest.mark.parametrize("source", ["resume", "clear"])
def test_the_hook_injects_nothing_on_resume_so_the_prompt_cache_is_kept(
    memory_ea, source
):
    memory_add(memory_ea, "person", "Dana")

    result = memory_ea("hook", "index", input=hook_input(source))

    assert result.exit_code == 0
    assert result.output.strip() == ""


def test_the_hook_injects_nothing_outside_a_session(daemon, agent_cli):
    result = agent_cli(daemon)("hook", "index", input=hook_input("startup"))

    assert result.exit_code == 0
    assert result.output.strip() == ""


def test_the_hook_survives_input_it_cannot_read(memory_ea):
    result = memory_ea("hook", "index", input="not json")

    assert result.exit_code == 0
    assert result.output.strip() == ""
