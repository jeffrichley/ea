import json
import os
import socket
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from typer.testing import CliRunner

from ea.cli import app
from ea.daemon import create_app
from ea.gmail import GmailProvider
from ea.home import EaHome
from ea.launcher import FakeLauncher
from ea.ledger import Ledger
from ea.limits import UsageLimits
from ea.push import FakePushSender, PushMessage
from ea.routine_failures import RoutineFailures
from ea.routine_loop import RoutineLoop
from ea.routine_output import Delivery
from ea.routines import Routines
from ea.sessions import SessionManager
from ea.setup import create_homes
from ea.store import Store, migrate
from ea.tokens import TokenRegistry
from ea.workers import WorkerManager
from helpers import FakeKeyStore, ManualClock, fixed_clock, free_port, google_token

# Output reads the same on a laptop and in CI. Typer forces colour when any of these is
# set (GITHUB_ACTIONS is, on CI) and reads them once, at import, so they go before any
# test module imports ea.
for name in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS"):
    os.environ.pop(name, None)
os.environ["NO_COLOR"] = "1"
os.environ["COLUMNS"] = "100"


@pytest.fixture
def anyio_backend():
    """Async tests run on asyncio only."""
    return "asyncio"


@pytest.fixture
def ea_home(tmp_path, monkeypatch):
    """A temp install directory, named to `ea` by EA_HOME."""
    home = tmp_path / "ea-home"
    monkeypatch.setenv("EA_HOME", str(home))
    monkeypatch.setenv("EA_DIR", str(tmp_path / "ea-files"))
    return home


@pytest.fixture
def set_up(ea_home):
    """The install's homes in place, as `ea setup` leaves them (no daemon, no claude)."""
    create_homes(EaHome.from_env().files)


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """A `claude` stand-in for `ea setup`, named by EA_CLAUDE; no real login needed.

    `fake_claude(version="2.1.335", logged_in=True)` reconfigures it; a version of None
    makes `claude` absent.
    """
    script = tmp_path / "fake-claude"

    def configure(version: str | None = "2.1.335", logged_in: bool = True) -> Path:
        if version is None:
            monkeypatch.setenv("EA_CLAUDE", str(tmp_path / "no-such-claude"))
            return script
        status = json.dumps({"loggedIn": logged_in})
        script.write_text(
            "#!/bin/sh\n"
            f'if [ "$1" = "--version" ]; then echo "{version} (Claude Code)"; exit 0; fi\n'
            f'if [ "$1" = "auth" ]; then echo \'{status}\'; '
            f"exit {0 if logged_in else 1}; fi\n"
            "exit 2\n"
        )
        script.chmod(0o755)
        monkeypatch.setenv("EA_CLAUDE", str(script))
        return script

    configure()
    return configure


@pytest.fixture
def pdf_reader(tmp_path, monkeypatch):
    """A `pdftoppm` stand-in for `ea setup`, named by EA_PDFTOPPM.

    `pdf_reader(present=False)` makes it absent.
    """
    script = tmp_path / "fake-pdftoppm"

    def configure(present: bool = True) -> None:
        if present:
            script.write_text("#!/bin/sh\nexit 0\n")
            script.chmod(0o755)
            monkeypatch.setenv("EA_PDFTOPPM", str(script))
        else:
            monkeypatch.setenv("EA_PDFTOPPM", str(tmp_path / "no-such-pdftoppm"))

    configure()
    return configure


@pytest.fixture
def cli(ea_home):
    """Run `ea <args>` as a user would, and return typer's result."""
    runner = CliRunner()

    def run(*args: str, input: str | None = None):  # noqa: A002 - CliRunner's name
        return runner.invoke(app, list(args), prog_name="ea", input=input)

    yield run
    runner.invoke(app, ["stop"], prog_name="ea")


@dataclass
class RunningDaemon:
    """A real daemon on a real temp store, served on a local port."""

    url: str
    client: httpx.Client
    launcher: FakeLauncher
    tokens: TokenRegistry
    store: Store
    ledger: Ledger
    app: FastAPI
    sender: FakePushSender

    def pushed(self) -> list[PushMessage]:
        """The pushes sent so far, once the ones in flight have gone."""
        self.app.state.push.drain()
        return [message for _, message in self.sender.sent]

    def settled(self):
        """Return once the daemon has taken the steps already asked of it.

        Workers started, routine passes run. `/health` is answered on the daemon's event loop, behind the dispatches that
        loop was already asked to run, so two round trips mean they have all run.
        """
        for _ in range(2):
            self.client.get("/health")


