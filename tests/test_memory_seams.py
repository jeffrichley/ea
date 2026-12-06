"""The seams the memory tickets build on: the daemon's way into a Store, and the hook
catalogue's matcher and home list.

Internals, with reason: the seams are the subject, so these call them directly."""

import json
import re
import sqlite3

import pytest
import typer
import typer.main

from ea.cli import app
from ea.commands import agent_may, command_modules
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


def _command_names(command):
    names = set()
    for name, sub in getattr(command, "commands", {}).items():
        names |= {name} | _command_names(sub)
    return names


def test_what_an_agent_may_do_names_real_verbs_and_every_memory_verb():
    """What each module declares an agent may do must agree with the CLI."""
    listed = {token for entry in agent_may() for token in re.split(r"[ |]", entry)}
    real = _command_names(typer.main.get_command(app))
    memory_app = typer.Typer()
    for module in command_modules():
        if module.__name__.startswith("ea.memory.") and hasattr(module, "register"):
            module.register(memory_app)
    memory_verbs = set(typer.main.get_command(memory_app).commands)
    principal_only = {"forget"}

    assert listed <= real
    assert memory_verbs - principal_only <= listed
    assert principal_only.isdisjoint(listed)
