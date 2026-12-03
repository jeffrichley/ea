"""`ea ask`: ask the principal for an OK or a pick, from inside a session.

A thin client over the daemon's `/agent/asks` API, with the token and exit codes of
`ea.agent_cli`. Filing an ask ends the session's part: the principal answers in the
thread, and a new worker session carries on with what they approved or picked.
"""

import json

import typer

from ea import exitcodes
from ea.agent_cli import call, refuse_exit

ask_app = typer.Typer(
    help="Ask the principal for an OK or a pick, then end your turn.",
    no_args_is_help=True,
)

OPTION_SPLIT = " | "
OPTIONS = typer.Option(
    [], "--option", help='An option, "label" or "label | detail"; 2 to 6.'
)
FILED = (
    "filed {kind} {name}: end your turn now. The principal answers in the thread, "
    "and a new session carries on with exactly what they approved or picked."
)


def _filed(kind: str, filed: dict[str, object], as_json: bool) -> None:
    if as_json:
        typer.echo(
            json.dumps({"task_id": filed["task_id"], "item_id": filed["item_id"]})
        )
        return
    task = filed["task"]
    assert isinstance(task, dict)
    typer.echo(FILED.format(kind=kind, name=task["name"]))


@ask_app.command("approval")
def approval(  # noqa: PLR0913, PLR0917 -- one option per field of the request
    summary: str = typer.Argument(..., help="The action, in one line."),
    kind: str = typer.Option(..., "--kind", help='Its kind, like "mail.send".'),
    target: str = typer.Option(..., "--target", help="Who or what it acts on."),
    why: str = typer.Option(..., "--why", help="Why you want to do it."),
    payload: str | None = typer.Option(
        None,
        "--payload",
        help="The exact text it sends, if any: the principal may edit it.",
    ),
    acts_as: str = typer.Option(
        "agent",
        "--as",
        help="`you` (in the principal's name) or `agent` (as yourself).",
    ),
    needed_by: str | None = typer.Option(
        None, "--needed-by", help="When you need the answer."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """Ask for the principal's OK to do one exact action."""
    if acts_as not in ("you", "agent"):
        refuse_exit("--as is `you` or `agent`", exitcodes.USAGE)
    filed = call(
        "POST",
        "/agent/asks/approval",
        body={
            "summary": summary,
            "kind": kind,
            "target": target,
            "payload": payload,
            "acts_as": acts_as,
            "why": why,
            "needed_by": needed_by,
        },
    )
    _filed("approval", filed, as_json)


@ask_app.command("choice")
def choice(
    question: str = typer.Argument(..., help="What you need decided."),
    option: list[str] = OPTIONS,
    recommend: int | None = typer.Option(
        None, "--recommend", help="The number of the option you recommend, from 1."
    ),
    something_else: bool = typer.Option(
        False, "--something-else", help="Let the principal type another answer."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """Ask the principal to pick one of 2 to 6 options."""
    if recommend is None:
        refuse_exit(
            "a choice recommends one option: pass `--recommend <number>`",
            exitcodes.USAGE,
        )
    options = []
    for text in option:
        label, _, detail = text.partition(OPTION_SPLIT)
        options.append({"label": label.strip(), "detail": detail.strip() or None})
    filed = call(
        "POST",
        "/agent/asks/choice",
        body={
            "question": question,
            "options": options,
            "recommended": recommend,
            "allow_something_else": something_else,
        },
    )
    _filed("choice", filed, as_json)


@ask_app.command("withdraw")
def withdraw(
    ask: str = typer.Argument(..., help="The ask's name (its action or question)."),
) -> None:
    """Withdraw an ask you filed that is still open."""
    task = call("POST", f"/agent/asks/{ask}/withdraw")
    typer.echo(f"withdrew {task['name']}")