@pytest.fixture
def fake_gh(tmp_path, monkeypatch):
    """A `gh` stand-in named by EA_GH; `fake_gh(logged_in=False)` fails `auth status`.

    `fake_gh(installed=False)` makes `gh` absent.
    """
    script = tmp_path / "fake-gh"

    def configure(logged_in: bool = True, installed: bool = True) -> None:
        if not installed:
            monkeypatch.setenv("EA_GH", str(tmp_path / "no-such-gh"))
            return
        script.write_text(f"#!/bin/sh\nexit {0 if logged_in else 1}\n")
        script.chmod(0o755)
        monkeypatch.setenv("EA_GH", str(script))

    configure()
    return configure


@pytest.fixture
def setup(cli, fake_claude, pdf_reader, fake_gh):
    """Run `ea setup` on a free port with the fake launcher."""

    def run(*extra: str, input: str | None = None):  # noqa: A002 - CliRunner's name
        return cli(
            "setup",
            "--port",
            str(free_port()),
            "--launcher",
            "fake",
            *extra,
            input=input,
        )

    return run


@pytest.fixture
def files(ea_home):
    """The install's `~/ea/` directory."""
    return EaHome.from_env().files


@pytest.fixture
def make_daemon(tmp_path):
    """Serve the daemon with a given launcher; returns `RunningDaemon`."""
    servers: list[tuple[uvicorn.Server, threading.Thread, httpx.Client, Store]] = []

    def make(launcher=None, web_root=None, clock=None, settings=None, **app_options):
        launcher = launcher or FakeLauncher()
        db = tmp_path / "ea.db"
        migrate(db)
        store = Store(db, clock=clock or fixed_clock())
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        sender = FakePushSender()
        app_options.setdefault("keys", FakeKeyStore())  # never the real keyring
        app_options.setdefault("vault_path", tmp_path / "ea-home" / "vault.enc")
        app = create_app(
            store,
            launcher,
            agents_root=tmp_path / "agents",
            base_url=url,
            web_root=web_root,
            settings=settings,
            push_sender=sender,
            stores_root=tmp_path / "ea-home" / "stores",  # where `ea_home` puts them
            **app_options,
        )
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
        return RunningDaemon(
            url=url,
            client=client,
            launcher=launcher,
            tokens=app.state.tokens,
            store=store,
            ledger=app.state.ledger,
            app=app,
            sender=sender,
        )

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


CASSETTES = Path(__file__).parent / "cassettes"


@dataclass
class Replay:
    """A `claude` stand-in that plays recorded sessions; see `replay_claude.py`."""

    cli_path: Path
    log: Path

    def play(self, monkeypatch, cassette: str) -> None:
        """Make the next sessions play `cassettes/<cassette>.jsonl`."""
        monkeypatch.setenv("EA_CASSETTE", str(CASSETTES / f"{cassette}.jsonl"))

    def calls(self) -> list[dict]:
        """What the launcher asked of `claude`: an argv, then prompts, per call."""
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]


@pytest.fixture
def replay(tmp_path, monkeypatch):
    """The replay `claude` executable, with its call log."""
    cli = tmp_path / "claude"
    cli.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).parent / "replay_claude.py"}" "$@"\n'
    )
    cli.chmod(0o755)
    log = tmp_path / "replay.log"
    monkeypatch.setenv("EA_REPLAY_LOG", str(log))
    return Replay(cli, log)


@pytest.fixture
def agent_cli(ea_home):
    """Run `ea <args>` as an agent session does: with a token and the daemon's URL.

    `agent_cli(daemon, session)(*args)`; a session of None runs with no token.
    """
    runner = CliRunner()

    def bind(daemon, session=None):
        env = {"EA_URL": daemon.url}
        if session is not None:
            env["EA_TOKEN"] = session.token

        def run(*args: str, input: str | None = None):  # noqa: A002 - CliRunner's name
            return runner.invoke(app, list(args), prog_name="ea", env=env, input=input)

        return run

    return bind


