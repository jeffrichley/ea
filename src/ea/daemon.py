"""The daemon: a FastAPI app over the store, the session manager and an SSE stream.

`create_app` builds the app from a store and a launcher, so tests serve it on a temp
store with `FakeLauncher`. `serve` is what `ea start` runs in a background process:
migrate the store (the only place that does), record its pid, then serve.
"""

import argparse
import asyncio
import contextlib
import json
import os
from collections import defaultdict
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import httpx
import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, model_validator

from ea.agent_api import agent_router, session_dependency
from ea.agentmail import AgentMailProvider
from ea.api_common import ItemOut, require_thread
from ea.asks import AskService
from ea.asks_api import answer_router, ask_router
from ea.attachments import STAGED, AttachmentStore
from ea.attachments_api import (
    adopt_staged,
    attachments_router,
    require_staged,
    resolve_attachments,
    staging_router,
)
from ea.brief_api import brief_router
from ea.calendar_api import calendar_router
from ea.calendar_poll import CalendarPoller
from ea.calendars import CalendarProvider
from ea.commitment_api import commitment_router
from ea.commitment_tasks import CommitmentTasks
from ea.connect_api import connect_router
from ea.credentials import Credentials
from ea.demo import demo_script
from ea.drive import DriveProvider
from ea.drive_api import drive_router
from ea.features import FEATURES, Features, Verifier
from ea.features_api import features_router
from ea.gcal import GoogleCalendarProvider
from ea.gmail import GmailProvider
from ea.gmail_poll import GmailSource
from ea.google import FEATURES as GOOGLE_FEATURES
from ea.google import Google
from ea.google_drive import GoogleDriveProvider
from ea.graph_api import graph_router
from ea.home import DaemonState, EaHome
from ea.hygiene_routine import ensure_hygiene_routines
from ea.launcher import FakeLauncher, Launcher
from ea.ledger import ASSISTANT, BLOCKED, CANCELLED, DONE, PRINCIPAL, Ledger, Task
from ea.limits import UsageLimits
from ea.mail import MailProvider
from ea.mail_api import mail_router
from ea.mail_poll import CombinedSource, MailPoller, MailSource, SearchSource
from ea.mail_routing import MailRouting
from ea.memory.stores import MemoryStores
from ea.push import FakePushSender, Presence, PushSender, PushService, WebPushSender
from ea.push_api import push_router
from ea.recall_api import recall_router
from ea.recall_log import RecallLog
from ea.recaller import Recaller
from ea.routine_api import routine_router
from ea.routine_failures import RoutineFailures
from ea.routine_loop import RoutineLoop
from ea.routine_output import Delivery
from ea.routines import Routines
from ea.sdk_launcher import SdkLauncher
from ea.secret_api import secret_router
from ea.sessions import SessionManager, SessionSettings, item_data
from ea.signals import Signals, set_acting
from ea.store import Item, Store, Thread, make_gist, migrate
from ea.task_api import principal_router, task_router
from ea.tokens import TokenRegistry
from ea.vault import (
    FallbackKeyStore,
    FileKeyStore,
    KeyringKeyStore,
    KeyStore,
    Vault,
    VaultError,
)
from ea.workers import DISPATCH_EVERY_SECONDS, WorkerManager

KEEPALIVE_SECONDS = 15
SWEEP_SECONDS = 30
GOOGLE_REFRESH_SECONDS = 300  # tokens last an hour: look for ones expiring every 5 min


class NewMessage(BaseModel):
    """A message the principal sends: words, attachments (by id), or both."""

    text: str = ""
    attachments: list[str] = []

    @model_validator(mode="after")
    def _not_empty(self) -> "NewMessage":
        self.text = self.text.strip()
        if not self.text and not self.attachments:
            raise ValueError("a message needs text or an attachment")
        return self


class NewThread(BaseModel):
    """The first message of a new thread: words, files staged for it (by id), or both."""

    text: str = ""
    attachments: list[str] = []

    @model_validator(mode="after")
    def _not_empty(self) -> "NewThread":
        self.text = self.text.strip()
        if not self.text and not self.attachments:
            raise ValueError("a new thread needs text or an attachment")
        return self


