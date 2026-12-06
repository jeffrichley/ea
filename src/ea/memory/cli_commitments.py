"""The verbs' side of a principal-owed commitment's ledger item.

The Store write comes first; then the daemon (the ledger lives there) is told. When it
cannot be, the verb says so and names what is left undone, never a silent half-state.
`ea.commitment_tasks` is the daemon's side.
"""

from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import typer

from ea import exitcodes
from ea.agent_cli import TIMEOUT, base_url, call

AGENT_PATH = "/agent/commitments"


@contextmanager
def _left_undone(left: str) -> Iterator[None]:
    """On a refusal from the daemon, say what that left undone, and keep its exit code."""
    try:
        yield
    except typer.Exit as failed:
        typer.echo(f"the Store is written, but {left}", err=True)
        raise typer.Exit(failed.exit_code) from None


def file_item(ref: str, title: str, due: str, replaces: str | None) -> None:
    """Put the commitment on the principal's list (moving the item `replaces` had)."""
    left = (
        f"{ref} is not on the principal's list: "
        f"`ea task create '{title}' --assignee principal --due {due}` puts it there"
    )
    with _left_undone(left):
        call(
            "PUT",
            AGENT_PATH,
            body={"ref": ref, "title": title, "due": due, "replaces": replaces},
        )


def close_item(ref: str) -> None:
    """Take the commitment off the principal's list."""
    left = f"{ref} is still on the principal's list: `ea task cancel <its name>` removes it"
    with _left_undone(left):
        call("POST", f"{AGENT_PATH}/close", body={"ref": ref})


def close_items_as_principal(agent: str, refs: list[str]) -> None:
    """The principal's `ea forget`: take each commitment off the list, or exit 1.

    Called before the delete commits, so a daemon that cannot be told deletes nothing.
    """
    for ref in refs:
        try:
            response = httpx.post(
                f"{base_url().rstrip('/')}/memory/commitments/{agent}/close",
                json={"ref": ref},
                timeout=TIMEOUT,
            )
            response.raise_for_status()
        except (httpx.HTTPError, typer.Exit):
            typer.echo(
                f"nothing forgotten: the daemon did not answer, so {ref} stays on your list."
                " Run `ea start`, then forget again",
                err=True,
            )
            raise typer.Exit(exitcodes.FAILED) from None
