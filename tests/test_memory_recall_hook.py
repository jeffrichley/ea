"""Auto-recall: the `recall` hook (UserPromptSubmit), its budgets and timeout, the same
recall on worker briefs, and the `ea find` that follows a recall.

The hook is a client of the warm daemon (a cold in-hook recall costs over a second, see
`ea.recall_api`), so these run a real daemon and feed the hook stdin JSON.

Internals, with reason: `auto_recall` is called directly for the budget and timer cases,
which need an injected clock and matcher the CLI cannot take."""

import json
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from ea.home import EaHome
from ea.hooks import CATALOGUE
from ea.launcher import FakeLauncher, Result, TextDelta
from ea.ledger import NewTask
from ea.memory.autorecall import HEADER, Injection, auto_recall
from ea.memory.hit import Hit
from ea.memory.language import adopt_language
from ea.memory.settings import MemorySettings
from ea.memory.store import MemoryStore
from ea.memory.write import add_entity
from ea.workers import SAVE_AT_END, SAVE_BEFORE_CLOSE
from helpers import memory_add, wait_for

# A loaded machine must not turn a content test into a timeout test: only the tests of
# the timeout itself run on the (200 ms) default.
NO_HURRY = 60_000


def prompt(text: str) -> str:
    return json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": text})


def injected(result) -> str:
    """The context the hook adds ('' when it adds none)."""
    assert result.exit_code == 0, result.output
    if not result.output.strip():
        return ""
    return json.loads(result.output)["hookSpecificOutput"]["additionalContext"]


def cards(context: str) -> list[str]:
    """The card lines of an injection, without its header."""
    return [line for line in context.splitlines() if line and line != HEADER]


def settings(**recall):
    file = EaHome.from_env().settings_file
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"memory": {"recall": recall}}))


def log_rows(daemon):
    with daemon.store.engine.connect() as conn:
        return conn.execute(
            sa.text("SELECT id, agent, message, injected FROM recall_log ORDER BY id")
        ).all()


def followups(daemon):
    with daemon.store.engine.connect() as conn:
        return conn.execute(
            sa.text("SELECT recall_id, query FROM recall_followups ORDER BY id")
        ).all()


@pytest.fixture
def ea(memory_ea):
    memory_add(memory_ea, "person", "Dana Reyes", "my dentist")
    return memory_ea


# --- the hook -----------------------------------------------------------------


def test_the_recall_hook_is_catalogued_on_user_prompt_submit_and_named_by_homes(
    setup, files
):
    spec = CATALOGUE["recall"]

    assert spec.event == "UserPromptSubmit"
    assert spec.command == "ea hook recall"
    assert setup().exit_code == 0
    home_settings = files / "agents" / "assistant" / ".claude" / "settings.json"
    assert spec.command in home_settings.read_text()


def test_a_message_about_a_known_person_gets_their_card(ea):
    settings(timeout_ms=NO_HURRY)
    context = injected(ea("hook", "recall", input=prompt("did Dana Reyes call back?")))

    assert HEADER in context
    assert "Dana Reyes" in cards(context)[0]


def test_a_message_matching_nothing_injects_nothing(ea):
    assert injected(ea("hook", "recall", input=prompt("what is for lunch?"))) == ""


def test_a_message_with_no_words_injects_nothing_and_is_not_logged(ea, daemon):
    assert injected(ea("hook", "recall", input=prompt("?!"))) == ""
    assert injected(ea("hook", "recall", input=prompt(""))) == ""
    assert log_rows(daemon) == []


def test_a_session_with_no_store_injects_nothing(daemon, agent_cli):
    thread = daemon.store.create_thread("a topic", "assistant")
    run = agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))

    assert injected(run("hook", "recall", input=prompt("hello Dana"))) == ""


def test_the_hook_outside_a_session_injects_nothing(daemon, agent_cli):
    assert injected(agent_cli(daemon)("hook", "recall", input=prompt("Dana"))) == ""


def test_the_hook_injects_nothing_when_the_daemon_does_not_answer(daemon, agent_cli):
    thread = daemon.store.create_thread("a topic", "assistant")
    gone = SimpleNamespace(url="http://127.0.0.1:1")
    run = agent_cli(gone, daemon.tokens.issue("assistant", thread.id))

    assert injected(run("hook", "recall", input=prompt("Dana Reyes"))) == ""


def test_the_hook_survives_a_garbled_stdin(ea):
    assert injected(ea("hook", "recall", input="not json")) == ""


# --- budgets ------------------------------------------------------------------


def test_at_most_five_cards_are_injected(memory_ea):
    for number in range(8):
        memory_add(memory_ea, "organization", f"Acme {number}", "a client")

    context = injected(memory_ea("hook", "recall", input=prompt("news from Acme?")))

    assert len(cards(context)) == 5


