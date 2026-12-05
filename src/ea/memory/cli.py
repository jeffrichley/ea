"""The memory verbs, flat on `ea` (`ea add`, `ea write`, `ea show`, ...).

`register` is where they join the CLI: `ea.cli` calls it once. A later ticket adds its
verbs in its own `cli_<concern>.py` module and one line to `register`; hook commands
(`ea hook <name>`) are added to `ea.agent_cli.hook_app` from their own module, imported
here so the decorators run.
"""

import json
from typing import Annotated

import typer

from ea.memory import cli_links
from ea.memory.cli_commitments import close_item, file_item
from ea.memory.cli_common import STORE_OPTION, open_store, refusing
from ea.memory.cli_eval import register as register_eval
from ea.memory.cli_find import register as register_find
from ea.memory.cli_forget import register as register_forget
from ea.memory.cli_hygiene import register as register_hygiene
from ea.memory.cli_index import register as register_index
from ea.memory.cli_kinds import kind_app
from ea.memory.due import principal_item
from ea.memory.lifecycle import confirm, end_record
from ea.memory.show import render, show
from ea.memory.write import add_entity, record_id, write_record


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


def write(  # noqa: PLR0913, PLR0917 -- the verb's own flags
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
    supersedes: Annotated[
        str | None, typer.Option(help="The record (r12) this one replaces.")
    ] = None,
    new: Annotated[
        bool, typer.Option("--new", help="Write anyway: not like the records listed.")
    ] = False,
    due: Annotated[
        str | None, typer.Option(help="A commitment's due date, YYYY-MM-DD.")
    ] = None,
    owed_by: Annotated[
        str | None,
        typer.Option(
            help="`principal`: the principal owes this commitment; with --due it"
            " goes on their list and ends when they finish it."
        ),
    ] = None,
) -> None:
    """Write a record about entities that exist; `ea add` makes a missing one first."""
    with refusing():
        store, actor = open_store(write=True)
        new_id = write_record(
            store,
            kind=kind,
            title=title,
            about=about or [],
            source=source,
            actor=actor,
            body=body,
            supersedes=supersedes,
            new=new,
            due=due,
            owed_by=owed_by,
        )
        item = principal_item(store, new_id)
        old_id = record_id(store, supersedes) if supersedes else None
        replaced = old_id if old_id and principal_item(store, old_id) else None
    typer.echo(f"r{new_id} {kind}: {title}")
    if item:
        file_item(f"r{new_id}", item[0], item[1], f"r{replaced}" if replaced else None)
    elif replaced:
        close_item(f"r{replaced}")


def confirm_command(
    ref: Annotated[str, typer.Argument(help="A record (r12) or entity (e3) id.")],
    source: Annotated[
        str | None, typer.Option(help="What says it is still true.")
    ] = None,
) -> None:
    """Mark a record still true: its age since last confirmed starts again."""
    with refusing():
        store, actor = open_store(write=True)
        confirm(store, ref, source=source, actor=actor)
    typer.echo(f"{ref} confirmed")


def end_command(
    ref: Annotated[str, typer.Argument(help="A record id (r12).")],
    reason: Annotated[
        str | None, typer.Option(help="Why it is no longer true.")
    ] = None,
    on: Annotated[
        str | None, typer.Option(help="The date it ended (YYYY-MM-DD); default now.")
    ] = None,
) -> None:
    """End a record: it leaves current views but stays in history."""
    with refusing():
        store, actor = open_store(write=True)
        item = principal_item(store, record_id(store, ref))
        end_record(store, ref, reason=reason, on=on, actor=actor)
    typer.echo(f"{ref} ended")
    if item:
        close_item(ref)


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
    app.command("confirm")(confirm_command)
    app.command("end")(end_command)
    cli_links.register(app)
    register_find(app)
    app.add_typer(kind_app, name="kind")
    register_forget(app)
    register_index(app)
    register_hygiene(app)
    register_eval(app)
