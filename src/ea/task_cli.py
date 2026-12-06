"""`ea task`: work the ledger from inside a session.

A thin client over the daemon's `/agent/tasks` API, with the token and exit codes of
`ea.agent_cli`. A task is named by its name or its id.
"""

import json
from typing import Any

import typer

from ea.agent_cli import call
from ea.ledger import CLOSED

task_app = typer.Typer(help="Work the ledger.", no_args_is_help=True)

JSON = typer.Option(False, "--json", help="Print JSON.")
BLOCKED_BY = typer.Option([], "--blocked-by", help="A task to wait for.")
REFS = typer.Option([], "--ref", help="Where the detail is.")


def _line(task: dict[str, Any]) -> str:
    return f"{task['id']} {task['status']} {task['assignee']} {task['name']}"


def _print(task: dict[str, Any], as_json: bool) -> None:
    typer.echo(json.dumps(task) if as_json else _line(task))


@task_app.command("create")
def create(  # noqa: PLR0913, PLR0917 -- one option per task field
    name: str = typer.Argument(..., help="What the task is called."),
    assignee: str | None = typer.Option(
        None, "--assignee", help="An agent or `principal`; default is you."
    ),
    kind: str = typer.Option(
        "task", "--kind", help="task, question, approval, choice or review."
    ),
    brief: str = typer.Option("", "--brief", help="What the assignee is to do."),
    thread: str | None = typer.Option(
        None, "--thread", help="Default: this session's."
    ),
    due: str | None = typer.Option(None, "--due", help="Needed for the principal."),
    not_before: str | None = typer.Option(
        None, "--not-before", hidden=True, help="Gone: use `ea routine add --at`."
    ),
    reason: str | None = typer.Option(  # noqa: ARG001 -- accepted so --not-before's refusal shows
        None, "--reason", hidden=True
    ),
    parent: str | None = typer.Option(
        None, "--parent", help="The task this redoes or splits."
    ),
    blocked_by: list[str] = BLOCKED_BY,
    max_turns: int | None = typer.Option(None, "--max-turns", help="Turn cap (100)."),
    max_seconds: float | None = typer.Option(
        None, "--max-seconds", help="Time cap (900)."
    ),
    model: str | None = typer.Option(
        None, "--model", help="Run this task's session on this model."
    ),
    as_json: bool = JSON,
) -> None:
    """Put a task on the ledger; it starts its assignee's session once startable.

    For work later, not a task: `ea routine add --at <time>`.
    """
    task = call(
        "POST",
        "/agent/tasks",
        body={
            "name": name,
            "assignee": assignee,
            "kind": kind,
            "brief": brief,
            "thread_id": thread,
            "due": due,
            "not_before": not_before,
            "parent": parent,
            "blocked_by": blocked_by,
            "max_turns": max_turns,
            "max_seconds": max_seconds,
            "model": model,
        },
    )
    typer.echo(json.dumps(task) if as_json else task["id"])


@task_app.command("list")
def list_tasks(
    assignee: str | None = typer.Option(None, "--assignee"),
    status: str | None = typer.Option(None, "--status"),
    thread: str | None = typer.Option(None, "--thread"),
    show_all: bool = typer.Option(
        False, "--all", help="Include done and cancelled tasks."
    ),
    as_json: bool = JSON,
) -> None:
    """Print the live tasks on the ledger, oldest first; `--all` adds closed ones."""
    params = {
        k: v
        for k, v in (("assignee", assignee), ("status", status), ("thread", thread))
        if v
    }
    tasks = call("GET", "/agent/tasks", params=params)
    if not show_all and status is None:
        tasks = [t for t in tasks if t["status"] not in CLOSED]
    if as_json:
        typer.echo(json.dumps(tasks))
        return
    for task in tasks:
        typer.echo(_line(task))


@task_app.command("show")
def show(
    task: str = typer.Argument(..., help="Name or id."), as_json: bool = JSON
) -> None:
    """Print one task, its blockers and its runs."""
    found = call("GET", f"/agent/tasks/{task}")
    if as_json:
        typer.echo(json.dumps(found))
        return
    typer.echo(_line(found))
    for key in (
        "kind",
        "requester",
        "brief",
        "due",
        "block_reason",
        "result_gist",
    ):
        if found[key]:
            typer.echo(f"{key}: {found[key]}")
    for blocker in found["blockers"]:
        waits = "waited for" if blocker["status"] in CLOSED else "waits for"
        typer.echo(f"{waits}: {blocker['name']} ({blocker['status']})")
    for run in found["runs"]:
        typer.echo(f"run {run['id']} {run['outcome']}")


@task_app.command("done")
def done(
    task: str = typer.Argument(..., help="Name or id."),
    gist: str = typer.Option(..., "--gist", help="The result, at most 200 chars."),
    ref: list[str] = REFS,
    quiet: bool = typer.Option(
        False,
        "--quiet",
        help="A routine run with nothing to report: the result is not posted.",
    ),
    as_json: bool = JSON,
) -> None:
    """Close a task with its result; a closed task never reopens."""
    _print(
        call(
            "POST",
            f"/agent/tasks/{task}/done",
            body={"gist": gist, "refs": ref, "quiet": quiet},
        ),
        as_json,
    )


@task_app.command("block")
def block(
    task: str = typer.Argument(..., help="Name or id."),
    reason: str = typer.Option(..., "--reason", help="Why it cannot go on."),
    on: str | None = typer.Option(None, "--on", help="A task it starts after."),
    as_json: bool = JSON,
) -> None:
    """Stop a task with a reason, or make it wait for another task."""
    _print(
        call("POST", f"/agent/tasks/{task}/block", body={"reason": reason, "on": on}),
        as_json,
    )


@task_app.command("depend")
def depend(
    task: str = typer.Argument(..., help="Name or id."),
    on: str = typer.Option(..., "--on", help="The task it waits for."),
    as_json: bool = JSON,
) -> None:
    """Make a task wait for another; a cycle is refused."""
    _print(call("POST", f"/agent/tasks/{task}/depend", body={"on": on}), as_json)


@task_app.command("assign")
def assign(
    task: str = typer.Argument(..., help="Name or id."),
    assignee: str = typer.Argument(..., help="An agent or `principal`."),
    due: str | None = typer.Option(None, "--due", help="Needed for the principal."),
    as_json: bool = JSON,
) -> None:
    """Hand a task to another assignee; it starts again if it can."""
    _print(
        call(
            "POST",
            f"/agent/tasks/{task}/assign",
            body={"assignee": assignee, "due": due},
        ),
        as_json,
    )


@task_app.command("cancel")
def cancel(
    task: str = typer.Argument(..., help="Name or id."), as_json: bool = JSON
) -> None:
    """Close a task with no result."""
    _print(call("POST", f"/agent/tasks/{task}/cancel"), as_json)


MAY = ["task create|list|show|done|block|depend|assign|cancel"]


def register(app: typer.Typer) -> None:
    """Add `task` to the `ea` app."""
    app.add_typer(task_app, name="task")
