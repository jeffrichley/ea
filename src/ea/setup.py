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
from typing import cast

from ea.hooks import HOME_HOOKS, settings_hooks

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


def assistant_settings() -> dict[str, object]:
    """The Assistant's `.claude/settings.json`."""
    return {
        "permissions": {"defaultMode": "bypassPermissions"},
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


def _merge_hooks(path: Path) -> bool:
    """Add the catalogue's hooks that an existing settings file lacks; True if it did.

    Everything the principal wrote stays: only a hook command not yet named under its
    event is appended.
    """
    try:
        settings = json.loads(path.read_text())
    except ValueError as error:
        raise SetupError(
            f"{path} is not valid JSON: fix or delete it, then run `ea setup` again"
        ) from error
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
    if changed:
        path.write_text(json.dumps(settings, indent=2) + "\n")
    return changed


def _template(name: str) -> str:
    return (resources.files("ea") / "templates" / name).read_text()


def create_homes(files: Path) -> list[str]:
    """Lay out `files` (`~/ea/`): the install CLAUDE.md and the Assistant's home.

    Returns what was created this time; empty on a re-run.
    """
    home = files / "agents" / ASSISTANT
    made: list[str] = []
    for path, text in (
        (files / "CLAUDE.md", _template("CLAUDE.md")),
        (home / "CLAUDE.md", _template("assistant/CLAUDE.md")),
        (
            home / ".claude" / "settings.json",
            json.dumps(assistant_settings(), indent=2) + "\n",
        ),
    ):
        if _write_if_missing(path, text):
            made.append(str(path))
        elif path.name == "settings.json" and _merge_hooks(path):
            made.append(f"{path} (hooks)")
    if not (home / ".git").exists():
        subprocess.run(
            ["git", "init", "--quiet", str(home)],
            check=True,
            capture_output=True,
        )
        made.append(str(home / ".git"))
    return made