def _title(body: NewThread, files: AttachmentStore) -> str:
    """A new thread's title: its first line, else its first file's name."""
    if body.text:
        return body.text.splitlines()[0][:80]
    first = files.find(STAGED, body.attachments[0])
    return first.name if first is not None else "Attached files"


class ThreadOut(BaseModel):
    """A thread."""

    id: str
    title: str
    holder: str
    created_at: str
    updated_at: str
    latest_gist: str | None = None


class Stopped(BaseModel):
    """Whether a turn was running to stop."""

    stopped: bool


class Health(BaseModel):
    """The daemon's liveness."""

    status: str


def _thread_out(thread: Thread, latest_gist: str | None = None) -> ThreadOut:
    return ThreadOut(**thread.__dict__, latest_gist=latest_gist)


class Broker:
    """Fans a thread's stream events out to whoever is subscribed to it."""

    def __init__(self) -> None:
        """Start with no subscribers."""
        self._queues: defaultdict[
            str, set[asyncio.Queue[tuple[str, dict[str, Any], int | None]]]
        ] = defaultdict(set)

    def subscribe(
        self, thread_id: str
    ) -> asyncio.Queue[tuple[str, dict[str, Any], int | None]]:
        """Open a queue receiving the thread's events from now on."""
        queue: asyncio.Queue[tuple[str, dict[str, Any], int | None]] = asyncio.Queue()
        self._queues[thread_id].add(queue)
        return queue

    def unsubscribe(
        self,
        thread_id: str,
        queue: asyncio.Queue[tuple[str, dict[str, Any], int | None]],
    ) -> None:
        """Close a queue opened by `subscribe`."""
        self._queues[thread_id].discard(queue)

    def publish(
        self, thread_id: str, event: str, data: dict[str, Any], event_id: int | None
    ) -> None:
        """Hand an event to every subscriber of the thread."""
        for queue in self._queues[thread_id]:
            queue.put_nowait((event, data, event_id))


def _frame(event: str, data: dict[str, Any], event_id: int | None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data)}\n\n"


async def event_stream(  # noqa: PLR0913 -- a stream is these, two of them optional
    store: Store,
    broker: Broker,
    thread_id: str,
    after: int,
    *,
    presence: Presence | None = None,
    running: Callable[[str], bool] | None = None,
) -> AsyncIterator[str]:
    """Replay the thread's items after `after`, then follow it live.

    After the replay it says whether a turn is running (`running`), then each
    turn's start and end as they happen.
    """
    queue = broker.subscribe(thread_id)
    attending = presence.attend() if presence else contextlib.nullcontext()
    try:
        attending.__enter__()
        # Subscribed before replaying, so nothing lands in the gap; `last` drops
        # any item both the replay and the live queue carry.
        yield ": subscribed\n\n"
        last = after
        # Items that change in place may have changed while the client was away; they
        # carry no event id, so the client's place in the stream is unmoved.
        for item in store.revisable_items(thread_id, after):
            yield _frame("item", item_data(item), None)
        for item in store.list_items(thread_id, after):
            last = item.seq
            yield _frame("item", item_data(item), item.seq)
        if running is not None:
            yield _frame("turn", {"running": running(thread_id)}, None)
        while True:
            try:
                event, data, event_id = await asyncio.wait_for(
                    queue.get(), KEEPALIVE_SECONDS
                )
            except TimeoutError:
                yield ": keepalive\n\n"
                continue
            if event_id is not None:
                if event_id <= last:
                    continue
                last = event_id
            yield _frame(event, data, event_id)
    finally:
        attending.__exit__(None, None, None)
        broker.unsubscribe(thread_id, queue)


async def _keep_house(
    sessions: SessionManager,
    asks: AskService,
    files: AttachmentStore,
    clock: Callable[[], datetime],
) -> None:  # pragma: no cover
    """Warm the spare Assistant, then sweep idle sessions, overdue asks and old files."""
    with contextlib.suppress(Exception):  # no spare only costs the first thread time
        await sessions.warm_spare()
    while True:
        await asyncio.sleep(SWEEP_SECONDS)
        with contextlib.suppress(Exception):  # one bad sweep must not end the timer
            await sessions.sweep()
        with contextlib.suppress(Exception):
            await sessions.resume()
        with contextlib.suppress(Exception):
            asks.sweep_overdue()
        with contextlib.suppress(Exception):
            await asyncio.to_thread(files.sweep, clock().timestamp())