def test_the_injection_stays_within_the_default_character_budget(memory_ea):
    settings(timeout_ms=NO_HURRY)
    long_gist = "word " * 27  # a gist cap is 140
    for number in range(8):
        memory_add(memory_ea, "person", f"Dana Number{number}", long_gist)

    context = injected(memory_ea("hook", "recall", input=prompt("news from Dana?")))

    assert 0 < len(context) <= MemorySettings().recall.chars == 1500


def test_the_budgets_are_settings(ea, memory_ea):
    for number in range(4):
        memory_add(
            memory_ea, "person", f"Dana Number{number}", "a person worth a long line"
        )
    settings(chars=200, cards=2)

    context = injected(ea("hook", "recall", input=prompt("news from Dana?")))

    assert len(cards(context)) <= 2
    assert len(context) <= 200


def _store(tmp_path, **recall):
    store = MemoryStore.open(
        tmp_path / "s.db", lambda: datetime(2026, 1, 1, tzinfo=UTC)
    )
    store.settings = MemorySettings.from_raw({"memory": {"recall": recall}}, "x")
    add_entity(store, kind="person", name="Dana", gist="x", source="x", actor="x")
    return store


def hit(ref, text="a card"):
    return Hit(ref, "entity", "person", text, "", 1.0)


def test_nothing_is_injected_past_the_timeout(tmp_path):
    store = _store(tmp_path, timeout_ms=200)
    clock = iter([0.0, 0.25])  # the matcher took 250 ms

    out = auto_recall(
        store, "Dana", matcher=lambda *a, **k: [hit("e1")], timer=lambda: next(clock)
    )

    assert out.text == ""
    assert out.refs == ()
    assert out.elapsed_ms == 250


def test_a_match_inside_the_timeout_is_injected(tmp_path):
    store = _store(tmp_path, timeout_ms=200)
    clock = iter([0.0, 0.15])

    out = auto_recall(
        store, "Dana", matcher=lambda *a, **k: [hit("e1")], timer=lambda: next(clock)
    )

    assert out.refs == ("e1",)


def test_a_slow_daemon_costs_the_prompt_nothing(ea, monkeypatch):
    settings(timeout_ms=50)

    release = threading.Event()

    def slow(*_args, **_kwargs):
        release.wait(30)  # held until the test is done: no sleep to race
        return []

    monkeypatch.setattr("ea.recaller.auto_recall", slow)
    try:
        context = injected(ea("hook", "recall", input=prompt("Dana Reyes")))

        assert context == ""
        assert not release.is_set()  # the hook gave up while the daemon still held it
    finally:
        release.set()


def test_the_hook_waits_for_its_own_agents_timeout_not_the_install_level_one(
    ea, monkeypatch
):
    """A per-agent `timeout_ms` governs the hook's client wait."""
    EaHome.from_env().settings_file.write_text(
        json.dumps(
            {
                "memory": {
                    "recall": {"timeout_ms": 5000},
                    "agents": {"assistant": {"recall": {"timeout_ms": 50}}},
                }
            }
        )
    )

    release = threading.Event()

    def slow(*_args, **_kwargs):
        release.wait(30)  # held until the test is done: no sleep to race
        return Injection(ran=True)

    monkeypatch.setattr("ea.recaller.auto_recall", slow)
    try:
        context = injected(ea("hook", "recall", input=prompt("Dana Reyes")))

        assert context == ""
        assert not release.is_set()  # the hook gave up while the daemon still held it
    finally:
        release.set()


# --- the log ------------------------------------------------------------------


def test_every_recall_is_logged_with_its_message_and_injected_ids(ea, daemon):
    ea("hook", "recall", input=prompt("did Dana Reyes call back?"))
    ea("hook", "recall", input=prompt("what is for lunch?"))

    rows = log_rows(daemon)

    assert [(r.agent, r.message) for r in rows] == [
        ("assistant", "did Dana Reyes call back?"),
        ("assistant", "what is for lunch?"),
    ]
    assert [
        json.loads(r.injected) if isinstance(r.injected, str) else r.injected
        for r in rows
    ] == [["e1"], []]


def test_a_find_after_a_recall_is_linked_to_it(ea, daemon):
    ea("hook", "recall", input=prompt("what is for lunch?"))

    assert ea("find", "sandwich").exit_code == 0

    assert followups(daemon) == [(log_rows(daemon)[0].id, "sandwich")]


def test_a_find_is_linked_to_the_latest_recall_of_its_session_only(
    ea, daemon, agent_cli
):
    ea("hook", "recall", input=prompt("first message"))
    ea("hook", "recall", input=prompt("second message"))
    other = agent_cli(daemon, daemon.tokens.issue("assistant", None))

    ea("find", "dentist")
    other("find", "dentist")  # another session, no recall of its own

    first, second = log_rows(daemon)
    assert followups(daemon) == [(second.id, "dentist")]
    assert first.id != second.id


