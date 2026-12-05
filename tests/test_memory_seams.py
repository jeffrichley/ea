"""The seams the memory tickets build on: the daemon's way into a Store, and the hook
catalogue's matcher and home list."""

import json
import sqlite3

import pytest

from ea.hooks import CATALOGUE, HOME_HOOKS, HookSpec, settings_hooks
from ea.memory import store as store_module
from ea.memory.errors import MemoryRefusal
from ea.memory.schema import STEPS
from ea.memory.show import show
from ea.memory.store import MemoryStore
from ea.setup import assistant_settings
from helpers import fixed_clock


def test_the_daemon_reads_the_store_an_agent_wrote(daemon, memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "my dentist", "--source", "chat")

    store = daemon.app.state.memory.open("assistant", read_only=True)

    assert show(store, "Dana")["gist"] == "my dentist"


def test_a_read_only_open_never_writes(daemon, memory_ea):
    memory_ea("add", "person", "Dana", "--gist", "g", "--source", "chat")
    store = daemon.app.state.memory.open("assistant", read_only=True)

    with pytest.raises(sqlite3.OperationalError):  # our `mode=ro` open, not a guess
        store.db.execute("DELETE FROM entities")

    assert show(store, "Dana")["gist"] == "g"


def test_a_read_only_open_of_a_missing_store_is_refused(daemon):
    with pytest.raises(MemoryRefusal):
        daemon.app.state.memory.open("nobody", read_only=True)


def test_a_later_schema_step_is_applied_to_an_existing_store(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    MemoryStore.open(path, fixed_clock()).close()
    monkeypatch.setattr(store_module, "STEPS", [*STEPS, ("CREATE TABLE later(x)",)])

    store = MemoryStore.open(path, fixed_clock())

    assert store.version() == len(STEPS) + 1
    assert store.db.execute("SELECT count(*) FROM later").fetchone() == (0,)


def test_a_catalogue_hook_can_name_a_matcher(monkeypatch):
    monkeypatch.setitem(
        CATALOGUE,
        "probe",
        HookSpec(
            "SessionStart", "ea hook probe", "test_memory_seams.py", "startup|compact"
        ),
    )

    [entry] = settings_hooks(["probe"])["SessionStart"]

    assert entry["matcher"] == "startup|compact"


def test_a_hook_with_no_matcher_names_none():
    [entry] = settings_hooks(["notices"])["UserPromptSubmit"]

    assert "matcher" not in entry


def test_the_assistants_home_carries_exactly_the_home_hooks():
    assert assistant_settings()["hooks"] == settings_hooks(HOME_HOOKS)
    assert json.dumps(assistant_settings())  # settings.json must serialise
