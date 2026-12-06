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
    last_used: str | None = None
    stale: bool = False


class GrantBody(BaseModel):
    """An agent to grant a secret to."""

    agent: str


class UseOut(BaseModel):
    """One use of a secret, or one refusal; never a value."""

    agent: str
    secret: str
    verb: str
    tag: str
    at: str
    outcome: str


def require_agent_home(agents_root: Path, agent: str) -> None:
    """Answer 422 unless `agent` has a home."""
    if not (agents_root / agent).is_dir():
        raise refuse(422, f"no agent {agent}: `--for` names an agent's home")


def require_secret(credentials: Credentials, name: str) -> None:
    """Answer 404 unless `name` is a stored secret."""
    try:
        known = name in credentials.names()
    except VaultError as error:
        raise refuse(503, str(error)) from error
    if not known:
        raise refuse(404, f"no secret {name}")


def manage_routes(
    router: APIRouter,
    credentials: Credentials,
    agents_root: Path,
    require_principal: Callable[[str | None, str], None],
) -> None:
    """The principal's routes to change grants, read the usage log and list agents."""

    @router.get("/secrets/agents", response_model=list[str])
    def secret_agents(
        authorization: Annotated[str | None, Header()] = None,
    ) -> list[str]:
        require_principal(authorization, "sees the agents a secret can be granted to")
        return sorted(p.name for p in agents_root.iterdir() if p.is_dir())

    @router.get("/secrets/uses", response_model=list[UseOut])
    def secret_uses(
        agent: str | None = None,
        secret: str | None = None,
        authorization: Annotated[str | None, Header()] = None,
    ) -> list[dict[str, str]]:
        require_principal(authorization, "reads the usage log")
        return credentials.uses(agent, secret)

    @router.post("/secrets/{name}/grants", status_code=204)
    def grant_secret(
        name: str,
        body: GrantBody,
        authorization: Annotated[str | None, Header()] = None,
    ) -> None:
        require_principal(authorization, "grants a secret")
        require_secret(credentials, name)
        require_agent_home(agents_root, body.agent)
        credentials.grant(name, body.agent)

    @router.delete("/secrets/{name}/grants/{agent}", status_code=204)
    def revoke_secret(
        name: str,
        agent: str,
        authorization: Annotated[str | None, Header()] = None,
    ) -> None:
        require_principal(authorization, "takes a grant away")
        require_secret(credentials, name)
        credentials.revoke(name, agent)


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
            idle = credentials.idle()
        except VaultError as error:
            raise refuse(503, str(error)) from error
        return [
            SecretOut(
                name=name,
                agents=[a for a in agents if only is None or a == only],
                last_used=idle[name][0] if only is None else None,
                stale=idle[name][1] if only is None else False,
            )
            for name, agents in granted.items()
        ]

    def require_principal(authorization: str | None, doing: str) -> None:
        token = (authorization or "").removeprefix("Bearer ").strip()
        if token and tokens.lookup(token) is not None:
            raise refuse(403, f"only the principal {doing}")

    @router.get("/secrets", response_model=list[SecretOut])
    def list_secrets() -> list[SecretOut]:
        return listed()

    @router.post("/secrets", response_model=SetResult)
    def set_secret(
        body: SetSecret, authorization: Annotated[str | None, Header()] = None
    ) -> SetResult:
        require_principal(
            authorization,
            "adds secrets: ask them to run `ea secret set <name> --for <agent>`",
        )
        for agent in body.agents:
            require_agent_home(agents_root, agent)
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
        require_principal(
            authorization, "recovers the vault: ask them to run `ea secret recover`"
        )
        try:
            credentials.recover(body.recovery_key.get_secret_value())
        except VaultError as error:
            raise refuse(403, str(error)) from error

    manage_routes(router, credentials, agents_root, require_principal)

    @router.get("/agent/secrets", response_model=list[SecretOut])
    def agent_secrets(
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> list[SecretOut]:
        return listed(only=session.agent)

    return router
