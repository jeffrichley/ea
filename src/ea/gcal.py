"""Google Calendar behind the calendar provider interface.

The credential is an account's Google token secret (`ea.google.access_token_of`); the
calendar is the account's primary one. The adapter takes an `httpx.Client`, so its tests
replay recordings over the real client (`ea.recordings`).
API: https://developers.google.com/workspace/calendar/api/v3/reference/events
(base `https://www.googleapis.com/calendar/v3`; `events.list`, `events.get`,
`events.insert`, `events.patch`).
"""

from typing import Any
from urllib.parse import quote

import httpx

from ea.calendars import CalendarEvent, Response
from ea.google import GoogleApi
from ea.mail import ProviderError

BASE = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
MAX_RESULTS = 250  # Google's page size cap for one list call is 2500; agents want few


def _when(raw: dict[str, Any]) -> str:
    """An event time: `dateTime` for a timed event, `date` for an all-day one."""
    return str(raw.get("dateTime") or raw.get("date") or "")


def _event(raw: dict[str, Any]) -> CalendarEvent:
    attendees = raw.get("attendees") or []
    mine = next((a for a in attendees if a.get("self")), None)
    return CalendarEvent(
        id=raw["id"],
        title=raw.get("summary") or "",
        start=_when(raw.get("start") or {}),
        end=_when(raw.get("end") or {}),
        attendees=tuple(a["email"] for a in attendees if "email" in a),
        description=raw.get("description") or "",
        location=raw.get("location") or "",
        response=mine.get("responseStatus") if mine else None,
        updated=raw.get("updated") or "",
        cancelled=raw.get("status") == "cancelled",
    )


def _time(value: str) -> dict[str, str]:
    """A time as Google takes it: a bare date is all-day, anything else a `dateTime`."""
    return {"date": value} if len(value) == len("2026-12-07") else {"dateTime": value}


class GoogleCalendarProvider:
    """A Google calendar, reached with the token each call is handed."""

    def __init__(self, client: httpx.Client) -> None:
        """Make every call through `client` (a test hands one over a replay transport)."""
        self._google = GoogleApi(client, "Calendar")

    def _api(
        self,
        credential: str,
        method: str,
        path: str = "",
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:  # noqa: ANN401 -- Google's JSON: an object, by route
        return self._google.json(
            credential,
            method,
            BASE + path,
            params=list((params or {}).items()),
            json=body,
        )

    def list_events(
        self, credential: str, start: str, end: str, limit: int
    ) -> list[CalendarEvent]:
        """Events in the window, earliest first (recurring ones expanded)."""
        page = self._api(
            credential,
            "GET",
            params={
                "timeMin": start,
                "timeMax": end,
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": str(max(1, min(limit, MAX_RESULTS))),
            },
        )
        items = [i for i in page.get("items") or [] if i.get("status") != "cancelled"]
        return [_event(i) for i in items][:limit]

    def get(self, credential: str, event_id: str) -> CalendarEvent:
        """One event."""
        return _event(self._api(credential, "GET", f"/{quote(event_id, safe='')}"))

    def create(  # noqa: PLR0913, PLR0917 -- an event's own fields
        self,
        credential: str,
        title: str,
        start: str,
        end: str,
        attendees: list[str],
        description: str,
    ) -> str:
        """Insert an event; Google mails the invitations."""
        body: dict[str, Any] = {
            "summary": title,
            "start": _time(start),
            "end": _time(end),
        }
        if description:
            body["description"] = description
        if attendees:
            body["attendees"] = [{"email": a} for a in attendees]
        made = self._api(credential, "POST", params={"sendUpdates": "all"}, body=body)
        return str(made["id"])

    def respond(self, credential: str, event_id: str, response: Response) -> None:
        """Answer as the account: patch its own entry in the attendee list."""
        path = f"/{quote(event_id, safe='')}"
        attendees = self._api(credential, "GET", path).get("attendees") or []
        if not any(a.get("self") for a in attendees):
            raise ProviderError("this account is not invited to that event")
        for attendee in attendees:
            if attendee.get("self"):
                attendee["responseStatus"] = response
        self._api(
            credential,
            "PATCH",
            path,
            params={"sendUpdates": "all"},
            body={"attendees": attendees},
        )

    def update(  # noqa: PLR0913, PLR0917 -- an event's own fields
        self,
        credential: str,
        event_id: str,
        title: str | None,
        start: str | None,
        end: str | None,
        description: str | None,
    ) -> None:
        """Patch the fields that are not None; attendees are told."""
        body: dict[str, Any] = {}
        if title is not None:
            body["summary"] = title
        if start is not None:
            body["start"] = _time(start)
        if end is not None:
            body["end"] = _time(end)
        if description is not None:
            body["description"] = description
        self._api(
            credential,
            "PATCH",
            f"/{quote(event_id, safe='')}",
            params={"sendUpdates": "all"},
            body=body,
        )
