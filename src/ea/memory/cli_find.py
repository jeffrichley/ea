"""The `ea find` and `ea timeline` verbs."""

import json
from typing import Annotated

import typer

from ea.memory.cli_common import STORE_OPTION, open_store, refusing
from ea.memory.cli_recall import report_find
from ea.memory.find import (
    TIMELINE_DEFAULT,
    find,
    render_hits,
    render_timeline,
    timeline,
)

JSON_OPTION = typer.Option("--json", help="Print JSON.")
HISTORY_OPTION = typer.Option("--history", help="Include superseded and ended records.")


def find_command(
    query: Annotated[list[str], typer.Argument(help="Words to look for.")],
    as_json: Annotated[bool, JSON_OPTION] = False,
    history: Annotated[bool, HISTORY_OPTION] = False,
    store_option: str | None = STORE_OPTION,
) -> None:
    """Search names, gists, titles and bodies: up to 10 ranked hits, then `ea show`."""
    with refusing():
        store, actor = open_store(write=False, store=store_option)
        hits = find(store, " ".join(query), history=history)
    if store_option in (None, actor):
        report_find(" ".join(query))  # a miss of this turn's recall, if there was one
    typer.echo(json.dumps(hits) if as_json else render_hits(hits))


def timeline_command(  # noqa: PLR0913, PLR0917 -- the filters are the verb's flags
    about: Annotated[
        str | None, typer.Option(help="Only records about this entity.")
    ] = None,
    since: Annotated[
        str | None, typer.Option(help="From this date, YYYY-MM-DD.")
    ] = None,
    until: Annotated[str | None, typer.Option(help="To this date, YYYY-MM-DD.")] = None,
    limit: Annotated[
        int, typer.Option(help="The latest this many.")
    ] = TIMELINE_DEFAULT,
    as_json: Annotated[bool, JSON_OPTION] = False,
    history: Annotated[bool, HISTORY_OPTION] = False,
    store_option: str | None = STORE_OPTION,
) -> None:
    """List records in date order, then `ea show`."""
    with refusing():
        store, _actor = open_store(write=False, store=store_option)
        rows = timeline(
            store, about=about, since=since, until=until, history=history, limit=limit
        )
    typer.echo(json.dumps(rows) if as_json else render_timeline(rows))


MAY = ["find|timeline"]


def register(app: typer.Typer) -> None:
    """Add `find` and `timeline` to the `ea` app."""
    app.command("find")(find_command)
    app.command("timeline")(timeline_command)