@dataclass
class Managed:
    """A session manager on a temp store, with what a test needs to watch it."""

    sessions: SessionManager
    launcher: FakeLauncher
    store: Store
    clock: ManualClock
    tokens: TokenRegistry
    published: list
    limits: UsageLimits


@pytest.fixture
def make_manager(tmp_path):
    """Build a `SessionManager` over a temp store, a fake launcher and a manual clock."""
    stores = []

    def make(launcher=None, settings=None):
        launcher = launcher or FakeLauncher()
        db = tmp_path / f"m{len(stores)}.db"
        migrate(db)
        clock = ManualClock()
        store = Store(db, clock=clock)
        stores.append(store)
        published = []
        tokens = TokenRegistry("http://daemon")
        limits = UsageLimits(store)
        sessions = SessionManager(
            store,
            launcher,
            lambda thread, event, data, event_id: published.append(
                (thread, event, data)
            ),
            tmp_path / "agents",
            tokens,
            clock,
            settings,
            limits,
        )
        return Managed(sessions, launcher, store, clock, tokens, published, limits)

    yield make
    for store in stores:
        store.close()


@dataclass
class Bench:
    """The ledger, its worker manager and the routine loop on a temp store.

    The clock is one the test moves; `loop.fire_due()` fires what it has made due.
    """

    store: Store
    ledger: Ledger
    workers: WorkerManager
    launcher: FakeLauncher
    clock: ManualClock
    tokens: TokenRegistry
    thread_events: list
    limits: UsageLimits
    routines: Routines
    loop: RoutineLoop


@pytest.fixture
def make_bench(tmp_path):
    """Build a `Bench` around a given launcher, no daemon or HTTP involved."""
    stores = []

    def make(launcher=None):
        launcher = launcher or FakeLauncher()
        db = tmp_path / f"bench{len(stores)}.db"
        migrate(db)
        clock = ManualClock()
        store = Store(db, clock=clock)
        stores.append(store)
        ledger = Ledger(store)
        tokens = TokenRegistry("http://127.0.0.1:1")
        events: list = []

        def append(thread_id, type_, gist, body, author):
            events.append((type_, body))
            return store.add_item(thread_id, type_, gist, body, author)

        limits = UsageLimits(store)
        routines = Routines(store, tmp_path / "agents")
        delivery = Delivery(store, routines, ledger, append)
        failures = RoutineFailures(routines, ledger)
        workers = WorkerManager(
            ledger,
            launcher,
            tokens,
            tmp_path / "agents",
            append,
            limits,
            delivery=delivery,
            failures=failures,
        )
        routines = Routines(store, tmp_path / "agents")
        loop = RoutineLoop(
            routines,
            ledger,
            workers.kick,
            tokens=tokens,
            failures=failures,
            delivery=delivery,
        )
        return Bench(
            store,
            ledger,
            workers,
            launcher,
            clock,
            tokens,
            events,
            limits,
            routines,
            loop,
        )

    yield make
    for store in stores:
        store.close()


@pytest.fixture
def memory_ea(daemon, agent_cli):
    """Run `ea <args>` as the Assistant's session, whose Store the verbs act on."""
    thread = daemon.store.create_thread("a topic", "assistant")
    return agent_cli(daemon, daemon.tokens.issue("assistant", thread.id))


@pytest.fixture
def memory_db(ea_home):
    """Where the Assistant's Store file lives in this test's install."""
    return EaHome.from_env().store_path("assistant")


@pytest.fixture
def mail_box(make_daemon, agent_cli, tmp_path):
    """`mail_box(provider)`: a daemon with mail on, `pepper`'s key granted to the Assistant.

    The box runs `ea mail ...` as the Assistant (`box.run(...)`, JSON parsed) and keeps
    its agents' homes in `box.agents`.
    """

    def build(provider, key="the-pepper-key-9f2c"):
        (tmp_path / "agents" / "assistant").mkdir(parents=True, exist_ok=True)
        google = isinstance(provider, GmailProvider)
        daemon = make_daemon(
            **({"gmail": provider} if google else {"mail": provider}),
            keys=FakeKeyStore(),
        )
        features = daemon.app.state.features
        features.verifiers["mail"] = lambda: None  # these tests are not about set-up
        features.turn_on("mail")
        # AgentMail holds one pasted key; a Google account holds a read and an act token.
        token = json.dumps({"access_token": key})
        for name, value in (
            [(f"google-pepper-{a}", token) for a in ("read", "act")]
            if google
            else [("mail-pepper", key)]
        ):
            agent_cli(daemon)(
                "secret", "set", name, "--for", "assistant", input=value + "\n"
            )

        class Box:
            agents = tmp_path / "agents"

            def run(self, *args, agent="assistant"):
                thread = daemon.store.create_thread("t", "assistant").id
                session = daemon.tokens.issue(agent, thread, None)
                return agent_cli(daemon, session)("mail", *args, "--account", "pepper")

            def uses(self):
                return daemon.app.state.credentials.uses()

        return Box()

    return build