def test_a_find_with_no_recall_before_it_still_works(ea, daemon):
    result = ea("find", "dentist")

    assert result.exit_code == 0
    assert followups(daemon) == []


def test_a_find_works_when_the_daemon_cannot_log_it(ea, monkeypatch):
    ea("hook", "recall", input=prompt("a message"))
    monkeypatch.setattr("ea.memory.cli_recall.FOLLOW_UP_TIMEOUT", 0.2)

    assert ea("find", "dentist").exit_code == 0


def test_what_a_session_has_been_shown_breaks_ties_between_matching_names(
    memory_ea, daemon, agent_cli
):
    memory_add(memory_ea, "person", "Dana Reyes", "my dentist")
    memory_add(memory_ea, "person", "Dana Whitfield", "an accountant")
    fresh = agent_cli(daemon, daemon.tokens.issue("assistant", None))

    memory_ea("hook", "recall", input=prompt("Reyes"))  # shows e1, the older
    warm = injected(memory_ea("hook", "recall", input=prompt("dana")))
    cold = injected(fresh("hook", "recall", input=prompt("dana")))

    assert "Dana Whitfield" in cards(cold)[0]  # the most recently confirmed
    assert "Dana Reyes" in cards(warm)[0]


# --- worker briefs ------------------------------------------------------------


def _worker_store(agent="researcher"):
    store = MemoryStore.open(
        EaHome.from_env().store_path(agent), lambda: datetime(2026, 1, 1, tzinfo=UTC)
    )
    adopt_language(store, "en")  # as `ea` leaves every Store it has opened to write
    add_entity(
        store,
        kind="person",
        name="Dana Reyes",
        gist="my dentist",
        source="x",
        actor="x",
    )
    store.close()


def _prompt_of_worker(make_daemon, brief):
    daemon = make_daemon(FakeLauncher(lambda request: [TextDelta("done")]))
    daemon.ledger.create(
        NewTask(
            name="chase an invoice",
            brief=brief,
            assignee="researcher",
            requester="assistant",
        )
    )
    wait_for(lambda: daemon.launcher.started)
    return daemon, daemon.launcher.started[0].prompt


def test_a_worker_brief_carries_the_same_recall(ea_home, make_daemon):
    _worker_store()

    daemon, prompt_text = _prompt_of_worker(make_daemon, "ask Dana Reyes about it")

    assert HEADER in prompt_text
    assert "Dana Reyes" in prompt_text
    assert [r.agent for r in log_rows(daemon)] == ["researcher"]


def test_a_worker_brief_keeps_the_save_before_close_prompt_with_recall(
    ea_home, make_daemon
):
    _worker_store()

    _daemon, prompt_text = _prompt_of_worker(make_daemon, "ask Dana Reyes about it")

    assert SAVE_BEFORE_CLOSE in prompt_text
    assert "ea task done" in prompt_text


def test_a_worker_brief_with_nothing_recalled_is_the_plain_brief(ea_home, make_daemon):
    _worker_store()

    _daemon, prompt_text = _prompt_of_worker(make_daemon, "tidy the desk")

    assert HEADER not in prompt_text
    assert SAVE_BEFORE_CLOSE in prompt_text


def test_a_worker_with_no_store_still_gets_its_brief(ea_home, make_daemon):
    _daemon, prompt_text = _prompt_of_worker(make_daemon, "ask Dana Reyes")

    assert "ask Dana Reyes" in prompt_text
    assert HEADER not in prompt_text


def _outcome(daemon, task_id):
    runs = daemon.ledger.list_runs(task_id)
    return runs[0].outcome != "running" if runs else False


def test_a_worker_with_a_store_is_asked_to_save_in_one_last_turn_of_its_session(
    ea_home, make_daemon
):
    _worker_store()
    daemon, first = _prompt_of_worker(make_daemon, "tidy the desk")

    wait_for(lambda: len(daemon.launcher.started) == 2)

    last = daemon.launcher.started[1]
    assert (last.prompt, last.resume_id) == (SAVE_AT_END, "fake-1")
    assert last.env == daemon.launcher.started[0].env  # the token is alive for it
    assert first != last.prompt


def test_a_worker_with_no_store_is_not_asked_to_save(ea_home, make_daemon):
    daemon, _prompt = _prompt_of_worker(make_daemon, "tidy the desk")

    wait_for(lambda: _outcome(daemon, daemon.ledger.tasks()[0].id))

    assert len(daemon.launcher.started) == 1


def test_a_worker_whose_run_failed_is_not_asked_to_save(ea_home, make_daemon):
    _worker_store()
    launcher = FakeLauncher(lambda request: [Result("fake-1", is_error=True)])
    daemon = make_daemon(launcher)
    task = daemon.ledger.create(
        NewTask(name="x", brief="y", assignee="researcher", requester="assistant")
    )
    wait_for(lambda: _outcome(daemon, task.id))

    assert len(launcher.started) == 1
