"""The routes for asks: `/agent/asks` to file and withdraw, and the principal's answer.

An agent files an approval request, a choice or a secret request (a principal task, and
an item in its thread) and withdraws its own; it can never answer. The principal answers an item once,
through `POST /threads/{thread_id}/items/{item_id}/answer`, or, for an ask its session
filed with no thread, `POST /tasks/{task_id}/answer`.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field, SecretStr

from ea.api_common import ItemOut, Text, refuse
from ea.asks import Answer, ApprovalAsk, AskService, ChoiceAsk, SecretAsk
from ea.secret_api import SecretName
from ea.sessions import item_data
from ea.task_api import TaskOut, parse_time, task_out
from ea.tokens import AgentSession, TokenRegistry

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


class SecretBody(BaseModel):
    """What `ea ask secret` sends."""

    name: SecretName
    why: Text
    unlocks: Text
    help_url: str | None = None
    act: bool = False


AgentName = Annotated[str, Field(min_length=1, max_length=64)]


class AnswerBody(BaseModel):
    """The principal's answer: a decision, an option, something else, or a secret."""

    decision: Literal["approved", "declined", "connected"] | None = None
    edited_payload: str | None = None
    option_id: str | None = None
    something_else: Text | None = None
    value: SecretStr | None = Field(default=None, min_length=1)
    link: SecretName | None = None  # an existing vault secret to give the asker
    also_grant: list[AgentName] = Field(default_factory=list, max_length=50)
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

    @router.post("/secret", response_model=AskOut, status_code=201)
    async def secret(body: SecretBody, session: acting) -> AskOut:
        filed = asks.file_secret(
            session,
            SecretAsk(
                name=body.name,
                why=body.why,
                unlocks=body.unlocks,
                help_url=body.help_url,
                act=body.act,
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


def _checked(
    body: "AnswerBody",
    tokens: TokenRegistry,
    agents_root: Path,
    authorization: str | None,
) -> Answer:
    token = (authorization or "").removeprefix("Bearer ").strip()
    gives = body.value is not None or body.link is not None or body.also_grant
    if gives and token and tokens.lookup(token) is not None:
        raise refuse(
            403, "only the principal gives a secret: ask them to answer the card"
        )
    if body.decision == "connected" and token and tokens.lookup(token) is not None:
        raise refuse(
            403, "only the principal connects Google: ask them to answer the card"
        )
    if (
        body.decision is None
        and body.option_id is None
        and body.something_else is None
        and body.value is None
        and body.link is None
    ):
        raise refuse(
            422,
            "an answer is a decision, an option_id, something_else, a value or a link",
        )
    unknown = [a for a in body.also_grant if not (agents_root / a).is_dir()]
    if unknown:
        raise refuse(422, f"no agent {unknown[0]}: grant it to an agent's name")
    value = body.value.get_secret_value().strip() if body.value else None
    if body.value is not None and not value:
        raise refuse(422, "a secret's value can't be blank")
    return Answer(
        **body.model_dump(exclude={"value", "also_grant"}),
        value=value,
        also_grant=tuple(dict.fromkeys(body.also_grant)),
    )


def answer_router(
    asks: AskService, tokens: TokenRegistry, agents_root: Path
) -> APIRouter:
    """The principal's routes to answer an approval request, choice or secret request."""
    router = APIRouter()

    @router.post("/threads/{thread_id}/items/{item_id}/answer", response_model=ItemOut)
    async def answer(
        thread_id: str,
        item_id: str,
        body: AnswerBody,
        authorization: Annotated[str | None, Header()] = None,
    ) -> ItemOut:
        saved = asks.answer(
            thread_id, item_id, _checked(body, tokens, agents_root, authorization)
        )
        return ItemOut(**item_data(saved))

    @router.post("/tasks/{task_id}/answer", response_model=ItemOut)
    async def answer_held(
        task_id: str,
        body: AnswerBody,
        authorization: Annotated[str | None, Header()] = None,
    ) -> ItemOut:
        """Answer an ask that was filed with no thread, by its task."""
        saved = asks.answer_held(
            task_id, _checked(body, tokens, agents_root, authorization)
        )
        return ItemOut(**item_data(saved))

    return router
