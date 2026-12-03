import os
import socket
import threading
import time
from dataclasses import dataclass

import httpx
import pytest
import uvicorn
from typer.testing import CliRunner

from ea.cli import app
from ea.daemon import create_app
from ea.launcher import FakeLauncher
from ea.store import Store, migrate
from helpers import fixed_clock

# Output reads the same on a laptop and in CI. Typer forces colour when any of these is
# set (GITHUB_ACTIONS is, on CI) and reads them once, at import, so they go before any
# test module imports ea.
for name in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS"):
    os.environ.pop(name, None)
os.environ["NO_COLOR"] = "1"
os.environ["COLUMNS"] = "100"


@pytest.fixture
def cli():
    """Run `ea <args>` as a user would, and return typer's result."""
    runner = CliRunner()

    def run(*args: str):
        return runner.invoke(app, list(args), prog_name="ea")

    return run


@dataclass
class RunningDaemon:
    """A real daemon on a real temp store, served on a local port."""

    url: str
    client: httpx.Client
    launcher: FakeLauncher


@pytest.fixture
def make_daemon(tmp_path):
    """Serve the daemon with a given launcher; returns `RunningDaemon`."""
    servers: list[tuple[uvicorn.Server, threading.Thread, httpx.Client, Store]] = []

    def make(launcher=None):
        launcher = launcher or FakeLauncher()
        db = tmp_path / "ea.db"
        migrate(db)
        store = Store(db, clock=fixed_clock())
        app = create_app(store, launcher, agents_root=tmp_path / "agents")
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(app, log_level="warning", timeout_graceful_shutdown=1)
        )
        thread = threading.Thread(target=server.run, args=([sock],), daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        client = httpx.Client(base_url=url, timeout=10)
        servers.append((server, thread, client, store))
        return RunningDaemon(url=url, client=client, launcher=launcher)

    yield make
    for server, thread, client, store in servers:
        client.close()
        server.should_exit = True
        thread.join(timeout=5)
        store.close()


@pytest.fixture
def daemon(make_daemon):
    """A running daemon whose Assistant is a default `FakeLauncher`."""
    return make_daemon()
