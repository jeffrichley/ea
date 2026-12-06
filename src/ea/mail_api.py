"""The daemon's mail routes: a credentialed call, run here, for an agent.

The pattern every credentialed verb follows: name the verb (tagged in
`ea.credentials.VERBS`), find the secret for the account, and let
`Credentials.use` hand the value to the provider call alone.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ea.credentials import Credentials
from ea.features import Features
from ea.mail import MailMeta, MailProvider
from ea.mail_routing import MailRouting
from ea.provider_api import REFUSALS, refusal, safe_name, save_file, task_folder
from ea.tokens import AgentSession
from ea.untrusted import mark, wrap_untrusted


class MailMetaOut(BaseModel):
    """A message's metadata."""

    id: str
    sender: str
    subject: str
    date: str
    size: int


def _meta_out(m: MailMeta, account: str) -> MailMetaOut:
    """`m` as the API shows it: the sender and subject are outside text, marked."""
    source = f"mail {account} {m.id}"
    return MailMetaOut(
        id=m.id,
        sender=mark(m.sender, source),
        subject=mark(m.subject, source),
        date=m.date,
        size=m.size,
    )


class MailAttachmentOut(BaseModel):
    """A file that came with a message: untrusted, from `source`."""

    name: str
    size: int
    source: str
    untrusted: bool = True
    path: str | None = None  # where it was saved, once asked for


class MailReadOut(BaseModel):
    """A message read: metadata always, the wrapped body only when asked for."""

    meta: MailMetaOut
    attachments: list[MailAttachmentOut]
    body: str | None = None
    next_offset: int | None = None


class MailDraftIn(BaseModel):
    """A new message to draft or send."""

    account: str
    to: str
    subject: str
    text: str


class MailReplyIn(BaseModel):
    """A reply to message `message_id`."""

    account: str
    message_id: str
    text: str


class MailLabelIn(BaseModel):
    """`label` for message `message_id`."""

    account: str
    message_id: str
    label: str


class MailIdOut(BaseModel):
    """The id of what was made: a draft, a sent message, a reply."""

    id: str


def _write_routes(
    router: APIRouter,
    run: Callable[..., Any],
    session_dependency: Callable[..., AgentSession],
) -> None:
    """The routes that make something: draft, send, reply, label."""

    @router.post("/draft", response_model=MailIdOut)
    def draft(
        body: MailDraftIn,
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> MailIdOut:
        made = run(
            session,
            body.account,
            "mail draft",
            lambda provider, credential: provider.draft(
                credential, body.to, body.subject, body.text
            ),
        )
        return MailIdOut(id=made)

    @router.post("/send", response_model=MailIdOut)
    def send(
        body: MailDraftIn,
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> MailIdOut:
        sent = run(
            session,
            body.account,
            "mail send",
            lambda provider, credential: provider.send(
                credential, body.to, body.subject, body.text
            ),
        )
        return MailIdOut(id=sent)

    @router.post("/reply", response_model=MailIdOut)
    def reply(
        body: MailReplyIn,
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> MailIdOut:
        sent = run(
            session,
            body.account,
            "mail reply",
            lambda provider, credential: provider.reply(
                credential, body.message_id, body.text
            ),
        )
        return MailIdOut(id=sent)

    @router.post("/label", status_code=204)
    def label(
        body: MailLabelIn,
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> None:
        run(
            session,
            body.account,
            "mail label",
            lambda provider, credential: provider.label(
                credential, body.message_id, body.label
            ),
        )


def mail_router(
    credentials: Credentials,
    routing: MailRouting,
    session_dependency: Callable[..., AgentSession],
    agents_root: Path,
    features: Features,
) -> APIRouter:
    """Routes for `ea mail`, each account run through the provider `routing` picks; attachments save under `agents_root`; refused while mail is not on."""
    router = APIRouter(
        prefix="/agent/mail", dependencies=[Depends(features.gate("mail"))]
    )

    @router.get("/search", response_model=list[MailMetaOut])
    def search(
        account: str,
        session: Annotated[AgentSession, Depends(session_dependency)],
        query: str = "",
        limit: int = 20,
    ) -> list[MailMetaOut]:
        found = run(
            session,
            account,
            "mail search",
            lambda provider, credential: provider.search(credential, query, limit),
        )
        return [_meta_out(m, account) for m in found]

    @router.get("/read", response_model=MailReadOut)
    def read(  # noqa: PLR0913, PLR0917 -- query parameters of one route
        account: str,
        message_id: str,
        session: Annotated[AgentSession, Depends(session_dependency)],
        body: bool = False,
        offset: int = 0,
        save_attachments: bool = False,
    ) -> MailReadOut:
        message = run(
            session,
            account,
            "mail read",
            lambda provider, credential: provider.read(credential, message_id),
        )
        source = f"mail {account} {message_id}"
        saved: dict[int, Path] = {}
        if save_attachments:
            folder = task_folder(agents_root, session)
            saved = {
                i: save_file(folder, a.name, a.data)
                for i, a in enumerate(message.attachments)
            }
        out = MailReadOut(
            meta=_meta_out(message.meta, account),
            attachments=[
                MailAttachmentOut(
                    name=safe_name(a.name),
                    size=len(a.data),
                    source=f"{source} attachment",
                    path=str(saved[i]) if i in saved else None,
                )
                for i, a in enumerate(message.attachments)
            ],
        )
        if body:
            wrapped = wrap_untrusted(
                message.text,
                source,
                offset=max(0, offset),
                more=lambda at: (
                    f"ea mail read {message_id} --account {account} --body --offset {at}"
                ),
            )
            out.body = wrapped.text
            out.next_offset = wrapped.next_offset
        return out

    def run[T](
        session: AgentSession,
        account: str,
        verb: str,
        call: Callable[[MailProvider, str], T],
    ) -> T:
        """`call` with the account's provider and credential, refusals mapped to their answers."""
        provider, secret = routing.pick(account, verb)
        try:
            return credentials.use(
                session.agent,
                secret,
                verb,
                lambda credential: call(provider, credential),
            )
        except REFUSALS as error:
            raise refusal(error) from error

    _write_routes(router, run, session_dependency)

    return router
