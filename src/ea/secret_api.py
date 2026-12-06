"""The daemon's routes for secrets: the principal sets and lists, an agent lists names.

`POST /secrets` is the principal's: a call carrying a live agent token is refused, and
no route returns a value. An agent's `GET /agent/secrets` shows every name and, of the
grants, only its own.
"""

import re
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, SecretStr, StringConstraints

from ea.api_common import refuse
from ea.credentials import Credentials
from ea.tokens import AgentSession, TokenRegistry
from ea.vault import VaultError

# Anchored: pydantic searches a pattern, so an unanchored one accepts "Not A Name".
NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")

SecretName = Annotated[str, StringConstraints(pattern=NAME.pattern, max_length=64)]


class SetSecret(BaseModel):
    """A secret to store, and the agents it is granted to (none by default)."""

    name: SecretName
    value: SecretStr
    agents: list[str]


class SetResult(BaseModel):
    """What setting a secret returns: a recovery key, only when it made the vault."""

    recovery_key: str | None


class Recover(BaseModel):
    """The recovery key to open a copied vault with."""

    recovery_key: SecretStr


class SecretOut(BaseModel):
    """A secret's name and the agents it is granted to; never its value."""

    name: str
    agents: list[str]


def secret_router(  # noqa: C901 -- wiring: one route per endpoint
    credentials: Credentials,
    tokens: TokenRegistry,
    session_dependency: Callable[..., AgentSession],
    agents_root: Path,
) -> APIRouter:
    """Routes for secrets, over `credentials`."""
    router = APIRouter()

    def listed(only: str | None = None) -> list[SecretOut]:
        try:
            granted = credentials.grants()
        except VaultError as error:
            raise refuse(503, str(error)) from error
        return [
            SecretOut(
                name=name,
                agents=[a for a in agents if only is None or a == only],
            )
            for name, agents in granted.items()
        ]

    @router.get("/secrets", response_model=list[SecretOut])
    def list_secrets() -> list[SecretOut]:
        return listed()

    def principal_only(authorization: str | None, ask: str) -> None:
        token = (authorization or "").removeprefix("Bearer ").strip()
        if token and tokens.lookup(token) is not None:
            raise refuse(403, f"only the principal does this: ask them to run `{ask}`")

    @router.get("/secrets/agents", response_model=list[str])
    def secret_agents(
        authorization: Annotated[str | None, Header()] = None,
    ) -> list[str]:
        principal_only(authorization, "ea secret list")
        return sorted(p.name for p in agents_root.iterdir() if p.is_dir())

    @router.post("/secrets", response_model=SetResult)
    def set_secret(
        body: SetSecret, authorization: Annotated[str | None, Header()] = None
    ) -> SetResult:
        principal_only(authorization, "ea secret set <name> --for <agent>")
        unknown = [a for a in body.agents if not (agents_root / a).is_dir()]
        if unknown:
            raise refuse(422, f"no agent {unknown[0]}: `--for` names an agent's home")
        try:
            recovery_key = credentials.set_secret(
                body.name, body.value.get_secret_value(), body.agents
            )
        except VaultError as error:
            raise refuse(503, str(error)) from error
        return SetResult(recovery_key=recovery_key)

    @router.post("/secrets/recover", status_code=204)
    def recover(
        body: Recover, authorization: Annotated[str | None, Header()] = None
    ) -> None:
        principal_only(authorization, "ea secret recover")
        try:
            credentials.recover(body.recovery_key.get_secret_value())
        except VaultError as error:
            raise refuse(403, str(error)) from error

    @router.get("/agent/secrets", response_model=list[SecretOut])
    def agent_secrets(
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> list[SecretOut]:
        return listed(only=session.agent)

    return router
