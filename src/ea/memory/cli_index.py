"""The `ea index` and `ea about` verbs, and the SessionStart hook that injects L0."""

import json
import os
import sys
from typing import Annotated

import typer

from ea.agent_cli import NOT_YET_IN_STORE, hook_app
from ea.home import EaHome
from ea.memory.cli_common import STORE_OPTION, acting_agent, open_store, refusing
from ea.memory.errors import MemoryRefusal
from ea.memory.index import about, index, render_about, render_index
from ea.memory.settings import IndexSettings

JSON_OPTION = typer.Option("--json", help="Print JSON.")
INJECT_ON = ("startup", "compact")  # not `resume`: the prompt cache is kept
SAVE_NOW = (
    f'The summary above may end with "{NOT_YET_IN_STORE}": save each item under that '
    "heading now with `ea add` / `ea write`, with its source."
)


def _settings(store_option: str | None, actor: str) -> IndexSettings:
    return EaHome.from_env().memory_settings(store_option or actor).index


def index_command(
    as_json: Annotated[bool, JSON_OPTION] = False,
    store_option: str | None = STORE_OPTION,
) -> None:
    """What the Store holds: kinds, commitments due soon, top entities, next commands."""
    with refusing():
        store, actor = open_store(write=False, store=store_option)
        view = index(store, _settings(store_option, actor))
    typer.echo(json.dumps(view) if as_json else render_index(view))


def about_command(
    entity: Annotated[str, typer.Argument(help="An id (e3) or an entity's name.")],
    as_json: Annotated[bool, JSON_OPTION] = False,
    store_option: str | None = STORE_OPTION,
) -> None:
    """One entity's card: gist, aliases, current records, links; then `ea show`."""
    with refusing():
        store, _actor = open_store(write=False, store=store_option)
        card = about(store, entity)
    typer.echo(json.dumps(card) if as_json else render_about(card))


@hook_app.command("index")
def hook_index() -> None:
    """SessionStart hook: inject the L0 index on `startup` and `compact`, not `resume`.

    Reads the hook's JSON from stdin (`source` says why the session started). Outside a
    session, or when the Store or daemon cannot answer, it injects nothing; it never
    blocks the session.
    """
    try:
        source = json.loads(sys.stdin.read()).get("source")
    except (ValueError, AttributeError):
        return
    if source not in INJECT_ON or not os.environ.get("EA_TOKEN"):
        return
    try:
        agent = acting_agent()
        store, _actor = open_store(write=False)
        text = render_index(
            index(store, EaHome.from_env().memory_settings(agent).index)
        )
        if source == "compact":
            text += f"\n{SAVE_NOW}"
    except (MemoryRefusal, typer.Exit, SystemExit, OSError):
        return
    typer.echo(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": text,
                }
            }
        )
    )


MAY = ["index|about"]


def register(app: typer.Typer) -> None:
    """Add `index` and `about` to the `ea` app."""
    app.command("index")(index_command)
    app.command("about")(about_command)
