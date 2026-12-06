"""`ea mail`: work a mailbox from inside a session.

A thin client over the daemon's `/agent/mail` API: the credentialed call runs in the
daemon, which checks the grant, so the session never holds the account's secret.
Metadata comes first; the verbs beyond `search` come with their own tickets.
"""

import json

import typer

from ea.agent_cli import call

mail_app = typer.Typer(help="Work a mailbox.", no_args_is_help=True)


@mail_app.command("search")
def search(
    account: str = typer.Option(..., "--account", help="The mailbox, like `pepper`."),
    query: str = typer.Argument("", help="Words in the sender or subject."),
    limit: int = typer.Option(20, "--limit", help="At most this many messages."),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """Find messages; shows from, subject, date and size, never a body."""
    found = call(
        "GET",
        "/agent/mail/search",
        params={"account": account, "query": query, "limit": str(limit)},
    )
    if as_json:
        typer.echo(json.dumps(found))
        return
    for m in found:
        typer.echo(f"{m['id']} {m['date']} {m['sender']} {m['size']}b {m['subject']}")


FEATURE = "mail"
MAY = ["mail search"]


def register(app: typer.Typer) -> None:
    """Add `mail` to the `ea` app."""
    app.add_typer(mail_app, name="mail")
