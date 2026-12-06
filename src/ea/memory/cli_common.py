"""What every memory verb shares: the `--store` option and `open_store`.

`open_store` decides who is calling and which file a verb acts on.

`open_store` is the single seam for identity and access. The tracer's rules: a verb acts
only inside a session (its token names the agent, which the daemon verifies via
`/agent/whoami`) and only on that agent's own file. Reading another agent's Store
(`--store`, the Assistant only, read-only) and the principal's token-less access are
decided here; no verb resolves a file any other way.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import typer

from ea.agent_cli import call, refuse_exit
from ea.home import EaHome
from ea.ledger import ASSISTANT, PRINCIPAL
from ea.memory.errors import MemoryRefusal, NotAllowed, UnknownThing, Unusable
from ea.memory.language import adopt_language
from ea.memory.store import MemoryStore

STORE_OPTION = typer.Option(
    None,
    "--store",
    help="Read another agent's Store (the Assistant only, read-only).",
)


def acting_agent() -> str:
    """The agent this process runs as: the daemon names it from the session token."""
    return str(call("GET", "/agent/whoami")["agent"])


def _clock() -> datetime:
    # The one place the real clock is wired in for the CLI.
    return datetime.now(UTC)  # noqa: TID251 -- the real clock, wired in once


def _store_file(agent: str) -> Path:
    if not agent or Path(agent).name != agent or agent.startswith("."):
        raise Unusable(f"'{agent}' is not an agent's name: `--store` takes one")
    return EaHome.from_env().store_path(agent)


def _opened(agent: str, *, read_only: bool) -> MemoryStore:
    """`agent`'s Store with its settings.

    A writable one is re-stemmed if the language setting changed; a read-only one is
    read in the language it holds.
    """
    store = MemoryStore.open(_store_file(agent), _clock, read_only=read_only)
    store.settings = EaHome.from_env().memory_settings(agent)
    if not read_only:
        adopt_language(store, store.settings.language)
    return store


def open_store(
    *, write: bool, store: str | None = None, principal_only: bool = False
) -> tuple[MemoryStore, str]:
    """Open the Store this verb acts on, and name who is acting.

    `write` is whether the verb changes the Store; `store` is the `--store` option, an
    agent whose Store to act on instead of one's own. `principal_only` marks the one
    write that may name another's Store (`ea forget`) and only for the principal.

    Who is calling: a session token names an agent (the daemon verifies it). No token
    is the principal at a terminal, who has no Store of their own and so must name one
    with `--store`; the principal reads any Store and, for `principal_only` verbs,
    writes it. An agent reads only its own Store; the Assistant may also read another's
    (read-only). Nobody else's Store is opened any other way.
    """
    if not os.environ.get("EA_TOKEN"):
        return _open_as_principal(
            write=write, store=store, principal_only=principal_only
        )
    if principal_only:
        raise NotAllowed("only the principal can do this: ask with `ea ask approval`")
    actor = acting_agent()
    if store is None or store == actor:
        return _opened(actor, read_only=False), actor
    if write:
        raise NotAllowed(
            "a verb that writes acts only on your own Store: drop `--store`"
        )
    if actor != ASSISTANT:
        raise NotAllowed(
            "another agent's Store is not yours to read: ask its agent with "
            f"`ea task create --kind question --assignee {store} <question>`"
        )
    return _opened(store, read_only=True), actor


def require_principal() -> None:
    """Refuse a session: this verb takes a file path, which only the principal may name."""
    if os.environ.get("EA_TOKEN"):
        raise NotAllowed("only the principal can do this: ask with `ea ask approval`")


def _open_as_principal(
    *, write: bool, store: str | None, principal_only: bool
) -> tuple[MemoryStore, str]:
    if store is None:
        raise NotAllowed(
            "no session token: `ea` memory verbs act inside an agent's session, "
            "or at a terminal with `--store <agent>`"
        )
    if write and not principal_only:
        raise NotAllowed(
            "a verb that writes acts only on your own Store: drop `--store`"
        )
    if not _store_file(store).exists():
        raise UnknownThing(f"{store} has no Store")
    return _opened(store, read_only=not write), PRINCIPAL


@contextmanager
def refusing() -> Iterator[None]:
    """Turn a `MemoryRefusal` raised inside into its one line and exit code."""
    try:
        yield
    except MemoryRefusal as refusal:
        refuse_exit(refusal.message, refusal.code)
