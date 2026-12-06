"""The daemon's mail routes: a credentialed call, run here, for an agent.

The pattern every credentialed verb follows: name the verb (tagged in
`ea.credentials.VERBS`), find the secret for the account, and let
`Credentials.use` hand the value to the provider call alone.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ea.api_common import refuse
from ea.credentials import Credentials, SecretRefusedError
from ea.features import Features
from ea.mail import MailProvider, ProviderError, account_secret
from ea.tokens import AgentSession
from ea.vault import VaultError


class MailMetaOut(BaseModel):
    """A message's metadata."""

    id: str
    sender: str
    subject: str
    date: str
    size: int


def mail_router(
    credentials: Credentials,
    provider: MailProvider,
    session_dependency: Callable[..., AgentSession],
    features: Features,
) -> APIRouter:
    """Routes for `ea mail`, run through `provider`; refused while mail is not on."""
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
        try:
            found = credentials.use(
                session.agent,
                account_secret(account),
                "mail search",
                lambda credential: provider.search(credential, query, limit),
            )
        except SecretRefusedError as error:
            raise refuse(403, str(error)) from error
        except VaultError as error:
            raise refuse(503, str(error)) from error
        except ProviderError as error:
            raise refuse(502, str(error)) from error
        return [
            MailMetaOut(
                id=m.id, sender=m.sender, subject=m.subject, date=m.date, size=m.size
            )
            for m in found
        ]

    return router
