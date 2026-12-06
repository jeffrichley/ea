"""`ea kind list` and `ea kind create`."""

import json
from typing import Annotated

import typer

from ea.memory.cli_common import STORE_OPTION, open_store, refusing
from ea.memory.kinds import create_kind, list_kinds

kind_app = typer.Typer(help="The kinds of entity and record your Store holds.")


@kind_app.command("list")
def list_command(
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
    store_option: str | None = STORE_OPTION,
) -> None:
    """List every kind with its description and fields."""
    with refusing():
        store, _actor = open_store(write=False, store=store_option)
        kinds = list_kinds(store)
    if as_json:
        typer.echo(json.dumps(kinds))
        return
    for kind in kinds:
        fields = ", ".join(kind["fields"])  # type: ignore[arg-type]  # list_kinds is dict[str, object]; "fields" is a list[str]
        typer.echo(
            f"{kind['name']} ({kind['applies_to']}): {kind['description']}"
            + (f" [{fields}]" if fields else "")
        )


@kind_app.command("create")
def create_command(  # noqa: PLR0913, PLR0917 -- the verb's own flags
    name: Annotated[str, typer.Argument(help="The kind's name, e.g. bill.")],
    applies_to: Annotated[
        str, typer.Option("--applies-to", help="entity or record.")
    ] = "record",
    description: Annotated[
        str | None, typer.Option(help="One line saying what it holds.")
    ] = None,
    field: Annotated[
        list[str] | None, typer.Option(help="A field it carries; repeat for more.")
    ] = None,
    override: Annotated[
        bool, typer.Option("--override", help="Create it despite a similar kind.")
    ] = False,
    reason: Annotated[
        str | None,
        typer.Option(help="Why overriding is right; needed with --override."),
    ] = None,
) -> None:
    """Add a kind when your area needs one; refused when close to an existing one."""
    with refusing():
        store, actor = open_store(write=True)
        created = create_kind(
            store,
            name=name,
            applies_to=applies_to,
            description=description,
            fields=field or [],
            actor=actor,
            override=override,
            reason=reason,
        )
    typer.echo(f"kind {created}")


MAY = ["kind list|create"]


def register(app: typer.Typer) -> None:
    """Add `kind` to the `ea` app."""
    app.add_typer(kind_app, name="kind")
