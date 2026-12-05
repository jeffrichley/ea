"""What every memory verb shares: the `--store` option and `open_store`.

`open_store` decides who is calling and which file a verb acts on.

`open_store` is the single seam for identity and access. The tracer's rules: a verb acts
only inside a session (its token names the agent, which the daemon verifies via
`/agent/whoami`) and only on that agent's own file. Reading another agent's Store
(`--store`, the Assistant only, read-only) and the principal's token-less access are
this function's to extend; no verb resolves a file any other way.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import typer

from ea.agent_cli import call, refuse_exit
from ea.home import EaHome
from ea.memory.errors import MemoryRefusal, NotAllowed
from ea.memory.store import MemoryStore

STORE_OPTION = typer.Option(
    None,
    "--store",
    help="Read another agent's Store (the Assistant only, read-only).",
)


def acting_agent() -> str:
    """The agent this process runs as: the daemon names it from the session token."""
    if not os.environ.get("EA_TOKEN"):
        raise NotAllowed(
            "no session token: `ea` memory verbs act only inside an agent's session"
        )
    return str(call("GET", "/agent/whoami")["agent"])


def open_store(*, write: bool, store: str | None = None) -> tuple[MemoryStore, str]:
    """Open the Store this verb acts on, and name who is acting.

    `write` is whether the verb changes the Store; `store` is the `--store` option, an
    agent whose Store to read instead of one's own.
    """
    actor = acting_agent()
    if store is not None:
        raise NotAllowed(
            "reading another agent's Store is not open: ask its agent with `ea ask`"
            if not write
            else "a verb that writes acts only on your own Store: drop `--store`"
        )
    # The one place the real clock is wired in for the CLI.
    clock = lambda: datetime.now(UTC)  # noqa: E731, TID251 -- the real clock, wired in once
    return MemoryStore.open(EaHome.from_env().store_path(actor), clock), actor


@contextmanager
def refusing() -> Iterator[None]:
    """Turn a `MemoryRefusal` raised inside into its one line and exit code."""
    try:
        yield
    except MemoryRefusal as refusal:
        refuse_exit(refusal.message, refusal.code)
