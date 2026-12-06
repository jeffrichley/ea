"""`ea connect`: the principal connects Google, from their terminal.

`google` walks the principal through making their own Personal-audience OAuth client
(once), then one account at a time: a consent for read access, and, if they want agents
to draft, send or change things, a second one for act access (separate secrets, so a
reader agent cannot send). The browser comes back to a short-lived listener on this
machine; the code goes to the daemon, which trades it for tokens and keeps them in the
vault. `ea` never holds or prints a token. A session (EA_TOKEN set) is refused.
"""

import json
import os
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import typer

from ea import exitcodes, github
from ea.agent_cli import call, refuse_exit
from ea.secret_cli import show_recovery_key

connect_app = typer.Typer(
    help="Connect Google (mail, calendar, drive) for the principal.",
    no_args_is_help=True,
)

JSON = typer.Option(False, "--json", help="Print JSON.")
CONSENT_WAIT_SECONDS = 300

CLIENT_STEPS = [
    (
        "Make a Google Cloud project",
        [
            "Open https://console.cloud.google.com/projectcreate",
            "Sign in with the Google account you will use for ea.",
            "Project name: ea. Leave Organization as it is. Click Create.",
            "Wait for the bell icon (top right) to say the project is created, then "
            "pick it in the project picker at the top left.",
        ],
    ),
    (
        "Turn on the three Google services",
        [
            "Open each address and click the blue Enable button:",
            "  Gmail:    https://console.cloud.google.com/apis/library/gmail.googleapis.com",
            "  Calendar: https://console.cloud.google.com/apis/library/calendar-json.googleapis.com",
            "  Drive:    https://console.cloud.google.com/apis/library/drive.googleapis.com",
        ],
    ),
    (
        "Set up the consent screen as Personal",
        [
            "Open https://console.cloud.google.com/auth/overview and click Get started.",
            "App name: ea. User support email: your own address. Click Next.",
            "Audience: choose Personal (only your own account; no review by Google,",
            "  and the login does not expire after 7 days). Click Next.",
            "Contact email: your own address. Tick the agreement box, then Continue, "
            "then Create.",
        ],
    ),
    (
        "Make the OAuth client",
        [
            "Open https://console.cloud.google.com/auth/clients and click Create client.",
            "Application type: Desktop app. Name: ea. Click Create.",
            "A box shows a Client ID and a Client secret. Keep that box open: you will "
            "paste both next.",
        ],
    ),
]


def _principal_only(verb: str) -> None:
    if os.environ.get("EA_TOKEN"):
        refuse_exit(
            f"only the principal connects Google: ask them to run `ea connect {verb}`",
            exitcodes.NOT_ALLOWED,
        )


def _walk_through_client() -> None:
    typer.echo("First, your own Google OAuth client. This is done once.\n")
    for number, (title, lines) in enumerate(CLIENT_STEPS, 1):
        typer.echo(f"Step {number} of {len(CLIENT_STEPS)}: {title}")
        for line in lines:
            typer.echo(f"  {line}" if not line.startswith("  ") else line)
        typer.prompt("Press Enter when done", default="", show_default=False)
        typer.echo("")
    client_id = typer.prompt("Client ID").strip()
    client_secret = typer.prompt("Client secret", hide_input=True).strip()
    stored = call(
        "PUT",
        "/connect/google/client",
        body={"client_id": client_id, "client_secret": client_secret},
        principal=True,
    )
    typer.echo("Saved in the vault.\n")
    show_recovery_key(stored)


class _Listener(HTTPServer):
    """A one-purpose local server: waits for the redirect Google sends the browser to."""

    landed: dict[str, str]
    timed_out: bool

    def handle_timeout(self) -> None:
        """No request came in the wait."""
        self.timed_out = True


class _Landing(BaseHTTPRequestHandler):
    """Takes the one redirect Google sends the browser back with."""

    server: _Listener

    def do_GET(self) -> None:
        query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if "code" in query or "error" in query:
            self.server.landed = query
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"ea is connected to Google. You can close this tab.")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: ANN401
        """Keep the terminal quiet."""


