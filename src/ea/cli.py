"""The `ea` command line, always run as `uv run ea <cmd>`.

Exit codes: 0 done, 1 failed, 3 the daemon is not running (`status`), 4 the store does
not match this version of ea (names `ea start`, which migrates it), 5 `ea start` without
`ea setup` having made the homes (names `ea setup`).
"""

import json
import os
import signal
import subprocess
import sys
import time

import httpx
import typer

from ea.agent_cli import hook_app, post_app, thread_app, whoami
from ea.ask_cli import ask_app
from ea.home import DaemonState, EaHome
from ea.memory.cli import register as register_memory
from ea.routine_cli import routine_app
from ea.setup import (
    ASSISTANT,
    SetupError,
    create_homes,
    pdf_reader_warning,
    require_claude,
)
from ea.store import schema_state
from ea.task_cli import task_app

EXIT_STOPPED = 3
EXIT_STORE_MISMATCH = 4
EXIT_NOT_SET_UP = 5
DEFAULT_PORT = 8787
START_TIMEOUT = 20.0
STOP_TIMEOUT = 10.0
HTTP_OK = 200

app = typer.Typer(no_args_is_help=True, rich_markup_mode="rich")


app.command()(whoami)
app.add_typer(post_app, name="post")
app.add_typer(thread_app, name="thread")
app.add_typer(task_app, name="task")
app.add_typer(ask_app, name="ask")
app.add_typer(routine_app, name="routine")
app.add_typer(hook_app, name="hook")
register_memory(app)


@app.callback()
def main() -> None:
    """Ea, the executive assistant."""


def require_current_store(home: EaHome) -> None:
    """Refuse, naming `ea start`, if the store exists but is not at this schema."""
    if schema_state(home.db) == "outdated":
        typer.echo(
            "the store does not match this version of ea: run `ea start` to migrate it",
            err=True,
        )
        raise typer.Exit(EXIT_STORE_MISMATCH)


def _healthy(state: DaemonState) -> bool:
    try:
        return httpx.get(f"{state.url}health", timeout=1).status_code == HTTP_OK
    except httpx.HTTPError:
        return False


def _start_daemon(home: EaHome, host: str, port: int, launcher: str) -> None:
    """Start the daemon in the background, migrating the store; exit 1 if it fails."""
    running = home.running()
    if running is not None:
        typer.echo(f"already running: pid {running.pid} at {running.url}")
        return
    home.root.mkdir(parents=True, exist_ok=True)
    with home.log_file.open("ab") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "ea.daemon",
                "--home",
                str(home.root),
                "--files",
                str(home.files),
                "--host",
                host,
                "--port",
                str(port),
                "--launcher",
                launcher,
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        state = home.running()
        if state is not None and _healthy(state):
            typer.echo(f"started: pid {state.pid} at {state.url}")
            return
        if process.poll() is not None:
            break
        time.sleep(0.1)
    typer.echo(f"the daemon did not come up: see {home.log_file}", err=True)
    raise typer.Exit(1)


@app.command()
def start(
    port: int = typer.Option(DEFAULT_PORT, help="Port the daemon serves on."),
    host: str = typer.Option("127.0.0.1", help="Address the daemon binds."),
    launcher: str = typer.Option(
        "sdk", help="Session launcher the daemon uses: sdk (real Claude) or fake."
    ),
) -> None:
    """Start the daemon in the background, migrating the store."""
    home = EaHome.from_env()
    if not (home.agents / ASSISTANT).is_dir():
        typer.echo(
            f"ea is not set up: no Assistant home at {home.agents / ASSISTANT}: "
            "run `ea setup`",
            err=True,
        )
        raise typer.Exit(EXIT_NOT_SET_UP)
    _start_daemon(home, host, port, launcher)


@app.command()
def setup(
    port: int = typer.Option(DEFAULT_PORT, help="Port the daemon serves on."),
    host: str = typer.Option("127.0.0.1", help="Address the daemon binds."),
    launcher: str = typer.Option(
        "sdk", help="Session launcher the daemon uses: sdk (real Claude) or fake."
    ),
) -> None:
    """Check Claude Code, create the homes and stores, start the daemon, print the URL.

    Safe to run again: what exists is kept.
    """
    home = EaHome.from_env()
    try:
        version = require_claude()
        typer.echo(f"ok: claude {version} is installed and logged in")
        if (warning := pdf_reader_warning()) is not None:
            typer.echo(warning, err=True)
        made = create_homes(home.files)
    except SetupError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(1) from error
    typer.echo(f"homes: {home.files} ({len(made)} created)")
    typer.echo(f"stores: {home.root}")
    _start_daemon(home, host, port, launcher)
    state = home.running()
    if state is not None:
        typer.echo(f"open ea at {state.url}")


@app.command()
def stop() -> None:
    """Stop the daemon."""
    home = EaHome.from_env()
    state = home.running()
    if state is None:
        home.clear_state()
        typer.echo("not running")
        return
    os.kill(state.pid, signal.SIGTERM)
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline and home.running() is not None:
        time.sleep(0.05)
    if home.running() is not None:
        typer.echo(f"pid {state.pid} did not stop", err=True)
        raise typer.Exit(1)
    home.clear_state()  # uvicorn re-raises SIGTERM after shutdown, past the daemon's cleanup
    typer.echo("stopped")


@app.command()
def status(as_json: bool = typer.Option(False, "--json", help="Print JSON.")) -> None:
    """Show whether the daemon runs, with its pid and the PWA URL."""
    home = EaHome.from_env()
    require_current_store(home)
    state = home.running()
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "running": state is not None,
                    "pid": state.pid if state else None,
                    "url": state.url if state else None,
                }
            )
        )
    elif state:
        typer.echo(f"running: pid {state.pid} at {state.url}")
    else:
        typer.echo("stopped: run `ea start`")
    if state is None:
        raise typer.Exit(EXIT_STOPPED)
