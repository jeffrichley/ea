"""The GitHub check: is `gh` installed and logged in on this box?

Agents run `gh` directly with the box's fine-grained PAT (ADR 0006, amended), so ea only
checks it. `ea setup` and `ea connect github` call `check`; `ea doctor` calls it beside
the Google connection checks.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass

CHECK_TIMEOUT = 30


@dataclass(frozen=True)
class GithubCheck:
    """Whether `gh auth status` passes; `fix` names the next step when it does not."""

    ok: bool
    fix: str | None = None


def gh_command() -> str:
    """The `gh` to check: `EA_GH`, else the one on the PATH."""
    return os.environ.get("EA_GH") or shutil.which("gh") or "gh"


def check() -> GithubCheck:
    """Run `gh auth status` and say what to do if it fails."""
    try:
        done = subprocess.run(
            [gh_command(), "auth", "status"],
            capture_output=True,
            text=True,
            timeout=CHECK_TIMEOUT,
            check=False,
        )
    except (FileNotFoundError, PermissionError, subprocess.TimeoutExpired):
        return GithubCheck(
            False, "gh is not installed or does not run: install the GitHub CLI"
        )
    if done.returncode == 0:
        return GithubCheck(True)
    return GithubCheck(
        False,
        "gh is not logged in: run `gh auth login --with-token` with a fine-grained "
        "personal access token for the box",
    )
