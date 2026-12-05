"""Auto-recall over the API: the daemon matches a message against its agent's Store.

A UserPromptSubmit hook is a new `ea` process for every message, and a cold recall
imports `dateparser` and `wordfreq` (about 0.7 s), so it can never meet the 200 ms
budget in the hook. The warm daemon does it instead (`ea.memory.recall.warm`, run at
start), and the hook asks with a hard client timeout (`ea hook recall`). The daemon
logs every recall (`ea.recall_log`), and links the session's next `ea find` to it.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ea.api_common import Text
from ea.recaller import Recaller
from ea.tokens import AgentSession


class RecallIn(BaseModel):
    """The message to recall for."""

    message: Text


class RecallOut(BaseModel):
    """What to inject (empty for nothing) and the cards' refs."""

    context: str
    refs: list[str]


class FollowUpIn(BaseModel):
    """An `ea find` query."""

    query: Text


class FollowUpOut(BaseModel):
    """Whether the find was linked to a recall."""

    linked: bool


class FollowUpTurn(BaseModel):
    """A turn whose recall an `ea find` followed."""

    message: str
    injected: list[str]
    at: str
    query: str


def recall_router(
    recaller: Recaller, current_session: Callable[..., AgentSession]
) -> APIRouter:
    """The agent routes under `/agent/recall`: recall, follow-up, and the agent's own turns."""
    router = APIRouter(prefix="/agent/recall")
    acting = Annotated[AgentSession, Depends(current_session)]

    @router.post("", response_model=RecallOut)
    def recall(body: RecallIn, session: acting) -> RecallOut:
        injection = recaller.recall(session, body.message)
        return RecallOut(context=injection.text, refs=list(injection.refs))

    @router.post("/followup", response_model=FollowUpOut)
    def follow_up(body: FollowUpIn, session: acting) -> FollowUpOut:
        return FollowUpOut(linked=recaller.log.follow_up(session.token_id, body.query))

    @router.get("/followups", response_model=list[FollowUpTurn])
    def follow_ups(session: acting) -> list[FollowUpTurn]:
        return [
            FollowUpTurn.model_validate(turn)
            for turn in recaller.log.followups(session.agent)
        ]

    return router
