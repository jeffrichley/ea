"""`ea routine`: set up and see routines from inside a session.

A thin client over the daemon's `/agent/routines` API, with the token and exit codes of
`ea.agent_cli`. A routine is named by its id or its name.
"""

import json
from typing import Any

import typer

from ea.agent_cli import call

routine_app = typer.Typer(help="Work the routines.", no_args_is_help=True)

JSON = typer.Option(False, "--json", help="Print JSON.")
FILTER = typer.Option(
    None,
    "--filter",
    help="With --on: only signals whose field matches, like assignee=writer. "
    "Repeat to require several.",
)


def _line(routine: dict[str, Any]) -> str:
    when = routine["next_fire_at"] or "-"
    return f"{routine['id']} {routine['state']} {routine['owner']} {when} {routine['name']}"


@routine_app.command("add")
def add(  # noqa: PLR0913, PLR0917 -- one option per trigger and job setting
    at: str | None = typer.Option(
        None, "--at", help="When it fires, like 2026-12-05T09:00Z."
    ),
    on: str | None = typer.Option(
        None,
        "--on",
        help="A signal to fire on: task.created|assigned|done|blocked|overdue, "
        "or item.<type> like item.message. Signals within a minute make one run.",
    ),
    filter_: list[str] | None = FILTER,
    prompt: str = typer.Option(
        ..., "--prompt", help="What the worker session does, at most 500 characters."
    ),
    name: str | None = typer.Option(
        None, "--name", help="Default: the prompt's start."
    ),
    as_json: bool = JSON,
) -> None:
    """Add a routine for you: when it fires a worker session does the prompt.

    Fires once at --at, or on each --on signal (never on signals your own runs cause).
    """
    routine = call(
        "POST",
        "/agent/routines",
        body={
            "at": at,
            "on": on,
            "filter": filter_ or [],
            "prompt": prompt,
            "name": name,
        },
    )
    typer.echo(json.dumps(routine) if as_json else routine["id"])


@routine_app.command("list")
def list_routines(
    owner: str | None = typer.Option(None, "--owner", help="Only this agent's."),
    as_json: bool = JSON,
) -> None:
    """Print the routines, oldest first."""
    routines = call("GET", "/agent/routines", params={"owner": owner} if owner else {})
    if as_json:
        typer.echo(json.dumps(routines))
        return
    for routine in routines:
        typer.echo(_line(routine))


@routine_app.command("show")
def show(
    routine: str = typer.Argument(..., help="Id or name."), as_json: bool = JSON
) -> None:
    """Print one routine."""
    found = call("GET", f"/agent/routines/{routine}")
    if as_json:
        typer.echo(json.dumps(found))
        return
    typer.echo(_line(found))
    for key in ("trigger", "job", "output"):
        typer.echo(f"{key}: {json.dumps(found[key])}")
    for key in ("pause_reason", "last_fired_at"):
        if found[key]:
            typer.echo(f"{key}: {found[key]}")


@routine_app.command("rm")
def rm(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Remove a routine; tasks it already made stay."""
    removed = call("DELETE", f"/agent/routines/{routine}")
    typer.echo(f"removed {removed['id']}")
