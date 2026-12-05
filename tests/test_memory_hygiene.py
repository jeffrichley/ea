"""The weekly hygiene: what `ea hygiene run` does to a seeded Store, the routine that runs
it, and the review items a worker session files for the judgement calls."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from ea import exitcodes
from ea.home import EaHome
from ea.hygiene_routine import (
    HYGIENE_PLAYBOOK,
    HYGIENE_ROUTINE,
    ensure_hygiene_routines,
)
from ea.launcher import FakeLauncher, TextDelta
from ea.routine_triggers import CronTrigger
from ea.setup import create_homes
from helpers import run_ea, wait_for


def now():
    return datetime.now(UTC)  # noqa: TID251 -- the CLI wrote with the real clock


def days_ago(days):
    return (now() - timedelta(days=days)).isoformat()


def sql(memory_db, statement, *params):
    db = sqlite3.connect(memory_db, isolation_level=None)
    try:
        return db.execute(statement, params).fetchall()
    finally:
        db.close()


def put(ea, title, *extra, kind="fact", about="Dana", body=""):
    result = ea(
        "write", kind, "--title", title, "--about", about, "--source", "chat",
        "--body", body, "--new", *extra,
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    return int(result.output.split()[0][1:])


def run(ea):
    result = ea("hygiene", "run", "--json")
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def asks(report, category):
    return [item for item in report["review"] if item["category"] == category]


def current(memory_db):
    rows = sql(
        memory_db,
        "SELECT id FROM records WHERE valid_to IS NULL AND NOT EXISTS ("
        "SELECT 1 FROM links WHERE from_kind='record' AND from_id=records.id"
        " AND type='superseded_by')",
    )
    return {row[0] for row in rows}


@pytest.fixture
def dana(memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "my dentist", "--source", "chat")
    return memory_ea


def test_exact_duplicates_are_merged_into_the_oldest_and_each_merge_is_logged(
    dana, memory_db
):
    first = put(dana, "Dana lives in Leeds", body="since 2020")
    second = put(dana, "dana  lives in LEEDS", body="since 2020")
    other = put(dana, "Dana likes tea")

    report = run(dana)

    assert report["merged"] == [{"kept": f"r{first}", "dropped": f"r{second}"}]
    assert current(memory_db) == {first, other}
    logged = sql(
        memory_db,
        "SELECT subject_id, actor, reason FROM change_log WHERE action = 'merge'",
    )
    assert [(row[0], row[1]) for row in logged] == [(str(second), "assistant")]
    assert logged[0][2]


def test_records_about_different_things_are_not_exact_duplicates(dana, memory_db):
    dana("add", "person", "Sam", "--gist", "a friend", "--source", "chat")
    one = put(dana, "Birthday in May")
    two = put(dana, "Birthday in May", about="Sam")

    report = run(dana)

    assert report["merged"] == []
    assert current(memory_db) == {one, two}


def test_stale_records_are_flagged_and_never_deleted(dana, memory_db):
    old = put(dana, "Dana uses the old phone")
    fresh = put(dana, "Dana likes tea")
    ended = put(dana, "Dana lived on Elm Street")
    sql(
        memory_db,
        "UPDATE records SET last_confirmed = ? WHERE id = ?",
        days_ago(91),
        old,
    )
    sql(memory_db, "UPDATE records SET valid_to = ? WHERE id = ?", days_ago(1), ended)

    report = run(dana)

    assert sorted(report["flagged"]) == sorted([f"r{old}", f"r{ended}"])
    flags = dict(sql(memory_db, "SELECT id, stale_at IS NOT NULL FROM records"))
    assert flags == {old: 1, fresh: 0, ended: 1}


def test_a_confirmed_record_loses_its_stale_flag_on_the_next_run(dana, memory_db):
    old = put(dana, "Dana uses the old phone")
    sql(
        memory_db,
        "UPDATE records SET last_confirmed = ? WHERE id = ?",
        days_ago(91),
        old,
    )
    run(dana)

    assert dana("confirm", f"r{old}", "--source", "chat").exit_code == 0
    run(dana)

    assert sql(memory_db, "SELECT stale_at FROM records WHERE id = ?", old) == [(None,)]


def test_an_overdue_commitment_becomes_a_review_item_and_is_never_closed(
    dana, memory_db
):
    overdue = put(dana, "Send Dana the form", "--due", "2020-01-02", kind="commitment")
    later = put(dana, "Book the dentist", "--due", "2999-01-01", kind="commitment")

    report = run(dana)

    items = asks(report, "overdue-commitment")
    assert [item["question"].split()[0] for item in items] == [f"r{overdue}"]
    assert len(items[0]["options"]) >= 2
    assert items[0]["recommend"] == len(items[0]["options"])  # leave it open
    assert current(memory_db) == {overdue, later}
    assert sql(memory_db, "SELECT valid_to FROM records WHERE id = ?", overdue) == [
        (None,)
    ]


def test_a_stale_overdue_commitment_is_asked_about_once_as_overdue(dana, memory_db):
    overdue = put(dana, "Send Dana the form", "--due", "2020-01-02", kind="commitment")
    sql(
        memory_db,
        "UPDATE records SET last_confirmed = ? WHERE id = ?",
        days_ago(200),
        overdue,
    )

    report = run(dana)

    assert len(asks(report, "overdue-commitment")) == 1
    assert asks(report, "stale-record") == []
    assert current(memory_db) == {overdue}


def test_similar_but_not_identical_records_become_a_fuzzy_merge_item(dana, memory_db):
    one = put(dana, "Dana lives in Leeds")
    two = put(dana, "Dana lives in Leeds now")

    report = run(dana)

    items = asks(report, "fuzzy-merge")
    assert len(items) == 1
    assert f"r{one}" in items[0]["question"] and f"r{two}" in items[0]["question"]
    assert report["merged"] == []
    assert current(memory_db) == {one, two}
    merge_option = items[0]["options"][0]
    assert f"ea hygiene merge r{one} r{two}" in merge_option


def test_a_stale_record_becomes_a_keep_or_drop_item_naming_the_verbs(dana, memory_db):
    old = put(dana, "Dana uses the old phone")
    sql(
        memory_db,
        "UPDATE records SET last_confirmed = ? WHERE id = ?",
        days_ago(120),
        old,
    )

    report = run(dana)

    items = asks(report, "stale-record")
    assert len(items) == 1
    options = " ".join(items[0]["options"])
    assert f"ea confirm r{old}" in options
    assert f"ea end r{old}" in options
    assert current(memory_db) == {old}


def test_an_unused_agent_kind_becomes_a_review_item_but_a_built_in_never_does(
    dana, memory_db
):
    assert (
        dana(
            "kind", "create", "hobby", "--description", "pastimes", "--field", "club"
        ).exit_code
        == 0
    )

    report = run(dana)

    items = asks(report, "unused-kind")
    assert [item["question"].split()[0] for item in items] == ["hobby"]
    assert "ea hygiene drop-kind hobby" in " ".join(items[0]["options"])


def test_an_item_already_asked_and_still_open_is_not_filed_again(dana):
    dana("kind", "create", "hobby", "--description", "pastimes", "--field", "club")
    [item] = asks(run(dana), "unused-kind")
    filed = dana(
        "ask", "choice", item["question"], "--recommend", "1",
        *[arg for option in item["options"] for arg in ("--option", option)],
    )  # fmt: skip
    assert filed.exit_code == 0, filed.output

    assert asks(run(dana), "unused-kind") == []


def test_an_agent_kind_in_use_is_not_asked_about(dana):
    dana("kind", "create", "hobby", "--description", "pastimes", "--field", "club")
    put(dana, "Dana plays chess", kind="hobby")

    assert asks(run(dana), "unused-kind") == []


def test_a_stale_gist_becomes_a_review_item(dana, memory_db):
    sql(memory_db, "UPDATE entities SET last_confirmed = ?", days_ago(200))

    report = run(dana)

    items = asks(report, "stale-gist")
    assert [item["question"].split()[0] for item in items] == ["Dana"]
    assert "ea confirm e1" in " ".join(items[0]["options"])


def test_every_review_item_fits_ea_ask_choice(dana, memory_db):
    old = put(dana, "Dana uses the old phone")
    sql(
        memory_db,
        "UPDATE records SET last_confirmed = ? WHERE id = ?",
        days_ago(120),
        old,
    )
    put(dana, "Send Dana the form", "--due", "2020-01-02", kind="commitment")
    put(dana, "Dana lives in Leeds")
    put(dana, "Dana lives in Leeds now")

    items = run(dana)["review"]

    assert items
    for item in items:
        assert 2 <= len(item["options"]) <= 6
        assert 1 <= item["recommend"] <= len(item["options"])
        assert all(" | " in option for option in item["options"])


def test_a_second_run_finds_nothing_new_to_merge_or_flag(dana, memory_db):
    put(dana, "Dana likes tea")
    put(dana, "Dana likes tea")
    old = put(dana, "Dana uses the old phone")
    sql(
        memory_db,
        "UPDATE records SET last_confirmed = ? WHERE id = ?",
        days_ago(120),
        old,
    )
    run(dana)

    again = run(dana)

    assert again["merged"] == []
    assert again["flagged"] == []


def test_a_run_maintains_the_database(dana):
    put(dana, "Dana likes tea")

    report = run(dana)

    assert report["maintenance"]["integrity"] == "ok"


def test_hygiene_merge_supersedes_the_dropped_record_and_logs_it(dana, memory_db):
    one = put(dana, "Dana lives in Leeds")
    two = put(dana, "Dana lives in Leeds now")

    result = dana("hygiene", "merge", f"r{one}", f"r{two}")

    assert result.exit_code == 0, result.output
    assert current(memory_db) == {one}
    actions = [row[0] for row in sql(memory_db, "SELECT action FROM change_log")]
    assert "merge" in actions


def test_hygiene_merge_of_a_record_with_itself_is_refused(dana):
    one = put(dana, "Dana lives in Leeds")

    result = dana("hygiene", "merge", f"r{one}", f"r{one}")

    assert result.exit_code == exitcodes.USAGE


def test_hygiene_drop_kind_refuses_a_kind_in_use_and_a_built_in(dana):
    dana("kind", "create", "hobby", "--description", "pastimes", "--field", "club")
    put(dana, "Dana plays chess", kind="hobby")

    assert dana("hygiene", "drop-kind", "hobby").exit_code != 0
    assert dana("hygiene", "drop-kind", "fact").exit_code != 0


def test_hygiene_drop_kind_removes_an_unused_agent_kind(dana):
    dana("kind", "create", "hobby", "--description", "pastimes", "--field", "club")

    assert dana("hygiene", "drop-kind", "hobby").exit_code == 0
    assert "hobby" not in dana("kind", "list").output


def test_an_agent_session_may_run_hygiene(dana):
    assert dana("hygiene", "run").exit_code == 0


# --- the routine -------------------------------------------------------------


def test_setup_homes_hold_the_hygiene_playbook(ea_home):
    files = EaHome.from_env().files

    create_homes(files)

    playbook = files / "agents" / "assistant" / HYGIENE_PLAYBOOK
    assert "ea hygiene run" in playbook.read_text()


def test_every_home_gets_one_weekly_hygiene_routine_and_a_rerun_adds_none(
    make_daemon, tmp_path
):
    daemon = make_daemon()
    agents = tmp_path / "agents"
    for name in ("assistant", "researcher"):
        (agents / name).mkdir(parents=True)
    routines = daemon.app.state.routines

    ensure_hygiene_routines(routines, agents)
    ensure_hygiene_routines(routines, agents)

    made = routines.list_all()
    assert sorted(r.owner for r in made) == ["assistant", "researcher"]
    for routine in made:
        assert routine.name == HYGIENE_ROUTINE
        assert isinstance(routine.trigger, CronTrigger)
        assert (agents / routine.owner / HYGIENE_PLAYBOOK).is_file()


def test_a_home_made_after_the_daemon_started_gets_its_routine_on_the_next_tick(
    make_daemon, tmp_path
):
    agents = tmp_path / "agents"
    (agents / "assistant").mkdir(parents=True)
    daemon = make_daemon(hygiene_routines=True)
    routines = daemon.app.state.routines
    assert [r.owner for r in routines.list_all()] == ["assistant"]

    (agents / "researcher").mkdir()
    daemon.app.state.routine_loop.fire_due()

    assert sorted(r.owner for r in routines.list_all()) == ["assistant", "researcher"]


def test_a_paused_hygiene_routine_is_not_duplicated_on_restart(make_daemon, tmp_path):
    daemon = make_daemon()
    agents = tmp_path / "agents"
    (agents / "assistant").mkdir(parents=True)
    routines = daemon.app.state.routines
    ensure_hygiene_routines(routines, agents)
    only = routines.list_all("assistant")[0]
    routines.pause(only, "on holiday")

    ensure_hygiene_routines(routines, agents)

    assert len(routines.list_all("assistant")) == 1


def test_the_routines_worker_runs_hygiene_and_files_review_items_unthreaded(
    make_daemon, agent_cli, memory_db, tmp_path
):
    def worker(request):
        report = json.loads(run_ea(request, "hygiene", "run", "--json").stdout)
        for item in report["review"]:
            args = ["ask", "choice", item["question"]]
            for option in item["options"]:
                args += ["--option", option]
            run_ea(request, *args, "--recommend", str(item["recommend"]))
        return [TextDelta("done")]

    daemon = make_daemon(FakeLauncher(worker))
    ea = agent_cli(
        daemon,
        daemon.tokens.issue(
            "assistant", daemon.store.create_thread("t", "assistant").id
        ),
    )
    ea("add", "person", "Dana", "--gist", "my dentist", "--source", "chat")
    put(ea, "Send Dana the form", "--due", "2020-01-02", kind="commitment")
    dup = put(ea, "Dana likes tea")
    put(ea, "Dana likes tea")
    (tmp_path / "agents" / "assistant").mkdir(parents=True, exist_ok=True)
    ensure_hygiene_routines(daemon.app.state.routines, tmp_path / "agents")
    routine = daemon.app.state.routines.list_all("assistant")[0]

    assert ea("routine", "run", routine.id).exit_code == 0

    held = wait_for(daemon.store.waiting_held_asks)
    assert any("Send Dana the form" in ask.gist for ask in held)
    prompt = daemon.launcher.started[0].prompt
    assert HYGIENE_PLAYBOOK in prompt
    assert dup in current(memory_db)
