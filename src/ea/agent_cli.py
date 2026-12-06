"""The commands an agent runs inside its session: `whoami`, `post`, `thread`, `hook`.

They are a thin client over the daemon's `/agent` API. The daemon puts `EA_TOKEN` and
`EA_URL` in each session's environment; every call sends the token, and the daemon
decides what it allows. Exit codes are in `ea.exitcodes`; every refusal prints one
line on stderr naming the next command.
"""

import json
import os
import sys
from pathlib import Path
from typing import Any, NoReturn

import httpx
import typer

from ea import exitcodes, guard
from ea.home import EaHome

STATUS_EXIT = {
    401: exitcodes.NOT_ALLOWED,
    403: exitcodes.NOT_ALLOWED,
    404: exitcodes.FAILED,
    409: exitcodes.NEEDS_DECISION,
    422: exitcodes.USAGE,
    429: exitcodes.CAP_HIT,
}
TIMEOUT = 30.0

post_app = typer.Typer(
    help="Post an item to this session's thread.", no_args_is_help=True
)
thread_app = typer.Typer(help="Read and open threads.", no_args_is_help=True)
hook_app = typer.Typer(help="Hooks Claude Code runs.", no_args_is_help=True)


def refuse_exit(message: str, code: int) -> NoReturn:
    """Print a one-line refusal on stderr and exit with `code`."""
    typer.echo(message, err=True)
    raise typer.Exit(code)


def base_url() -> str:
    """The daemon's address: `EA_URL` in a session, else the running daemon's."""
    url = os.environ.get("EA_URL")
    if url:
        return url
    state = EaHome.from_env().running()
    if state is None:
        refuse_exit("the daemon is not running: run `ea start`", exitcodes.FAILED)
    return state.url


def call(
    method: str,
    path: str,
    body: dict[str, object] | None = None,
    params: dict[str, str] | None = None,
    principal: bool = False,
) -> Any:  # noqa: ANN401 -- the daemon's JSON: an object or a list, by route
    """Call the daemon with this session's token; refuse, with its exit code, on error.

    `principal=True` is for a verb only the principal runs, from their terminal: it
    sends no token, and the daemon's principal routes refuse a live agent token.
    """
    token = os.environ.get("EA_TOKEN")
    if not token and not principal:
        refuse_exit(
            "no session token: `ea` acts only inside a session, where EA_TOKEN is set",
            exitcodes.NOT_ALLOWED,
        )
    try:
        response = httpx.request(
            method,
            f"{base_url().rstrip('/')}{path}",
            headers={"Authorization": f"Bearer {token}"} if token else {},
            timeout=TIMEOUT,
            json=body,
            params=params,
        )
    except httpx.HTTPError:
        refuse_exit("the daemon did not answer: run `ea status`", exitcodes.FAILED)
    if response.is_success:
        return response.json() if response.content else None
    detail = response.json().get("detail") if response.content else None
    message = detail if isinstance(detail, str) else "the request was not valid"
    refuse_exit(message, STATUS_EXIT.get(response.status_code, exitcodes.FAILED))


def _item_line(item: dict[str, Any]) -> str:
    return f"{item['seq']} {item['id']} {item['author']} {item['type']}: {item['gist']}"


def whoami(as_json: bool = typer.Option(False, "--json", help="Print JSON.")) -> None:
    """Show which agent and thread this is, its ea token's id, and what it may do."""
    info = call("GET", "/agent/whoami")
    if as_json:
        typer.echo(json.dumps(info))
        return
    typer.echo(
        f"agent {info['agent']}, ea token {info['token_id']}, thread {info['thread']}"
    )
    typer.echo("may: " + ", ".join(info["may"]))


def _post(
    item_type: str, text: str, task: str | None = None, state: str = "running"
) -> None:
    item = call(
        "POST",
        "/agent/items",
        body={"type": item_type, "text": text, "task": task, "state": state},
    )
    typer.echo(item["id"])


@post_app.command("message")
def post_message(text: str = typer.Argument(..., help="The message.")) -> None:
    """Post a message as the thread's holder."""
    _post("message", text)


