"""`ea setup`: checks Claude Code, creates the homes and stores, starts the daemon."""

import json
import subprocess
from pathlib import Path

from ea.home import EaHome
from ea.hooks import CATALOGUE
from ea.setup import DENY_RULES
from ea.store import schema_state

EXIT_FAILED = 1


def assistant_settings(files):
    path = files / "agents" / "assistant" / ".claude" / "settings.json"
    return json.loads(path.read_text())


def test_setup_creates_the_install_and_the_assistants_home(setup, files):
    result = setup()

    assert result.exit_code == 0, result.output
    assert (files / "CLAUDE.md").is_file()
    assert (files / "agents" / "assistant" / "CLAUDE.md").is_file()
    assert (files / "agents" / "assistant" / ".git").is_dir()


def test_the_assistants_settings_run_unprompted_with_auto_memory_off(setup, files):
    setup()

    settings = assistant_settings(files)

    assert settings["permissions"]["defaultMode"] == "bypassPermissions"
    assert settings["autoMemoryEnabled"] is False
    assert "hooks" in settings


def test_setup_creates_the_store_and_starts_the_daemon_printing_the_url(
    setup, ea_home, cli
):
    result = setup()

    state = EaHome.from_env().running()
    assert state is not None
    assert state.url in result.output
    assert schema_state(ea_home / "ea.db") == "current"
    assert cli("status").exit_code == 0


def test_the_stores_live_apart_from_the_homes(setup, ea_home, files):
    setup()

    assert (ea_home / "ea.db").is_file()
    assert not (files / "ea.db").exists()


def test_setup_puts_the_deny_rules_in_every_agents_home_keeping_their_own_settings(
    setup, files
):
    scout = files / "agents" / "scout"
    (scout / ".claude").mkdir(parents=True)
    (scout / ".claude" / "settings.json").write_text(
        json.dumps({"permissions": {"deny": ["Bash(rm:*)"]}, "model": "opus"})
    )
    (files / "agents" / "ada").mkdir()  # a home with no settings yet

    setup()

    denied = {
        "assistant": assistant_settings(files)["permissions"]["deny"],
        "scout": json.loads((scout / ".claude" / "settings.json").read_text())[
            "permissions"
        ]["deny"],
        "ada": json.loads(
            (files / "agents" / "ada" / ".claude" / "settings.json").read_text()
        )["permissions"]["deny"],
    }
    for rules in denied.values():
        assert set(DENY_RULES) <= set(rules)
    assert "Bash(rm:*)" in denied["scout"]
    scout_settings = json.loads((scout / ".claude" / "settings.json").read_text())
    assert scout_settings["model"] == "opus"
    assert "defaultMode" not in scout_settings["permissions"]  # only the fence, no more


def test_setup_is_safe_to_re_run_and_keeps_the_principals_edits(setup, files):
    setup()
    identity = files / "agents" / "assistant" / "CLAUDE.md"
    identity.write_text("my edit")
    settings_before = (
        files / "agents" / "assistant" / ".claude" / "settings.json"
    ).read_text()

    again = setup()

    assert again.exit_code == 0, again.output
    assert identity.read_text() == "my edit"
    settings_after = (
        files / "agents" / "assistant" / ".claude" / "settings.json"
    ).read_text()
    assert settings_after == settings_before
    git_log = subprocess.run(
        ["git", "-C", str(files / "agents" / "assistant"), "rev-parse", "--git-dir"],
        capture_output=True,
        check=False,
    )
    assert git_log.returncode == 0


def test_setup_adds_a_new_catalogue_hook_to_an_existing_home_and_keeps_its_edits(
    setup, files
):
    setup()
    path = files / "agents" / "assistant" / ".claude" / "settings.json"
    mine = {
        "model": "opus",
        "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "my-stop-hook"}]}]
        },
    }
    path.write_text(json.dumps(mine))

    setup()
    setup()

    merged = json.loads(path.read_text())
    assert merged["model"] == "opus"
    assert merged["hooks"]["Stop"] == mine["hooks"]["Stop"]
    commands = [
        h["command"] for e in merged["hooks"]["UserPromptSubmit"] for h in e["hooks"]
    ]
    assert commands == [
        "ea hook notices",
        "ea hook recall",
    ]  # each added once, not on every run