def _on_task_change(sessions: SessionManager) -> Callable[[Task], None]:
    """Settle a task's progress cards when it finishes or stops.

    A task the principal asked for, like a carry-on from their answer, also reports
    how it ended in its thread.
    """

    def changed(task: Task) -> None:
        if task.status == DONE:
            outcome = task.result_gist or "Done"
            sessions.settle_progress(task.id, "done", outcome)
        elif task.status == CANCELLED:
            sessions.settle_progress(task.id, "cancelled", "Cancelled")
            return
        elif task.status == BLOCKED:
            outcome = f"Couldn't finish: {task.block_reason or 'blocked'}"
            sessions.settle_progress(task.id, "blocked", task.block_reason or "Blocked")
        else:
            return
        if task.requester == PRINCIPAL and task.thread_id is not None:
            sessions.append(
                task.thread_id,
                "message",
                make_gist(outcome),
                {"text": outcome},
                task.assignee,
            )

    return changed


def _observing(push: PushService, signals: Signals) -> Callable[[Item], None]:
    """What hears each item as it is saved: the push service, and the signals."""

    def observe(item: Item) -> None:
        push.item(item)
        signals.item_posted(item)

    return observe


def _mark_actor(tokens: TokenRegistry) -> Callable[..., Any]:
    """A route dependency noting which task's session makes the request, if any.

    Signals recorded while serving it are then attributed to that task's routine.
    """

    async def mark(request: Request) -> None:
        header = request.headers.get("authorization", "")
        session = tokens.lookup(header.removeprefix("Bearer ").strip())
        if session is not None and session.task_id is not None:
            set_acting(session.task_id)

    return mark


def _verifiers(credentials: Credentials, google: Google) -> dict[str, Verifier]:
    """How each feature's connection is checked; a feature with none stays pending."""

    def mail() -> str | None:
        try:
            if any(name.startswith("mail-") for name in credentials.names()):
                return None
            if google.verifier() is None:
                return None
        except VaultError as error:
            return str(error)
        return FEATURES["mail"]

    return {"mail": mail, "calendar": google.verifier, "drive": google.verifier}


def _dispatching(workers: WorkerManager, every: float | None) -> Any:  # noqa: ANN401 -- FastAPI's lifespan type
    """A lifespan that dispatches worker sessions at start and then on a timer."""

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        timer = (
            asyncio.get_running_loop().create_task(workers.run_forever(every))
            if every is not None
            else None
        )
        workers.kick()
        try:
            yield
        finally:
            if timer is not None:
                timer.cancel()

    return lifespan


def _default_keys(home: EaHome) -> KeyStore:
    """The vault's key: the OS keyring's, or a principal-only key file without one."""
    return FallbackKeyStore(
        KeyringKeyStore(str(home.root)), FileKeyStore(home.vault_key_file)
    )


