"""`ea setup`'s work: check Claude Code and the PDF reader, lay out the install's homes.

Every step is safe to repeat: a file that exists is left as the principal edited it.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from importlib import resources
from pathlib import Path
from typing import Any, cast

from ea.hooks import HOME_HOOKS, settings_hooks
from ea.hygiene_routine import HYGIENE_PLAYBOOK, hygiene_playbook_text

MIN_CLAUDE = (2, 1, 335)  # the version ea was tested against, not a researched minimum
ASSISTANT = "assistant"
CHECK_TIMEOUT = 30


class SetupError(Exception):
    """A setup step cannot go on; the message names what to do next."""


def claude_command() -> str:
    """The `claude` to check: `EA_CLAUDE`, else the one on the PATH."""
    return os.environ.get("EA_CLAUDE") or shutil.which("claude") or "claude"


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=CHECK_TIMEOUT,
            check=False,
        )
    except (FileNotFoundError, PermissionError, subprocess.TimeoutExpired) as error:
        raise SetupError(
            "claude is not installed or does not run: install Claude Code "
            "(https://claude.com/claude-code), then run `ea setup` again"
        ) from error


def require_claude() -> str:
    """Check `claude` is installed, new enough and logged in; return its version."""
    command = claude_command()
    out = _run([command, "--version"]).stdout
    match = re.search(r"\d+\.\d+\.\d+", out)
    if match is None:
        raise SetupError(
            "claude did not report a version: reinstall Claude Code, then run "
            "`ea setup` again"
        )
    version = match.group()
    if tuple(int(part) for part in version.split(".")) < MIN_CLAUDE:
        wanted = ".".join(map(str, MIN_CLAUDE))
        raise SetupError(
            f"claude {version} is older than {wanted}: run `claude update`, "
            "then `ea setup` again"
        )
    status = _run([command, "auth", "status", "--json"])
    try:
        logged_in = bool(json.loads(status.stdout).get("loggedIn"))
    except ValueError:
        logged_in = False
    if not logged_in:
        raise SetupError(
            "claude is not logged in: run `claude auth login`, then `ea setup` again"
        )
    return version


def pdf_reader_warning() -> str | None:
    """Say how to install poppler if `pdftoppm` is missing: agents read PDFs with it.

    `EA_PDFTOPPM` names the one to check, else the one on the PATH.
    """
    named = os.environ.get("EA_PDFTOPPM")
    found = Path(named).is_file() if named else shutil.which("pdftoppm") is not None
    if found:
        return None
    install = (
        "brew install poppler" if sys.platform == "darwin" else "install poppler-utils"
    )
    return (
        "warning: agents can't read PDFs until poppler is installed (pdftoppm): "
        f"`{install}`"
    )


# Raw sqlite on a store is refused: the Store's verbs are the only way in. So is
# anything that reaches a secret (ADR 0005): the vault file, its key (the OS keyring,
# or a key file), and environment dumps.
DENY_RULES = (
    "Bash(sqlite3:*)",
    "Bash(*sqlite3 *)",
    "Read(**/stores/*.db*)",
    "Read(**/vault.enc*)",
    "Read(**/vault.key*)",
    "Bash(*vault.enc*)",
    "Bash(*vault.key*)",
    "Bash(security:*)",
    "Bash(secret-tool:*)",
    "Bash(keyring:*)",
    "Bash(env:*)",
    "Bash(printenv:*)",
    "Bash(*/proc/*/environ*)",
    "Read(/proc/*/environ)",
)


def assistant_settings() -> dict[str, object]:
    """The Assistant's `.claude/settings.json`."""
    return {
        "permissions": {"defaultMode": "bypassPermissions", "deny": list(DENY_RULES)},
        "autoMemoryEnabled": False,
        "env": {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"},
        "hooks": settings_hooks(HOME_HOOKS),
    }


def _write_if_missing(path: Path, text: str) -> bool:
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def _merge_hook_entries(settings: dict[str, Any]) -> bool:
    hooks = settings.setdefault("hooks", {})
    changed = False
    for event, wanted in settings_hooks(HOME_HOOKS).items():
        entries = hooks.setdefault(event, [])
        have = {h.get("command") for e in entries for h in e.get("hooks", [])}
        for entry in wanted:
            commands = cast("list[dict[str, str]]", entry["hooks"])
            if any(h["command"] not in have for h in commands):
                entries.append(entry)
                changed = True
    return changed


def _merge_keys(settings: dict[str, Any]) -> bool:
    """Set our keys the file lacks; append our missing list items (deny rules)."""
    changed = False
    for key, value in assistant_settings().items():
        if key == "hooks":
            continue
        if key not in settings:
            settings[key] = value
            changed = True
        elif isinstance(value, dict) and isinstance(settings[key], dict):
            for name, wanted in value.items():
                have = settings[key].get(name)
                if name not in settings[key]:
                    settings[key][name] = wanted
                    changed = True
                elif isinstance(wanted, list) and isinstance(have, list):
                    missing = [x for x in wanted if x not in have]
                    have.extend(missing)
                    changed = changed or bool(missing)
    return changed


def _merge_settings(path: Path) -> bool:
    """Add what an existing settings file lacks of ours; True if it changed.

    Everything the principal wrote stays. A hook command not yet named under its event
    is appended; missing deny rules are appended; any other key of ours is set only
    when absent.
    """
    try:
        settings = json.loads(path.read_text())
    except ValueError as error:
        raise SetupError(
            f"{path} is not valid JSON: fix or delete it, then run `ea setup` again"
        ) from error
    changed = _merge_hook_entries(settings)
    changed = _merge_keys(settings) or changed
    if changed:
        path.write_text(json.dumps(settings, indent=2) + "\n")
    return changed


def _merge_deny_rules(path: Path) -> bool:
    """Make sure the settings file at `path` denies `DENY_RULES`; True if it changed.

    For a home ea did not lay out itself: only the fence (ADR 0005) is added, the rest
    of the file, or the whole of a missing one, is the principal's.
    """
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"permissions": {"deny": list(DENY_RULES)}}, indent=2) + "\n"
        )
        return True
    try:
        settings = json.loads(path.read_text())
    except ValueError as error:
        raise SetupError(
            f"{path} is not valid JSON: fix or delete it, then run `ea setup` again"
        ) from error
    deny = settings.setdefault("permissions", {}).setdefault("deny", [])
    missing = [rule for rule in DENY_RULES if rule not in deny]
    deny.extend(missing)
    if missing:
        path.write_text(json.dumps(settings, indent=2) + "\n")
    return bool(missing)