def _consent(account: str, access: str, agents: list[str], server: _Listener) -> None:
    """Send the principal to Google for one consent and hand the code to the daemon."""
    redirect = f"http://127.0.0.1:{server.server_port}/"
    begun = call(
        "POST",
        "/connect/google/begin",
        body={
            "account": account,
            "access": access,
            "redirect_uri": redirect,
            "agents": agents,
        },
        principal=True,
    )
    typer.echo(f"Opening Google for {access} access. If no browser opens, visit:")
    typer.echo(begun["url"])
    server.landed = {}
    server.timed_out = False
    server.timeout = CONSENT_WAIT_SECONDS
    webbrowser.open(begun["url"])
    while not server.landed and not server.timed_out:
        server.handle_request()
    if not server.landed:
        refuse_exit("no answer from Google in time: run `ea connect google` again", 1)
    landed = server.landed
    if "error" in landed:
        refuse_exit(f"Google said {landed['error']}: no access was given", 1)
    done = call(
        "POST",
        "/connect/google/finish",
        body={"state": landed.get("state", ""), "code": landed["code"]},
        principal=True,
    )
    who = f" ({done['email']})" if done.get("email") else ""
    typer.echo(f"Connected {access} access for {account}{who}.\n")


def _agents(prompt: str) -> list[str]:
    answer = typer.prompt(prompt, default="", show_default=False)
    return [a.strip() for a in answer.split(",") if a.strip()]


@connect_app.command("google")
def google(
    new_client: bool = typer.Option(
        False, "--new-client", help="Enter a different OAuth client."
    ),
) -> None:
    """Walk through the OAuth client (once), then connect an account, one consent each."""
    _principal_only("google")
    connect_google(new_client=new_client)


def connect_google(*, new_client: bool = False) -> None:
    """The Google connect flow, also run inline by `ea setup` and `ea feature setup`."""
    state = call("GET", "/connect/google", principal=True)
    if new_client or not state["client"]:
        _walk_through_client()
    server = _Listener(("127.0.0.1", 0), _Landing)
    try:
        while True:
            account = typer.prompt(
                "Name this account for agents (like me or pepper)", default="me"
            ).strip()
            readers = _agents(
                "Which agents may read it (comma-separated; empty for none)"
            )
            _consent(account, "read", readers, server)
            if typer.confirm(
                "Let agents act on it too: draft and send mail, change events, upload "
                "files? (a second consent)",
                default=False,
            ):
                actors = _agents("Which agents may act on it (comma-separated)")
                _consent(account, "act", actors, server)
            if not typer.confirm("Connect another account?", default=False):
                break
    finally:
        server.server_close()
    typer.echo("Done. `ea feature list` shows mail, calendar and drive.")


def _print(accounts: list[dict[str, Any]], as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(accounts))
        return
    if not accounts:
        typer.echo("no Google account connected: run `ea connect google`")
    for a in accounts:
        parts = [
            f"{kind} {a[kind]['state']}" if a[kind] else f"{kind} not connected"
            for kind in ("read", "act")
        ]
        email = f" ({a['email']})" if a["email"] else ""
        typer.echo(f"{a['account']}{email}: {', '.join(parts)}")


@connect_app.command("status")
def status(as_json: bool = JSON) -> None:
    """Show each account's last known standing, asking Google nothing."""
    _principal_only("status")
    _print(call("GET", "/connect/google", principal=True)["accounts"], as_json)


@connect_app.command("check")
def check(
    account: str = typer.Argument("", help="One account; empty checks every one."),
    as_json: bool = JSON,
) -> None:
    """Ask Google now whether each token still works; never prints a value."""
    _principal_only("check")
    found = call(
        "POST",
        "/connect/google/check",
        body={"account": account or None},
        principal=True,
    )
    _print(found, as_json)
    if any(
        a[kind] and a[kind]["state"] != "ok" for a in found for kind in ("read", "act")
    ):
        raise typer.Exit(exitcodes.FAILED)


@connect_app.command("github")
def github_check() -> None:
    """Check `gh auth status`: agents run `gh` with the box's token."""
    _principal_only("github")
    found = github.check()
    if found.ok:
        typer.echo("gh is logged in")
        return
    refuse_exit(found.fix or "gh is not logged in", exitcodes.FAILED)


def register(app: typer.Typer) -> None:
    """Add `connect` to the `ea` app."""
    app.add_typer(connect_app, name="connect")
