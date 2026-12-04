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
    prompt: str | None = typer.Option(
        None, "--prompt", help="What the worker session does, at most 500 characters."
    ),
    remind: str | None = typer.Option(
        None,
        "--remind",
        help="Instead of --prompt: a task with this title for the principal, and a push.",
    ),
    name: str | None = typer.Option(
        None, "--name", help="Default: the prompt's start."
    ),
    as_json: bool = JSON,
) -> None:
    """Add a routine for you: a worker session does the prompt, or a reminder fires.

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
            "remind": remind,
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
    for skip in found["skips"]:
        typer.echo(f"{skip['at']} {skip['reason']}")


@routine_app.command("rm")
def rm(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Remove a routine; tasks it already made stay."""
    removed = call("DELETE", f"/agent/routines/{routine}")
    typer.echo(f"removed {removed['id']}")


@routine_app.command("pause")
def pause(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Hold a routine: it never fires until resumed. Show says who paused it."""
    held = call("POST", f"/agent/routines/{routine}/pause")
    typer.echo(f"paused {held['id']}")


@routine_app.command("resume")
def resume(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Let a paused routine fire again."""
    freed = call("POST", f"/agent/routines/{routine}/resume")
    typer.echo(f"resumed {freed['id']}")


@routine_app.command("run")
def run(routine: str = typer.Argument(..., help="Id or name.")) -> None:
    """Fire a routine now; its next scheduled fire stays. Skipped if it is running."""
    fired = call("POST", f"/agent/routines/{routine}/run")
    typer.echo(f"ran {fired['id']}")