def _template(name: str) -> str:
    return (resources.files("ea") / "templates" / name).read_text()


def create_homes(files: Path) -> list[str]:
    """Lay out `files` (`~/ea/`): the install CLAUDE.md and the Assistant's home.

    Every other agent's home under `agents/` gets the deny rules too, so no home is
    left open to the vault, its key or an environment dump.

    Returns what was created this time; empty on a re-run.
    """
    home = files / "agents" / ASSISTANT
    made: list[str] = []
    for path, text in (
        (files / "CLAUDE.md", _template("CLAUDE.md")),
        (home / "CLAUDE.md", _template("assistant/CLAUDE.md")),
        (
            home / ".claude" / "skills" / "ea" / "SKILL.md",
            _template("skills/ea/SKILL.md"),
        ),
        (home / HYGIENE_PLAYBOOK, hygiene_playbook_text()),
        (
            home / ".claude" / "settings.json",
            json.dumps(assistant_settings(), indent=2) + "\n",
        ),
    ):
        if _write_if_missing(path, text):
            made.append(str(path))
        elif path.name == "settings.json" and _merge_settings(path):
            made.append(f"{path} (merged)")
    for other in sorted((files / "agents").iterdir()):
        settings = other / ".claude" / "settings.json"
        if other != home and other.is_dir() and _merge_deny_rules(settings):
            made.append(f"{settings} (deny rules)")
    if not (home / ".git").exists():
        subprocess.run(
            ["git", "init", "--quiet", str(home)],
            check=True,
            capture_output=True,
        )
        made.append(str(home / ".git"))
    return made
