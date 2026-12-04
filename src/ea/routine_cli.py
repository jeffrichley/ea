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


def _line(routine: dict[str, Any]) -> str:
    when = routine["next_fire_at"] or "-"
    return f"{routine['id']} {routine['state']} {routine['owner']} {when} {routine['name']}"


@routine_app.command("add")
def add(  # noqa: PLR0913, PLR0917 -- one option per thing a routine is
    at: str = typer.Option(..., "--at", help="When it fires, like 2026-12-05T09:00Z."),
    prompt: str | None = typer.Option(
        None, "--prompt", help="What the worker session does, at most 500 characters."
    ),
    command: str | None = typer.Option(
        None,
        "--command",
        help="A script in your home to run with no model, instead of --prompt.",
    ),
    timeout: float | None = typer.Option(
        None, "--timeout", help="Seconds a --command may run; default 60."
    ),
    name: str | None = typer.Option(
        None, "--name", help="Default: the prompt's start."
    ),
    as_json: bool = JSON,
) -> None:
    """Add a one-shot routine for you: at that time a worker session does the prompt, or the script runs."""
    routine = call(
        "POST",
        "/agent/routines",
        body={
            "at": at,
            "prompt": prompt,
            "command": command,
            "timeout": timeout,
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
