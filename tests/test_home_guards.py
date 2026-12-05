"""Home guards: the Store is the one place facts live. The `guard` hook refuses writes
of data files in an agent's home outside the allowed paths; settings deny raw sqlite;
`ea setup` merges all of it into existing homes."""

import json

import pytest

from ea.hooks import CATALOGUE, HOME_HOOKS, settings_hooks
from ea.setup import assistant_settings


def guard_input(home, path, tool="Write"):
    return json.dumps(
        {
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "cwd": str(home),
            "tool_input": {"file_path": str(path)},
        }
    )


def decision(result) -> str | None:
    """The hook's permission decision, None when it says nothing (allows)."""
    if not result.output.strip():
        return None
    return json.loads(result.output)["hookSpecificOutput"]["permissionDecision"]


def test_the_guard_hook_is_catalogued_on_pre_tool_use_for_file_writes():
    spec = CATALOGUE["guard"]

    assert spec.event == "PreToolUse"
    assert spec.matcher is not None
    assert {"Write", "Edit"} <= set(spec.matcher.split("|"))
    assert spec.test == "test_home_guards.py"
    assert "guard" in HOME_HOOKS


@pytest.mark.parametrize(
    "relative",
    ["notes.md", "memory/facts.md", "data.json", "stores/x.db", "log.sqlite3"],
)
def test_the_guard_refuses_data_and_memory_files_outside_the_allowed_paths(
    cli, tmp_path, relative
):
    result = cli("hook", "guard", input=guard_input(tmp_path, tmp_path / relative))

    assert result.exit_code == 0, result.output
    assert decision(result) == "deny"


@pytest.mark.parametrize(
    "relative",
    [
        "CLAUDE.md",
        "playbooks/hygiene.md",
        "skills/mine/SKILL.md",
        ".claude/skills/mine/SKILL.md",
        ".claude/settings.json",
        "script.py",
    ],
)
def test_the_guard_allows_the_allowed_home_paths(cli, tmp_path, relative):
    result = cli("hook", "guard", input=guard_input(tmp_path, tmp_path / relative))

    assert result.exit_code == 0, result.output
    assert decision(result) is None


def test_the_guard_allows_work_products_outside_the_home(cli, tmp_path):
    home = tmp_path / "home"
    home.mkdir()

    result = cli(
        "hook", "guard", input=guard_input(home, tmp_path / "work" / "report.md")
    )

    assert decision(result) is None


def test_the_guard_does_not_let_dot_dot_slip_a_file_out_of_an_allowed_path(
    cli, tmp_path
):
    sneaky = tmp_path / "playbooks" / ".." / "notes.md"

    result = cli("hook", "guard", input=guard_input(tmp_path, sneaky, "Edit"))

    assert decision(result) == "deny"


def test_the_guard_ignores_input_it_cannot_read(cli):
    assert decision(cli("hook", "guard", input="not json")) is None


def test_the_homes_settings_deny_raw_sqlite_and_keep_auto_memory_off():
    settings = assistant_settings()

    deny = settings["permissions"]["deny"]
    assert any(rule.startswith("Bash(sqlite3") for rule in deny)
    assert settings["autoMemoryEnabled"] is False
    assert settings["hooks"] == settings_hooks(HOME_HOOKS)


def test_the_homes_rules_say_allowed_files_are_edited_only_on_request():
    from ea.setup import _template

    rules = _template("assistant/CLAUDE.md")

    assert "only when the principal asks" in rules


def test_setup_merges_deny_rules_and_the_guard_into_an_existing_home(
    cli, fake_claude, pdf_reader, ea_home, tmp_path
):
    from ea.home import EaHome
    from helpers import free_port

    def setup():
        return cli("setup", "--port", str(free_port()), "--launcher", "fake")

    setup()
    path = EaHome.from_env().files / "agents/assistant/.claude/settings.json"
    mine = {
        "permissions": {"deny": ["Bash(rm:*)"], "allow": ["Bash(ls:*)"]},
        "env": {"MINE": "1"},
    }
    path.write_text(json.dumps(mine))

    setup()
    setup()

    merged = json.loads(path.read_text())
    deny = merged["permissions"]["deny"]
    assert deny[0] == "Bash(rm:*)"
    assert deny.count(assistant_settings()["permissions"]["deny"][0]) == 1
    assert set(assistant_settings()["permissions"]["deny"]) <= set(deny)
    assert merged["permissions"]["allow"] == ["Bash(ls:*)"]
    assert merged["env"]["MINE"] == "1"
    assert merged["autoMemoryEnabled"] is False
    guards = [h["command"] for e in merged["hooks"]["PreToolUse"] for h in e["hooks"]]
    assert guards == [CATALOGUE["guard"].command]
