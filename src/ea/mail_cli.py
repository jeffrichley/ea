"""`ea mail`: work a mailbox from inside a session.

A thin client over the daemon's `/agent/mail` API: the credentialed call runs in the
daemon, which checks the grant, so the session never holds the account's secret.
Metadata comes first; a body only with `read --body`, wrapped as untrusted.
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


@mail_app.command("read")
def read(  # noqa: PLR0913, PLR0917 -- one option per flag
    message_id: str = typer.Argument(
        ..., help="The message id, from `ea mail search`."
    ),
    account: str = typer.Option(..., "--account", help="The mailbox, like `pepper`."),
    body: bool = typer.Option(
        False, "--body", help="Add the body, wrapped as untrusted."
    ),
    offset: int = typer.Option(
        0, "--offset", help="Start the body here (see its cut)."
    ),
    attachments: bool = typer.Option(
        False, "--attachments", help="Save the attachments to this task's folder."
    ),
    as_json: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """Read one message: metadata, plus the body with --body. Outside text is untrusted."""
    message = call(
        "GET",
        "/agent/mail/read",
        params={
            "account": account,
            "message_id": message_id,
            "body": str(body).lower(),
            "offset": str(offset),
            "save_attachments": str(attachments).lower(),
        },
    )
    if as_json:
        typer.echo(json.dumps(message))
        return
    m = message["meta"]
    typer.echo(f"{m['id']} {m['date']} {m['sender']} {m['size']}b {m['subject']}")
    for a in message["attachments"]:
        where = a["path"] or "not saved: add --attachments"
        typer.echo(
            f"attachment {a['name']} {a['size']}b (untrusted, {a['source']}): {where}"
        )
    if message["body"] is not None:
        typer.echo(message["body"])


ACCOUNT = typer.Option(..., "--account", help="The mailbox, like `pepper`.")
JSON = typer.Option(False, "--json", help="Print JSON.")


def _say_id(made: dict[str, str], as_json: bool) -> None:
    typer.echo(json.dumps(made) if as_json else made["id"])


@mail_app.command("draft")
def draft(
    to: str = typer.Argument(..., help="The recipient's address."),
    subject: str = typer.Argument(..., help="The subject line."),
    text: str = typer.Argument(..., help="The message, as plain text."),
    account: str = ACCOUNT,
    as_json: bool = JSON,
) -> None:
    """Save a draft in the mailbox; prints its id. Nothing is sent."""
    made = call(
        "POST",
        "/agent/mail/draft",
        {"account": account, "to": to, "subject": subject, "text": text},
    )
    _say_id(made, as_json)


@mail_app.command("send")
def send(
    to: str = typer.Argument(..., help="The recipient's address."),
    subject: str = typer.Argument(..., help="The subject line."),
    text: str = typer.Argument(..., help="The message, as plain text."),
    account: str = ACCOUNT,
    as_json: bool = JSON,
) -> None:
    """Send a message from the mailbox; prints its id. It goes out at once."""
    made = call(
        "POST",
        "/agent/mail/send",
        {"account": account, "to": to, "subject": subject, "text": text},
    )
    _say_id(made, as_json)


@mail_app.command("reply")
def reply(
    message_id: str = typer.Argument(..., help="The message to answer."),
    text: str = typer.Argument(..., help="The reply, as plain text."),
    account: str = ACCOUNT,
    as_json: bool = JSON,
) -> None:
    """Reply to a message; prints the reply's id. It goes out at once."""
    made = call(
        "POST",
        "/agent/mail/reply",
        {"account": account, "message_id": message_id, "text": text},
    )
    _say_id(made, as_json)


@mail_app.command("label")
def label(
    message_id: str = typer.Argument(..., help="The message to label."),
    label_name: str = typer.Argument(..., metavar="LABEL", help="The label to add."),
    account: str = ACCOUNT,
) -> None:
    """Put a label on a message."""
    call(
        "POST",
        "/agent/mail/label",
        {"account": account, "message_id": message_id, "label": label_name},
    )


FEATURE = "mail"
MAY = [
    "mail search",
    "mail read",
    "mail draft",
    "mail send",
    "mail reply",
    "mail label",
]


def register(app: typer.Typer) -> None:
    """Add `mail` to the `ea` app."""
    app.add_typer(mail_app, name="mail")
