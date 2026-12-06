"""`ea link`, `ea unlink`, `ea alias add|strict|rm` and `ea pin`."""

from typing import Annotated

import typer

from ea.memory.cli_common import open_store, refusing
from ea.memory.links import (
    add_alias,
    link,
    make_alias_strict,
    remove_alias,
    set_pin,
    unlink,
)

alias_app = typer.Typer(help="Give an entity other names.", no_args_is_help=True)

Source = Annotated[str, typer.Argument(help="An entity or record: id or name.")]
LinkType = Annotated[str, typer.Argument(help="What relates them, e.g. 'works at'.")]
Target = Annotated[str, typer.Argument(help="The entity or record it points to.")]
Entity = Annotated[str, typer.Argument(help="An entity's id (e1) or name.")]
Alias = Annotated[str, typer.Argument(help="The other name.")]


def link_command(source: Source, link_type: LinkType, target: Target) -> None:
    """Relate two things with a typed edge; `ea show` lists it at both ends."""
    with refusing():
        store, actor = open_store(write=True)
        link(store, source=source, link_type=link_type, target=target, actor=actor)
    typer.echo(f"{source} {link_type} {target}")


def unlink_command(source: Source, link_type: LinkType, target: Target) -> None:
    """Remove a typed edge."""
    with refusing():
        store, actor = open_store(write=True)
        unlink(store, source=source, link_type=link_type, target=target, actor=actor)
    typer.echo(f"unlinked {source} {link_type} {target}")


@alias_app.command("add")
def alias_add(entity: Entity, alias: Alias) -> None:
    """Add an alias; a bare one another entity has warns and suggests a qualified one."""
    with refusing():
        store, actor = open_store(write=True)
        warning = add_alias(store, ref=entity, alias=alias, actor=actor)
    typer.echo(f"{entity} also called {alias}")
    if warning:
        typer.echo(warning, err=True)


@alias_app.command("strict")
def alias_strict(
    entity: Entity,
    alias: Alias,
    reason: Annotated[
        str | None, typer.Option(help="Why it must match only within a longer name.")
    ] = None,
) -> None:
    """Make an alias match only within a longer name; the change is logged."""
    with refusing():
        store, actor = open_store(write=True)
        make_alias_strict(store, ref=entity, alias=alias, reason=reason, actor=actor)
    typer.echo(f"{entity} alias {alias} is strict")


@alias_app.command("rm")
def alias_rm(entity: Entity, alias: Alias) -> None:
    """Remove an alias."""
    with refusing():
        store, actor = open_store(write=True)
        remove_alias(store, ref=entity, alias=alias, actor=actor)
    typer.echo(f"{entity} no longer called {alias}")


def pin_command(
    entity: Entity,
    off: Annotated[bool, typer.Option("--off", help="Unpin it.")] = False,
) -> None:
    """Keep an entity at the top of your index."""
    with refusing():
        store, actor = open_store(write=True)
        set_pin(store, ref=entity, pinned=not off, actor=actor)
    typer.echo(f"{entity} {'unpinned' if off else 'pinned'}")


MAY = ["link|unlink|alias add|strict|rm|pin"]


def register(app: typer.Typer) -> None:
    """Add these verbs to the `ea` app."""
    app.command("link")(link_command)
    app.command("unlink")(unlink_command)
    app.add_typer(alias_app, name="alias")
    app.command("pin")(pin_command)
