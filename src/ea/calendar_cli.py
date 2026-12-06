"""`ea calendar`: work a calendar from inside a session.

A thin client over the daemon's `/agent/calendar` API: the credentialed call runs in the
daemon, which checks the grant, so the session never holds the account's token. An
event's description is outside text: it shows only with `--descriptions` or `show`,
wrapped as untrusted.
"""

import json

import typer

from ea.agent_cli import call

calendar_app = typer.Typer(help="Work a calendar.", no_args_is_help=True)

ACCOUNT = typer.Option(..., "--account", help="The calendar's account, like `pepper`.")
JSON = typer.Option(False, "--json", help="Print JSON.")
ATTENDEE = typer.Option([], "--attendee", help="Invite this address (repeat for more).")


def _line(e: dict[str, object]) -> str:
    who = f" with {', '.join(e['attendees'])}" if e["attendees"] else ""  # type: ignore[arg-type]
    mine = f" [{e['response']}]" if e["response"] else ""
    return f"{e['id']} {e['start']} to {e['end']} {e['title']}{who}{mine}"


@calendar_app.command("list")
def list_events(  # noqa: PLR0913, PLR0917 -- one option per flag
    account: str = ACCOUNT,
    start: str = typer.Option(
        "", "--from", help="Window start, ISO 8601 with offset (default: now)."
    ),
    end: str = typer.Option(
        "", "--to", help="Window end, ISO 8601 with offset (default: a week on)."
    ),
    limit: int = typer.Option(20, "--limit", help="At most this many events."),
    descriptions: bool = typer.Option(
        False, "--descriptions", help="Add each description, wrapped as untrusted."
    ),
    as_json: bool = JSON,
) -> None:
    """List events in a window, earliest first; descriptions only with --descriptions."""
    found = call(
        "GET",
        "/agent/calendar/list",
        params={
            "account": account,
            **({"start": start} if start else {}),
            **({"end": end} if end else {}),
            "limit": str(limit),
            "descriptions": str(descriptions).lower(),
        },
    )
    if as_json:
        typer.echo(json.dumps(found))
        return
    for e in found:
        typer.echo(_line(e))
        if e["description"]:
            typer.echo(e["description"])


@calendar_app.command("show")
def show(
    event_id: str = typer.Argument(..., help="The event id, from `ea calendar list`."),
    account: str = ACCOUNT,
    offset: int = typer.Option(
        0, "--offset", help="Start the description here (see its cut)."
    ),
    as_json: bool = JSON,
) -> None:
    """Show one event with its description, wrapped as untrusted."""
    event = call(
        "GET",
        "/agent/calendar/show",
        params={"account": account, "event_id": event_id, "offset": str(offset)},
    )
    if as_json:
        typer.echo(json.dumps(event))
        return
    typer.echo(_line(event))
    if event["description"]:
        typer.echo(event["description"])


@calendar_app.command("create")
def create(  # noqa: PLR0913, PLR0917 -- one option per flag
    title: str = typer.Argument(..., help="The event's title."),
    start: str = typer.Argument(..., help="Start: ISO 8601 with offset, or a date."),
    end: str = typer.Argument(..., help="End: ISO 8601 with offset, or a date."),
    account: str = ACCOUNT,
    attendee: list[str] = ATTENDEE,
    description: str = typer.Option("", "--description", help="The event's notes."),
    as_json: bool = JSON,
) -> None:
    """Make an event; prints its id. Attendees are mailed an invitation at once."""
    made = call(
        "POST",
        "/agent/calendar/create",
        {
            "account": account,
            "title": title,
            "start": start,
            "end": end,
            "attendees": attendee,
            "description": description,
        },
    )
    typer.echo(json.dumps(made) if as_json else made["id"])


@calendar_app.command("respond")
def respond(
    event_id: str = typer.Argument(..., help="The event to answer."),
    response: str = typer.Argument(..., help="accepted, declined or tentative."),
    account: str = ACCOUNT,
) -> None:
    """Answer an invitation as the account; the organizer is told."""
    call(
        "POST",
        "/agent/calendar/respond",
        {"account": account, "event_id": event_id, "response": response},
    )


@calendar_app.command("update")
def update(  # noqa: PLR0913, PLR0917 -- one option per flag
    event_id: str = typer.Argument(..., help="The event to change."),
    account: str = ACCOUNT,
    title: str | None = typer.Option(None, "--title", help="A new title."),
    start: str | None = typer.Option(None, "--start", help="A new start."),
    end: str | None = typer.Option(None, "--end", help="A new end."),
    description: str | None = typer.Option(None, "--description", help="New notes."),
) -> None:
    """Change an event; only the fields given. Attendees are told."""
    call(
        "POST",
        "/agent/calendar/update",
        {
            "account": account,
            "event_id": event_id,
            "title": title,
            "start": start,
            "end": end,
            "description": description,
        },
    )


FEATURE = "calendar"
MAY = ["calendar list|show|create|respond|update"]


def register(app: typer.Typer) -> None:
    """Add `calendar` to the `ea` app."""
    app.add_typer(calendar_app, name="calendar")