@pytest.fixture
def drive_box(make_daemon, agent_cli, tmp_path):
    """`drive_box(provider)`: a daemon with drive on, `pepper`'s Google tokens granted to the Assistant.

    The box runs `ea drive ...` as the Assistant (`box.run(...)`) and keeps its agents'
    homes in `box.agents`. It holds a read token and an act token, both granted.
    """

    def build(provider, token="ya29.the-pepper-token-9f2c", act=True, act_token=None):
        (tmp_path / "agents" / "assistant").mkdir(parents=True, exist_ok=True)
        daemon = make_daemon(drive=provider, keys=FakeKeyStore())
        flags = daemon.app.state.features
        flags.verifiers["drive"] = lambda: None  # these tests are not about set-up
        flags.turn_on("drive")
        owner = agent_cli(daemon)
        tokens = {"read": token, "act": act_token or token}
        for access in ("read", "act")[: 2 if act else 1]:
            owner(
                "secret",
                "set",
                f"google-pepper-{access}",
                "--for",
                "assistant",
                input=google_token(tokens[access]) + "\n",
            )

        class Box:
            agents = tmp_path / "agents"
            features = flags
            principal = staticmethod(owner)

            def agent_cli(self, agent="assistant"):
                thread = daemon.store.create_thread("t", "assistant").id
                return agent_cli(daemon, daemon.tokens.issue(agent, thread, None))

            def run(self, *args, agent="assistant"):
                return self.agent_cli(agent)("drive", *args, "--account", "pepper")

            def uses(self):
                return daemon.app.state.credentials.uses()

        return Box()

    return build


@pytest.fixture
def calendar_box(make_daemon, agent_cli, tmp_path):
    """`calendar_box(provider)`: a daemon with calendar on, `pepper`'s Google tokens granted.

    The Assistant holds both the read and the act token; `scout` only the read one. The
    box runs `ea calendar ...` (`box.run(...)`, as the Assistant unless `agent=` says so)
    and `box.daemon` is the running daemon.
    """

    def build(provider, token="the-pepper-token-7d1e"):
        (tmp_path / "agents" / "assistant").mkdir(parents=True, exist_ok=True)
        (tmp_path / "agents" / "scout").mkdir(parents=True, exist_ok=True)
        daemon = make_daemon(calendar=provider, keys=FakeKeyStore())
        features = daemon.app.state.features
        features.verifiers["calendar"] = lambda: (
            None
        )  # these tests are not about set-up
        features.turn_on("calendar")
        value = json.dumps({"access_token": token, "refresh_token": "r"})
        for access, agents in (
            ("read", ("assistant", "scout")),
            ("act", ("assistant",)),
        ):
            args = [x for a in agents for x in ("--for", a)]
            agent_cli(daemon)(
                "secret", "set", f"google-pepper-{access}", *args, input=value + "\n"
            )

        class Box:
            def run(self, *args, agent="assistant"):
                thread = daemon.store.create_thread("t", "assistant").id
                session = daemon.tokens.issue(agent, thread, None)
                return agent_cli(daemon, session)(
                    "calendar", *args, "--account", "pepper"
                )

            def uses(self):
                return daemon.app.state.credentials.uses()

            def may(self):
                """What `ea whoami` says the Assistant may do."""
                thread = daemon.store.create_thread("t", "assistant").id
                session = daemon.tokens.issue("assistant", thread, None)
                out = agent_cli(daemon, session)("whoami", "--json").output
                return json.loads(out)["may"]

        Box.daemon = daemon
        return Box()

    return build
