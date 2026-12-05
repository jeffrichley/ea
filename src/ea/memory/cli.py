"""The memory verbs, flat on `ea` (`ea add`, `ea write`, `ea show`, ...).

`register` is where they join the CLI: `ea.cli` calls it once. A later ticket adds its
verbs in its own `cli_<concern>.py` module and one line to `register`; hook commands
(`ea hook <name>`) are added to `ea.agent_cli.hook_app` from their own module, imported
here so the decorators run.
"""

import json
from typing import Annotated

import typer

from ea.memory.cli_common import STORE_OPTION, open_store, refusing
from ea.memory.cli_find import register as register_find
from ea.memory.cli_forget import register as register_forget
from ea.memory.show import render, show
from ea.memory.write import add_entity, write_record


def add(
    kind: Annotated[
        str, typer.Argument(help="person, organization, place, project or document.")
    ],
    name: Annotated[str, typer.Argument(help="What it is called.")],
    gist: Annotated[
        str | None, typer.Option(help="One line, at most 140 characters.")
    ] = None,
    source: Annotated[str | None, typer.Option(help="Where this came from.")] = None,
    path: Annotated[str | None, typer.Option(help="Where a document lives.")] = None,
) -> None:
    """Add an entity, a thing you track, to your Store."""
    with refusing():
        store, actor = open_store(write=True)
        entity = add_entity(
            store,
            kind=kind,
            name=name,
            gist=gist,
            source=source,
            actor=actor,
            path=path,
        )
    typer.echo(f"{entity.ref} {entity.kind}: {entity.name}")


def write(
    kind: Annotated[
        str, typer.Argument(help="fact, commitment, note, journal entry or event.")
    ],
    title: Annotated[str | None, typer.Option(help="At most 80 characters.")] = None,
    about: Annotated[
        list[str] | None, typer.Option(help="An entity it is about; repeat for more.")
    ] = None,
    source: Annotated[str | None, typer.Option(help="Where this came from.")] = None,
    body: Annotated[
        str, typer.Option(help="The detail, if the title is not enough.")
    ] = "",
) -> None:
    """Write a record about entities that exist; `ea add` makes a missing one first."""
    with refusing():
        store, actor = open_store(write=True)
        record_id = write_record(
            store,
            kind=kind,
            title=title,
            about=about or [],
            source=source,
            actor=actor,
            body=body,
        )
    typer.echo(f"r{record_id} {kind}: {title}")


def show_command(
    ref: Annotated[str, typer.Argument(help="An id (e1, r2) or an entity's name.")],
    as_json: Annotated[bool, typer.Option("--json", help="Print JSON.")] = False,
    store_option: str | None = STORE_OPTION,
) -> None:
    """Show one entity or record in full: source, links, age since last confirmed."""
    with refusing():
        store, _actor = open_store(write=False, store=store_option)
        view = show(store, ref)
    typer.echo(json.dumps(view) if as_json else render(view))


def register(app: typer.Typer) -> None:
    """Add the memory verbs to the `ea` app."""
    app.command("add")(add)
    app.command("write")(write)
    app.command("show")(show_command)
    register_find(app)
    register_forget(app)