def create_app(  # noqa: C901, PLR0913, PLR0915, PLR0917 -- wiring: one route per endpoint
    store: Store,
    launcher: Launcher,
    agents_root: Path,
    base_url: str = "",
    clock: Callable[[], datetime] | None = None,
    settings: SessionSettings | None = None,
    web_root: Path | None = None,
    dispatch_every: float | None = DISPATCH_EVERY_SECONDS,
    push_sender: PushSender | None = None,
    stores_root: Path | None = None,
    hygiene_routines: bool = False,
    vault_path: Path | None = None,
    keys: KeyStore | None = None,
    mail: MailProvider | None = None,
    drive: DriveProvider | None = None,
    gmail: MailProvider | None = None,
    calendar: CalendarProvider | None = None,
    google_transport: httpx.BaseTransport | None = None,
) -> FastAPI:
    """Build the daemon's app over `store`, running sessions through `launcher`.

    `base_url` is the address agents' `ea` reaches the daemon at; sessions get it
    beside their token. `clock` and `settings` drive the session lifecycle; while the
    app runs it keeps a spare Assistant warm, sweeps idle sessions and dispatches
    worker sessions. With `web_root`, the PWA's build there is served at `/`, behind
    the API's routes. `dispatch_every` is how often the worker manager looks for tasks
    that became startable by the clock; None leaves that to the caller. `push_sender`
    delivers web pushes (the real one when None). `stores_root` is the directory of the
    agents' Stores (`EaHome.stores` when None), reached on `app.state.memory`.
    `vault_path` is the encrypted vault file (`vault.enc` in the data dir when None),
    opened with the key `keys` holds (the OS keyring's when None). `mail` is the mail
    provider for `mail-<account>` secrets (AgentMail when None); `gmail` is the one for
    Google accounts (Gmail when None); an account's secrets say which it is. `calendar`
    is the provider the calendar verbs call (Google Calendar when None); `drive` the
    drive provider (Google Drive when None).
    `google_transport` carries the daemon's calls to Google's OAuth endpoints (the real
    network when None).
    `hygiene_routines` gives every home its weekly memory-hygiene routine now and on
    each pass of the routine loop, so a home made later gets one too.
    Attachments are kept in `attachments/` beside the agents' homes.
    """
    broker = Broker()
    tokens = TokenRegistry(base_url)
    limits = UsageLimits(store)
    presence = Presence()
    push = PushService(store, push_sender or WebPushSender(store), presence)
    now = clock or (lambda: datetime.now(UTC))  # noqa: TID251 - the real clock, unless a test injects one
    signals = Signals(store)
    sessions = SessionManager(
        store,
        launcher,
        broker.publish,
        agents_root,
        tokens,
        now,
        settings,
        limits,
        _observing(push, signals),
    )
    memory = MemoryStores(stores_root or EaHome.from_env().stores, now)
    recall_log = RecallLog(store, lambda agent: memory.settings(agent).recall.log_days)
    recall_log.prune()
    recaller = Recaller(memory, recall_log)
    progress = _on_task_change(sessions)

    def task_changed(task: Task) -> None:
        progress(task)
        commitments.settle(task)  # a closed commitment task ends its record

    ledger = Ledger(store, task_changed, signals)
    commitments = CommitmentTasks(store, ledger, memory)
    routines = Routines(store, agents_root)
    delivery = Delivery(store, routines, ledger, sessions.append)
    failures = RoutineFailures(routines, ledger, push=push)
    workers = WorkerManager(
        ledger,
        launcher,
        tokens,
        agents_root,
        sessions.append,
        limits,
        push,
        delivery,
        failures,
        recaller,
    )
    install = EaHome.from_env()
    credentials = Credentials(
        Vault(
            vault_path or install.vault,
            keys or _default_keys(install),
        ),
        store,
    )
    asks = AskService(store, ledger, sessions, workers, push, credentials)
    routines = Routines(store, agents_root)

    def ensure_hygiene() -> None:
        ensure_hygiene_routines(routines, agents_root)

    routine_loop = RoutineLoop(
        routines,
        ledger,
        workers.kick,
        push=push,
        tokens=tokens,
        limits=limits,
        failures=failures,
        delivery=delivery,
        on_tick=ensure_hygiene if hygiene_routines else None,
    )
    if hygiene_routines:
        ensure_hygiene()
    signals.on_match = routine_loop.wake
    dispatching = _dispatching(workers, dispatch_every)

    @contextlib.asynccontextmanager
    async def lifespan(app_: FastAPI) -> AsyncIterator[None]:
        await asyncio.to_thread(memory.warm)  # so the first recall meets its budget
        housekeeping = asyncio.get_running_loop().create_task(
            _keep_house(sessions, asks, files, now)
        )
        firing = asyncio.get_running_loop().create_task(routine_loop.run_forever())
        refreshing = asyncio.get_running_loop().create_task(
            app_.state.google.run_forever(GOOGLE_REFRESH_SECONDS)
        )
        polling = asyncio.get_running_loop().create_task(
            app_.state.mail_poller.run_forever()
        )
        polling_calendars = asyncio.get_running_loop().create_task(
            app_.state.calendar_poller.run_forever()
        )
        try:
            async with dispatching(app_):
                yield
        finally:
            housekeeping.cancel()
            firing.cancel()
            refreshing.cancel()
            polling.cancel()
            polling_calendars.cancel()
            await asyncio.gather(
                housekeeping,
                firing,
                refreshing,
                polling,
                polling_calendars,
                return_exceptions=True,
            )

    files = AttachmentStore(agents_root.parent / "attachments")
    app = FastAPI(
        title="ea daemon",
        version="0.1.0",
        lifespan=lifespan,
        dependencies=[Depends(_mark_actor(tokens))],
    )
    app.state.tokens = tokens
    app.state.memory = memory
    app.state.ledger = ledger
    app.state.workers = workers
    app.state.asks = asks
    app.state.push = push
    app.state.sessions = sessions
    app.state.routines = routines
    app.state.routine_loop = routine_loop
    app.state.credentials = credentials
    gmail_provider = gmail or GmailProvider(httpx.Client(timeout=15))
    mail_routing = MailRouting(
        mail or AgentMailProvider(httpx.Client(timeout=15)),
        gmail_provider,
        credentials.names,
    )
    calendar_provider = calendar or GoogleCalendarProvider(httpx.Client(timeout=15))
    drive_provider = drive or GoogleDriveProvider(httpx.Client(timeout=15))
    google = Google(
        credentials,
        store,
        httpx.Client(transport=google_transport, timeout=15),
        store.now,
    )
    app.state.google = google
    features = Features(store, signals, routines, _verifiers(credentials, google))
    app.state.features = features
    app.state.signals = signals
    mail_sources: list[MailSource] = [SearchSource(mail_routing.default, credentials)]
    if isinstance(gmail_provider, GmailProvider):
        mail_sources.append(GmailSource(gmail_provider, credentials))
    mail_poller = MailPoller(store, signals, features, CombinedSource(*mail_sources))
    app.state.mail_poller = mail_poller
    app.state.calendar_poller = CalendarPoller(
        store, signals, features, credentials, calendar_provider, routines
    )

    def google_connected() -> None:
        for feature in GOOGLE_FEATURES:
            features.connected(feature)

    google.on_connected = google_connected

    def google_reconnect(account: str, needed: bool) -> None:
        card = f"google:{account}"
        if needed:
            ledger.raise_routine_card(
                ASSISTANT,
                card,
                make_gist(f"Reconnect Google: account {account} was disconnected"),
                1,
                kind="reconnect",
            )
        else:
            ledger.dismiss_routine_cards(card)

    google.on_reconnect = google_reconnect
    for router in (
        agent_router(store, sessions, tokens, ledger, workers),
        attachments_router(store, files),
        staging_router(files),
        task_router(ledger, workers, session_dependency(tokens)),
        principal_router(ledger, workers),
        commitment_router(commitments, workers, session_dependency(tokens)),
        ask_router(asks, session_dependency(tokens)),
        answer_router(asks, tokens, agents_root),
        brief_router(store, ledger, presence),
        push_router(store, push),
        routine_router(routines, routine_loop, ledger, session_dependency(tokens)),
        graph_router(),
        recall_router(recaller, session_dependency(tokens)),
        secret_router(credentials, tokens, session_dependency(tokens), agents_root),
        features_router(features, tokens),
        mail_router(
            credentials,
            mail_routing,
            session_dependency(tokens),
            agents_root,
            features,
        ),
        drive_router(
            credentials,
            drive_provider,
            session_dependency(tokens),
            agents_root,
            features,
        ),
        calendar_router(
            credentials,
            calendar_provider,
            session_dependency(tokens),
            features,
            store.now,
        ),
        connect_router(google, tokens, agents_root),
    ):
        app.include_router(router)

    @app.get("/health", response_model=Health)
    async def health() -> Health:
        return Health(status="ok")

    @app.get("/threads", response_model=list[ThreadOut])
    def list_threads() -> list[ThreadOut]:
        gists = store.latest_gists()
        return [_thread_out(t, gists.get(t.id)) for t in store.list_threads()]

    @app.post("/threads", response_model=ThreadOut, status_code=201)
    async def create_thread(body: NewThread) -> ThreadOut:
        require_staged(files, body.attachments)
        thread = store.create_thread(_title(body, files), holder=ASSISTANT)
        attached = adopt_staged(files, thread.id, body.attachments)
        sessions.post(thread.id, PRINCIPAL, body.text, attached)
        return _thread_out(thread)

    @app.post("/threads/{thread_id}/messages", response_model=ItemOut, status_code=201)
    async def post_message(thread_id: str, body: NewMessage) -> ItemOut:
        require_thread(store, thread_id)
        attached = resolve_attachments(files, thread_id, body.attachments)
        item = sessions.post(thread_id, PRINCIPAL, body.text, attached)
        return ItemOut(**item_data(item))

    @app.post("/threads/{thread_id}/stop", response_model=Stopped)
    async def stop_thread(thread_id: str) -> Stopped:
        """Interrupt the thread's current turn at once."""
        try:
            return Stopped(stopped=await sessions.stop(thread_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="no such thread") from None

    @app.get("/threads/{thread_id}/items", response_model=list[ItemOut])
    def list_items(thread_id: str, after: int = 0) -> list[ItemOut]:
        require_thread(store, thread_id)
        return [ItemOut(**item_data(i)) for i in store.list_items(thread_id, after)]

    @app.get(
        "/threads/{thread_id}/stream",
        response_class=StreamingResponse,
        responses={
            200: {
                "description": (
                    "Server-sent events: `item` (a saved item, id = its seq) and "
                    "`delta` (a piece of the reply being written). Items after "
                    "`after` (or Last-Event-ID) are replayed first."
                ),
                "content": {"text/event-stream": {"schema": {"type": "string"}}},
            }
        },
    )
    async def stream(
        thread_id: str,
        after: Annotated[int | None, Query()] = None,
        last_event_id: Annotated[str | None, Header()] = None,
    ) -> StreamingResponse:
        require_thread(store, thread_id)
        start = after if after is not None else int(last_event_id or 0)
        return StreamingResponse(
            event_stream(
                store,
                broker,
                thread_id,
                start,
                presence=presence,
                running=sessions.turn_running,
            ),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    if web_root is not None:
        # Last, so every route above wins; the PWA keeps its place in its own state.
        app.mount("/", StaticFiles(directory=web_root, html=True), name="pwa")
    return app


def default_web_root() -> Path | None:
    """The PWA build beside the source tree (`web/dist`), if it has been built."""
    built = Path(__file__).resolve().parents[2] / "web" / "dist"
    return built if (built / "index.html").is_file() else None


def _make_push_sender(name: str) -> PushSender | None:
    # The fake launcher is for tests and demos: it never reaches a real push service.
    return FakePushSender() if name == "fake" else None


def _make_launcher(name: str, home: EaHome) -> Launcher:
    if name == "sdk":
        return SdkLauncher(models=home.models())
    if name == "fake":
        return FakeLauncher(demo_script)
    raise SystemExit(f"unknown launcher: {name}")


def serve(
    home: EaHome, host: str, port: int, launcher_name: str, web_root: Path | None
) -> None:  # pragma: no cover
    """Migrate the store, record this process, and serve until told to stop.

    Run in its own process by `ea start`, so the test run does not measure it.
    """
    migrate(home.db)
    # The one place the clock is wired in.
    store = Store(home.db, clock=lambda: datetime.now(UTC))  # noqa: TID251 - the real clock, wired in once for the daemon
    app = create_app(
        store,
        _make_launcher(launcher_name, home),
        home.agents,
        base_url=f"http://{host}:{port}",
        clock=lambda: datetime.now(UTC),  # noqa: TID251 - the same real clock for the app
        settings=home.session_settings(),
        web_root=web_root,
        push_sender=_make_push_sender(launcher_name),
        stores_root=home.stores,
        hygiene_routines=True,
        vault_path=home.vault,
        keys=_default_keys(home),
    )
    home.write_state(DaemonState(pid=os.getpid(), host=host, port=port))
    try:
        uvicorn.run(app, host=host, port=port, timeout_graceful_shutdown=2)
    finally:
        # uvicorn re-raises SIGTERM after shutdown, so on `ea stop` this never runs
        # and `ea stop` clears the state file itself.
        home.clear_state()
        store.close()


def main() -> None:  # pragma: no cover
    """Entry point of the daemon process: `python -m ea.daemon`."""
    parser = argparse.ArgumentParser(prog="ea.daemon")
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--files", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    # `sdk` runs real Claude on the subscription; `fake` plays scripted replies.
    parser.add_argument("--launcher", default="sdk")
    parser.add_argument("--web", type=Path, help="The PWA build to serve.")
    args = parser.parse_args()
    serve(
        EaHome(args.home, args.files),
        args.host,
        args.port,
        args.launcher,
        args.web or default_web_root(),
    )


if __name__ == "__main__":
    main()
