"""The routes for asks: `/agent/asks` to file and withdraw, and the principal's answer.

An agent files an approval request or a choice (a principal task, and an item in its
thread) and withdraws its own; it can never answer. The principal answers an item once,
through `POST /threads/{thread_id}/items/{item_id}/answer`, or, for an ask its session
filed with no thread, `POST /tasks/{task_id}/answer`.
"""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ea.api_common import ItemOut, Text, refuse
from ea.asks import Answer, ApprovalAsk, AskService, ChoiceAsk
from ea.sessions import item_data
from ea.task_api import TaskOut, parse_time, task_out
from ea.tokens import AgentSession

MAX_OPTIONS_SENT = 20  # more than the 6 a choice takes, so the refusal names the rule


class ApprovalBody(BaseModel):
    """What `ea ask approval` sends."""

    summary: Text
    kind: Text
    target: Text
    payload: str | None = None
    acts_as: Literal["you", "agent"] = "agent"
    why: Text
    needed_by: str | None = None


class OptionBody(BaseModel):
    """One option of a choice."""

    label: Text
    detail: str | None = None


class ChoiceBody(BaseModel):
    """What `ea ask choice` sends."""

    question: Text
    options: list[OptionBody] = Field(max_length=MAX_OPTIONS_SENT)
    recommended: int
    allow_something_else: bool = False


class AnswerBody(BaseModel):
    """The principal's answer: a decision, an option, or something else."""

    decision: Literal["approved", "declined"] | None = None
    edited_payload: str | None = None
    option_id: str | None = None
    something_else: Text | None = None
    via: str = "pwa"


class AskOut(BaseModel):
    """A filed ask: its task and, if its session had a thread, its item."""

    task_id: str
    item_id: str | None
    task: TaskOut


def ask_router(
    asks: AskService, current_session: Callable[..., AgentSession]
) -> APIRouter:
    """Routes for agents to file and withdraw asks, under `/agent/asks`."""
    router = APIRouter(prefix="/agent/asks")
    acting = Annotated[AgentSession, Depends(current_session)]

    @router.post("/approval", response_model=AskOut, status_code=201)
    async def approval(body: ApprovalBody, session: acting) -> AskOut:
        filed = asks.file_approval(
            session,
            ApprovalAsk(
                summary=body.summary,
                kind=body.kind,
                target=body.target,
                payload=body.payload,
                acts_as=body.acts_as,
                why=body.why,
                needed_by=parse_time(body.needed_by, "--needed-by"),
            ),
        )
        return AskOut(
            task_id=filed.task.id,
            item_id=filed.item.id if filed.item else None,
            task=task_out(filed.task),
        )

    @router.post("/choice", response_model=AskOut, status_code=201)
    async def choice(body: ChoiceBody, session: acting) -> AskOut:
        filed = asks.file_choice(
            session,
            ChoiceAsk(
                question=body.question,
                options=[(o.label, o.detail) for o in body.options],
                recommended=body.recommended,
                allow_something_else=body.allow_something_else,
            ),
        )
        return AskOut(
            task_id=filed.task.id,
            item_id=filed.item.id if filed.item else None,
            task=task_out(filed.task),
        )

    @router.post("/{ref}/withdraw", response_model=TaskOut)
    async def withdraw(ref: str, session: acting) -> TaskOut:
        return task_out(asks.withdraw(session, ref))

    return router


def _checked(body: "AnswerBody") -> Answer:
    if body.decision is None and body.option_id is None and body.something_else is None:
        raise refuse(422, "an answer is a decision, an option_id or something_else")
    return Answer(**body.model_dump())


def answer_router(asks: AskService) -> APIRouter:
    """The principal's routes to answer an approval request or choice."""
    router = APIRouter()

    @router.post("/threads/{thread_id}/items/{item_id}/answer", response_model=ItemOut)
    async def answer(thread_id: str, item_id: str, body: AnswerBody) -> ItemOut:
        saved = asks.answer(thread_id, item_id, _checked(body))
        return ItemOut(**item_data(saved))

    @router.post("/tasks/{task_id}/answer", response_model=ItemOut)
    async def answer_held(task_id: str, body: AnswerBody) -> ItemOut:
        """Answer an ask that was filed with no thread, by its task."""
        saved = asks.answer_held(task_id, _checked(body))
        return ItemOut(**item_data(saved))

    return router
