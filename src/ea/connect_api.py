"""The daemon's routes for connecting Google: the principal's, never an agent's.

A call carrying a live agent token is refused with 403. The OAuth client's secret goes
in, and no route returns a token or a client secret: only each account's standing.
"""

from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, SecretStr

from ea.api_common import refuse
from ea.google import (
    AccountStatus,
    Google,
    GoogleError,
    TokenStanding,
    client_steps,
)
from ea.secret_api import SetResult
from ea.tokens import TokenRegistry
from ea.vault import VaultError


class ClientIn(BaseModel):
    """The principal's OAuth client."""

    client_id: str
    client_secret: SecretStr


class BeginIn(BaseModel):
    """One consent to start: for whom, how far, and where Google sends the code."""

    account: str
    access: Literal["read", "act"]
    redirect_uri: str
    agents: list[str] = []


class BeginOut(BaseModel):
    """Where to send the principal, and the state that comes back with the code."""

    url: str
    state: str


class FinishIn(BaseModel):
    """The consent's code, with the state `begin` gave."""

    state: str
    code: str


class CheckIn(BaseModel):
    """Check one account, or every one when `account` is None."""

    account: str | None = None


class StandingOut(BaseModel):
    """A token's standing; never its value."""

    access: str
    state: str
    at: str
    detail: str | None


class AccountOut(BaseModel):
    """An account's connection."""

    account: str
    email: str | None
    read: StandingOut | None
    act: StandingOut | None


class ClientStepOut(BaseModel):
    """One step of making the OAuth client: a title and the lines to follow."""

    title: str
    lines: list[str]


class ConnectionsOut(BaseModel):
    """Whether the OAuth client is set, how to make one, and each connected account."""

    client: bool
    client_steps: list[ClientStepOut]
    accounts: list[AccountOut]


def _standing(s: TokenStanding | None) -> StandingOut | None:
    return (
        None
        if s is None
        else StandingOut(access=s.access, state=s.state, at=s.at, detail=s.detail)
    )


def _account(a: AccountStatus) -> AccountOut:
    return AccountOut(
        account=a.account, email=a.email, read=_standing(a.read), act=_standing(a.act)
    )


def connect_router(  # noqa: C901 -- one route per endpoint
    google: Google, tokens: TokenRegistry, agents_root: Path
) -> APIRouter:
    """Routes for `ea connect`."""
    router = APIRouter(prefix="/connect/google")

    def principal_only(authorization: str | None) -> None:
        token = (authorization or "").removeprefix("Bearer ").strip()
        if token and tokens.lookup(token) is not None:
            raise refuse(
                403,
                "only the principal connects Google: ask them to run `ea connect google`",
            )

    Auth = Annotated[str | None, Header()]  # noqa: N806 -- a type alias

    @router.get("", response_model=ConnectionsOut)
    def connections(authorization: Auth = None) -> ConnectionsOut:
        principal_only(authorization)
        try:
            return ConnectionsOut(
                client=google.has_client(),
                client_steps=[
                    ClientStepOut(title=t, lines=lines) for t, lines in client_steps()
                ],
                accounts=[_account(a) for a in google.status()],
            )
        except VaultError as error:
            raise refuse(503, str(error)) from error

    @router.put("/client", response_model=SetResult)
    def set_client(body: ClientIn, authorization: Auth = None) -> SetResult:
        principal_only(authorization)
        try:
            key = google.set_client(
                body.client_id, body.client_secret.get_secret_value()
            )
            return SetResult(recovery_key=key)
        except VaultError as error:
            raise refuse(503, str(error)) from error

    @router.post("/begin", response_model=BeginOut)
    def begin(body: BeginIn, authorization: Auth = None) -> BeginOut:
        principal_only(authorization)
        unknown = [a for a in body.agents if not (agents_root / a).is_dir()]
        if unknown:
            raise refuse(422, f"no agent {unknown[0]}: name an agent's home")
        try:
            begun = google.begin(
                body.account, body.access, body.redirect_uri, body.agents
            )
        except GoogleError as error:
            raise refuse(422, str(error)) from error
        except VaultError as error:
            raise refuse(503, str(error)) from error
        return BeginOut(url=begun.url, state=begun.state)

    @router.post("/finish", response_model=AccountOut)
    def finish(body: FinishIn, authorization: Auth = None) -> AccountOut:
        principal_only(authorization)
        try:
            return _account(google.finish(body.state, body.code))
        except GoogleError as error:
            raise refuse(502, str(error)) from error
        except VaultError as error:
            raise refuse(503, str(error)) from error

    @router.post("/check", response_model=list[AccountOut])
    def check(body: CheckIn, authorization: Auth = None) -> list[AccountOut]:
        principal_only(authorization)
        try:
            return [_account(a) for a in google.check(body.account)]
        except GoogleError as error:
            raise refuse(422, str(error)) from error
        except VaultError as error:
            raise refuse(503, str(error)) from error

    return router
