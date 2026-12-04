"""Running an agent's script with no model: the runner command jobs and Checks share.

A script lives inside its owner agent's home and runs there, as that agent, with a
timeout and an environment that carries no secrets: no token, no API key, nothing the
daemon was started with but `PATH`. `script_in_home` is the one place that decides a
path is inside the home, so adding a routine and firing it agree.
"""

import contextlib
import os
import signal
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ea.api_common import refuse
from ea.store import make_gist

DEFAULT_TIMEOUT_SECONDS = 60.0
OK = "ok"
ERROR = "error"
TIMEOUT = "timeout"


@dataclass(frozen=True)
class ScriptResult:
    """How a script ended: `ok`, `error` (non-zero exit, or it would not start) or `timeout`."""

    outcome: str
    gist: str | None
    stdout: str


def script_in_home(home: Path, script: str) -> Path:
    """The script's real path, or refuse: it must be a file inside `home`."""
    path = (home / script).resolve()
    if not path.is_relative_to(home.resolve()):
        raise refuse(
            422,
            f"a script lives in the agent's home: pass a path inside {home}",
        )
    if not path.is_file():
        raise refuse(422, f"no script at {script} in the agent's home")
    return path


def clean_env(home: Path, agent: str) -> dict[str, str]:
    """What a script sees: its home, its agent's name and `PATH`; no secrets."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "EA_AGENT": agent,
    }


def run_script(  # noqa: PLR0913 -- keyword-only extras for checks
    home: Path,
    agent: str,
    script: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    *,
    extra_env: Mapping[str, str] | None = None,
    stdin: str | None = None,
) -> ScriptResult:
    """Run `script` from `home` as `agent`, and say how it ended; never raises.

    `extra_env` adds to the clean environment (a Check's read-only token); `stdin` is
    what the script reads, nothing by default.
    """
    try:
        path = script_in_home(home, script)
        proc = subprocess.Popen(
            [str(path)],
            cwd=home,
            env={**clean_env(home, agent), **(extra_env or {})},
            stdin=subprocess.DEVNULL if stdin is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except Exception as error:
        detail = getattr(error, "detail", None) or f"{type(error).__name__}: {error}"
        return ScriptResult(ERROR, make_gist(str(detail)), "")
    try:
        out, err = proc.communicate(input=stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)  # the script's children too
        proc.communicate()
        return ScriptResult(TIMEOUT, f"timed out after {timeout:g}s", "")
    if proc.returncode == 0:
        return ScriptResult(OK, None, out)
    last = next(
        (line for line in reversed((err or out).splitlines()) if line.strip()),
        f"exit {proc.returncode}",
    )
    return ScriptResult(ERROR, make_gist(last), out)