@post_app.command("progress")
def post_progress(
    text: str = typer.Argument(..., help="What is happening."),
    task: str | None = typer.Option(
        None,
        "--task",
        help="The task this is for; a worker session defaults to its own.",
    ),
    state: str = typer.Option("running", "--state", help="running, done or failed."),
) -> None:
    """Post or update a task's progress card; `ea task done`, `cancel` or `block` settle it."""
    _post("progress", text, task=task, state=state)


@post_app.command("answer", hidden=True)
def post_answer(text: str = typer.Argument(...)) -> None:
    """Refused: only the principal answers."""
    _post("answer", text)


@post_app.command("event", hidden=True)
def post_event(text: str = typer.Argument(...)) -> None:
    """Refused: only the daemon records events."""
    _post("event", text)


@thread_app.command("read")
def thread_read(
    thread: str = typer.Argument(..., help="The thread's id."),
    since: str | None = typer.Option(
        None, "--since", help="Only items after this item id."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """Print a thread's items, oldest first."""
    items = call(
        "GET",
        f"/agent/threads/{thread}/items",
        params={"since": since} if since else None,
    )
    if as_json:
        typer.echo(json.dumps(items))
        return
    for item in items:
        typer.echo(_item_line(item))


@thread_app.command("open")
def thread_open(
    text: str = typer.Argument(..., help="The first message, for the principal."),
    title: str | None = typer.Option(
        None, "--title", help="Default: the message's first line."
    ),
) -> None:
    """Open a thread to reach the principal. A worker session ends here."""
    opened = call("POST", "/agent/threads", body={"text": text, "title": title})
    typer.echo(opened["id"])


@hook_app.command("notices")
def hook_notices() -> None:
    """UserPromptSubmit hook: add this thread's pending notices to the prompt.

    Reads the hook's JSON from stdin, which says nothing the daemon does not know: who
    is acting comes from the session token. Outside a session, or when the daemon does
    not answer, it adds nothing; it never blocks the prompt.
    """
    sys.stdin.read()
    if not os.environ.get("EA_TOKEN"):
        return
    notices = call("POST", "/agent/notices/take")
    if not notices:
        return
    lines = ["Notices from ea, delivered at this turn:"]
    lines += [f"- {'URGENT: ' if n['urgent'] else ''}{n['gist']}" for n in notices]
    typer.echo(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": "\n".join(lines),
                }
            }
        )
    )


NOT_YET_IN_STORE = "Not yet in the Store:"  # the heading the summary ends with

# An instruction to the compaction summarizer (PreCompact stdout steers it; the agent
# cannot act on it). The agent saves the listed items when its session restarts.
SAVE_PROMPT = (
    f'End the summary with a section headed "{NOT_YET_IN_STORE}" listing every '
    "person, fact and commitment learned in this session that was not written to the "
    "agent's Store with `ea add` or `ea write`, each with its source. Facts only said "
    "in chat are lost at compaction."
)


@hook_app.command("precompact")
def hook_precompact() -> None:
    """PreCompact hook: tell the agent to save what is not in its Store yet.

    Needs no session and reads nothing: the prompt on stdout steers the compaction.
    """
    sys.stdin.read()
    typer.echo(SAVE_PROMPT)


@hook_app.command("guard")
def hook_guard() -> None:
    """PreToolUse hook: refuse writes of data files outside the home's allowed paths.

    Needs no session: the home is the hook's working directory. Input it cannot read is
    allowed through.
    """
    try:
        event = json.loads(sys.stdin.read())
        home = event["cwd"]
        target = event["tool_input"].get("file_path") or event["tool_input"].get(
            "notebook_path"
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return
    if not target:
        return
    why = guard.refusal(Path(home), target)
    if why:
        typer.echo(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": why,
                    }
                }
            )
        )


MAY = ["post message", "post progress", "thread read", "thread open", "whoami"]


def register(app: typer.Typer) -> None:
    """Add `whoami`, `post`, `thread` and `hook` to the `ea` app."""
    app.command()(whoami)
    app.add_typer(post_app, name="post")
    app.add_typer(thread_app, name="thread")
    app.add_typer(hook_app, name="hook")