def test_setup_refuses_when_claude_is_not_installed(setup, fake_claude, files):
    fake_claude(version=None)

    result = setup()

    assert result.exit_code == EXIT_FAILED
    assert "claude" in result.output
    assert not files.exists()


def test_setup_refuses_when_claude_is_not_logged_in_naming_the_login_command(
    setup, fake_claude, files
):
    fake_claude(logged_in=False)

    result = setup()

    assert result.exit_code == EXIT_FAILED
    assert "claude auth login" in result.output
    assert not files.exists()


def test_setup_refuses_a_claude_that_is_too_old(setup, fake_claude, files):
    fake_claude(version="2.1.334")

    result = setup()

    assert result.exit_code == EXIT_FAILED
    assert "2.1.334" in result.output
    assert not files.exists()


def test_every_hook_in_a_homes_settings_is_in_the_catalogue_and_tested(setup, files):
    setup()

    named = {
        hook["command"]
        for groups in assistant_settings(files)["hooks"].values()
        for group in groups
        for hook in group["hooks"]
    }

    assert named <= {spec.command for spec in CATALOGUE.values()}
    for name, spec in CATALOGUE.items():
        test = Path(__file__).parent / spec.test
        assert test.is_file(), name
        assert name in test.read_text(), name


def test_no_identity_travels_in_a_hook_command(setup, files):
    setup()

    settings = json.dumps(assistant_settings(files)["hooks"])

    assert "assistant" not in settings


def test_the_data_dir_defaults_to_the_native_disk_and_files_to_ea(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("EA_HOME", raising=False)
    monkeypatch.delenv("EA_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)

    home = EaHome.from_env()

    assert home.files == tmp_path / "ea"
    assert home.root.is_relative_to(tmp_path)
    assert home.root != home.files


def test_setup_warns_but_goes_on_when_pdfs_cannot_be_read(setup, pdf_reader):
    pdf_reader(present=False)

    result = setup()

    assert result.exit_code == 0, result.output
    assert "poppler" in result.output


def test_setup_says_nothing_of_poppler_when_pdfs_can_be_read(setup):
    result = setup()

    assert result.exit_code == 0, result.output
    assert "poppler" not in result.output


def test_setup_checks_gh_and_goes_on_when_it_is_logged_in(setup):
    result = setup()

    assert result.exit_code == 0, result.output
    assert "warning" not in result.output


def test_setup_names_the_next_step_when_gh_is_not_logged_in_and_still_finishes(
    setup, fake_gh, files
):
    fake_gh(logged_in=False)

    result = setup()

    assert result.exit_code == 0, result.output
    assert "gh auth login" in result.output
    assert (files / "agents" / "assistant").is_dir()


def test_setup_names_the_next_step_when_gh_is_not_installed(setup, fake_gh):
    fake_gh(installed=False)

    result = setup()

    assert result.exit_code == 0, result.output
    assert "install" in result.output


def test_setup_offers_each_feature_and_a_yes_turns_it_on_a_no_leaves_it_off(setup, cli):
    result = setup(input="n\nn\nn\ny\n")

    assert result.exit_code == 0, result.output
    states = {
        f["name"]: f["state"]
        for f in json.loads(cli("feature", "list", "--json").output)
    }
    assert states == {
        "mail": "off",
        "calendar": "off",
        "drive": "off",
        "offsite-backup": "pending",
    }


def test_setup_with_no_one_to_answer_leaves_every_feature_off(setup, cli):
    result = setup()

    assert result.exit_code == 0, result.output
    states = {f["state"] for f in json.loads(cli("feature", "list", "--json").output)}
    assert states == {"off"}
