"""The daemon's routes for agents, under `/agent`.

Every call carries a session token (`Authorization: Bearer`). The token fixes who is
acting and in which thread; what a session may post is decided here, never by `ea`.
An agent posts messages (holder only) and progress, and can never post an answer or an
event: those are the principal's and the daemon's.
"""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from ea.api_common import ItemOut, Text, refuse, require_thread
from ea.sessions import SessionManager, item_data
from ea.store import Item, Store, make_gist
from ea.tokens import AgentSession, TokenRegistry

MAY = [
    "post message",
    "post progress",
    "thread read",
    "whoami",
    "task create|list|show|done|block|depend|assign|cancel",
]
POSTABLE = ("message", "progress")


class NewAgentItem(BaseModel):
    """An item an agent posts through `ea post`."""

    type: str
    text: Text
    task: str | None = None
    state: Literal["running", "done", "failed"] = "running"


class WhoAmI(BaseModel):
    """Which agent a token speaks for, and what it may do."""

    agent: str
    session: str
    thread: str
    may: list[str]


def _post(
    store: Store, sessions: SessionManager, session: AgentSession, body: NewAgentItem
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
    return sessions.progress(thread.id, session.agent, task, body.text, body.state)


def session_dependency(tokens: TokenRegistry) -> Callable[..., AgentSession]:
    """The route dependency that finds the calling session from its token, or 401."""

    def current_session(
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
        return session

    return current_session


def agent_router(
    store: Store, sessions: SessionManager, tokens: TokenRegistry
) -> APIRouter:
    """Routes for agents, checking every call against `tokens`."""
    router = APIRouter(prefix="/agent")
    current_session = session_dependency(tokens)

    acting = Annotated[AgentSession, Depends(current_session)]

    @router.get("/whoami", response_model=WhoAmI)
    def whoami(session: acting) -> WhoAmI:
        return WhoAmI(
            agent=session.agent,
            session=session.session,
            thread=session.thread_id or "",
            may=MAY,
        )

    @router.post("/items", response_model=ItemOut, status_code=201)
    async def post_item(body: NewAgentItem, session: acting) -> ItemOut:
        return ItemOut(**item_data(_post(store, sessions, session, body)))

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
