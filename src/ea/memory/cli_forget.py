"""The `ea forget` verb: the principal's, at a terminal."""

from typing import Annotated

import typer

from ea.memory.cli_commitments import close_items_as_principal
from ea.memory.cli_common import STORE_OPTION, open_store, refusing
from ea.memory.errors import Unusable
from ea.memory.forget import forget


def forget_command(
    ref: Annotated[str, typer.Argument(help="An id (e1, r2) or an entity's name.")],
    store_option: str | None = STORE_OPTION,
) -> None:
    """Hard-delete a record or entity and its history (the principal only)."""
    with refusing():
        if store_option is None:
            raise Unusable("say whose Store: `ea forget <id> --store <agent>`")
        store, actor = open_store(write=True, store=store_option, principal_only=True)
        gone = forget(
            store,
            ref,
            actor,
            lambda items: close_items_as_principal(
                store_option, [f"r{item}" for item in items]
            ),
        )
    typer.echo(f"forgot {gone}")


def register(app: typer.Typer) -> None:
    """Add `forget` to the `ea` app."""
    app.command("forget")(forget_command)
