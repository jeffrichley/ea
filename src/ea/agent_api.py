"""The daemon's routes for agents, under `/agent`.

Every call carries a session token (`Authorization: Bearer`). The token fixes who is
acting and in which thread; what a session may post is decided here, never by `ea`.
An agent posts messages (holder only) and progress, and can never post an answer or an
event: those are the principal's and the daemon's.
"""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel

from ea.api_common import ItemOut, Text, refuse, require_thread
from ea.ledger import ASSISTANT, Ledger
from ea.sessions import SessionManager, item_data
from ea.store import Item, Store, make_gist
from ea.tokens import AgentSession, TokenRegistry
from ea.workers import WorkerManager

MAY = [
    "post message",
    "post progress",
    "thread read",
    "thread open",
    "whoami",
    "add|write|show|find|timeline|confirm|end",
    "kind list|create",
    "index|about",
    "hygiene run|merge|drop-kind",
    "eval propose|confirm",
    "link|unlink|alias add|strict|rm|pin",
    "ask approval|choice|withdraw",
    "task create|list|show|done|block|depend|assign|cancel",
]
POSTABLE = ("message", "progress")


class NewAgentItem(BaseModel):
    """An item an agent posts through `ea post`."""

    type: str
    text: Text
    task: str | None = None
    state: Literal["running", "done", "failed"] = "running"


class NewThread(BaseModel):
    """A thread an agent opens to reach the principal."""

    text: Text
    title: Text | None = None


class OpenedThread(BaseModel):
    """The thread an agent opened."""

    id: str
    title: str


class NoticeOut(BaseModel):
    """A notice for a chat session's next turn."""

    gist: str
    urgent: bool


class WhoAmI(BaseModel):
    """Which agent a token speaks for, and what it may do."""

    agent: str
    token_id: str
    thread: str
    may: list[str]


def _post(
    store: Store,
    sessions: SessionManager,
    ledger: Ledger,
    session: AgentSession,
    body: NewAgentItem,
) -> Item:
    """Post what the session's agent may post to its thread, or refuse."""
    if body.type not in POSTABLE:
        raise refuse(
            403,
            f"agents cannot post a {body.type}: "
            "post with `ea post message` or `ea post progress`",
        )
    if session.thread_id is None:
        raise refuse(
            403,
            "this worker session has no thread to post in: "
            "`ea task show` names its task",
        )
    thread = require_thread(store, session.thread_id)
    if body.type == "message" and thread.holder != session.agent:
        raise refuse(
            403,
            f"{thread.holder} holds this thread, not {session.agent}: "
            f"read it with `ea thread read {thread.id}`",
        )
    if body.type == "message":
        return sessions.append(
            thread.id,
            "message",
            make_gist(body.text),
            {"text": body.text},
            session.agent,
        )
    task = body.task or session.task_id
    if task is None:
        raise refuse(
            422, "progress needs a task: `ea post progress --task <name> <text>`"
        )
    task_id, task_name = _progress_task(ledger, task)
    return sessions.progress(
        thread.id,
        session.agent,
        task=task_id,
        task_name=task_name,
        text=body.text,
        state=body.state,
    )


def _progress_task(ledger: Ledger, ref: str) -> tuple[str, str]:
    """The id and name of the ledger task `ref` names, or `ref` twice for a bare label."""
    try:
        task = ledger.resolve(ref)
    except HTTPException as error:
        if error.status_code != status.HTTP_404_NOT_FOUND:
            raise
        return ref, ref
    return task.id, task.name


def session_dependency(tokens: TokenRegistry) -> Callable[..., AgentSession]:
    """The route dependency that finds the calling session from its token, or 401."""

    def current_session(
        request: Request,
        authorization: Annotated[str | None, Header()] = None,
    ) -> AgentSession:
        token = (authorization or "").removeprefix("Bearer ").strip()
        session = tokens.lookup(token) if token else None
        if session is None:
            raise refuse(
                401,
                "no live session token: `ea` acts only inside a session, "
                "where EA_TOKEN is set; `ea whoami` checks it",
            )
        if session.read_only and request.method not in ("GET", "HEAD"):
            raise refuse(
                403,
                "this token reads only: a check may run `ea` read verbs, "
                "not change anything",
            )
        return session

    return current_session


def _open_thread(  # noqa: PLR0913, PLR0917 -- wiring: the route's collaborators
    store: Store,
    sessions: SessionManager,
    ledger: Ledger,
    workers: WorkerManager,
    session: AgentSession,
    body: NewThread,
) -> OpenedThread:
    """Open a thread held by the Assistant, with the opener's text as its first item.

    No chat session starts: it starts when the principal replies. A worker session
    that opens a thread is finished by it: its task closes and its session is ended.
    """
    title = body.title or body.text.splitlines()[0][:80]
    thread = store.create_thread(title, holder=ASSISTANT)
    sessions.append(
        thread.id,
        "message",
        make_gist(body.text),
        {"text": body.text, "opened_by": session.agent},
        session.agent,
    )
    if session.task_id is not None:
        ledger.done(
            ledger.require(session.task_id),
            make_gist(f"Opened a thread for the principal: {title}"),
            [thread.id],
        )
        workers.end_session(session.token)
        workers.kick()
    return OpenedThread(id=thread.id, title=thread.title)


def agent_router(
    store: Store,
    sessions: SessionManager,
    tokens: TokenRegistry,
    ledger: Ledger,
    workers: WorkerManager,
) -> APIRouter:
    """Routes for agents, checking every call against `tokens`."""
    router = APIRouter(prefix="/agent")
    current_session = session_dependency(tokens)

    acting = Annotated[AgentSession, Depends(current_session)]

    @router.get("/whoami", response_model=WhoAmI)
    def whoami(session: acting) -> WhoAmI:
        return WhoAmI(
            agent=session.agent,
            token_id=session.token_id,
            thread=session.thread_id or "",
            may=MAY,
        )

    @router.post("/items", response_model=ItemOut, status_code=201)
    async def post_item(body: NewAgentItem, session: acting) -> ItemOut:
        return ItemOut(**item_data(_post(store, sessions, ledger, session, body)))

    @router.post("/threads", response_model=OpenedThread, status_code=201)
    async def open_thread(body: NewThread, session: acting) -> OpenedThread:
        return _open_thread(store, sessions, ledger, workers, session, body)

    @router.post("/notices/take", response_model=list[NoticeOut])
    def take_notices(session: acting) -> list[NoticeOut]:
        """Hand a chat session its thread's pending notices, once each.

        A worker session, or one whose agent does not hold the thread, gets none.
        """
        thread = store.get_thread(session.thread_id) if session.thread_id else None
        if session.task_id is not None or thread is None:
            return []
        if thread.holder != session.agent:
            return []
        return [
            NoticeOut(gist=n.gist, urgent=n.urgent)
            for n in ledger.take_notices(thread.id)
        ]

    @router.get(
        "/threads/{thread_id}/items",
        response_model=list[ItemOut],
        dependencies=[Depends(current_session)],
    )
    def read_thread(thread_id: str, since: str | None = None) -> list[ItemOut]:
        require_thread(store, thread_id)
        after = 0
        if since is not None:
            seq = store.item_seq(thread_id, since)
            if seq is None:
                raise refuse(
                    422, f"no item {since} in this thread: `ea thread read {thread_id}`"
                )
            after = seq
        return [ItemOut(**item_data(i)) for i in store.list_items(thread_id, after)]

    return router
