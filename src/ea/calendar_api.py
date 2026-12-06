"""The daemon's calendar routes: a credentialed call, run here, for an agent.

The same pattern as `ea.mail_api`. Reads use the account's Google `read` token, verbs
that change a calendar its `act` token. An event's description is outside text: it is
wrapped as untrusted on every read path.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ea.api_common import refuse
from ea.calendars import (
    RESPONSES,
    CalendarEvent,
    CalendarProvider,
    EventChanges,
    NewEvent,
)
from ea.credentials import Credentials
from ea.features import Features
from ea.google import Access, token_secret
from ea.provider_api import REFUSALS, refusal
from ea.tokens import AgentSession
from ea.untrusted import mark, wrap_untrusted

WEEK = timedelta(days=7)  # a list with no window looks this far ahead
_DATE_LENGTH = len("2026-12-07")


class EventOut(BaseModel):
    """An event. `description` only when asked for, wrapped as untrusted."""

    id: str
    title: str
    start: str
    end: str
    attendees: list[str]
    location: str
    response: str | None
    updated: str
    description: str | None = None
    next_offset: int | None = None


class EventNew(BaseModel):
    """A new event on `account`'s calendar."""

    account: str
    title: str
    start: str
    end: str
    attendees: list[str] = []
    description: str = ""


class EventRespond(BaseModel):
    """`account`'s answer to the invitation to `event_id`."""

    account: str
    event_id: str
    response: str


class EventChange(BaseModel):
    """The fields to change on `event_id`; absent ones stay."""

    account: str
    event_id: str
    title: str | None = None
    start: str | None = None
    end: str | None = None
    description: str | None = None


class EventIdOut(BaseModel):
    """The id of the event that was made."""

    id: str


def _when(value: str, field: str, *, date_ok: bool) -> str:
    """`value` if it is an ISO time with an offset (or a date, when `date_ok`), else 422."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise refuse(422, f"{field} is not an ISO 8601 time: {value!r}") from None
    if len(value) == _DATE_LENGTH and date_ok:
        return value
    if parsed.tzinfo is None:
        raise refuse(422, f"{field} needs a UTC offset, like 2026-12-07T09:00:00-05:00")
    return value


def _more(account: str, event_id: str) -> Callable[[int], str]:
    """The command that reads an event's description from an offset."""
    return lambda at: f"ea calendar show {event_id} --account {account} --offset {at}"


def _out(
    event: CalendarEvent,
    source: str,
    more: Callable[[int], str] | None,
    offset: int = 0,
) -> EventOut:
    """`event` as the API shows it: title and location marked, and with `more`, its description wrapped from `offset`."""
    out = EventOut(
        id=event.id,
        title=mark(event.title, source),
        start=event.start,
        end=event.end,
        attendees=list(event.attendees),
        location=mark(event.location, source) if event.location else "",
        response=event.response,
        updated=event.updated,
    )
    if more is not None and event.description:
        wrapped = wrap_untrusted(
            event.description, source, offset=max(0, offset), more=more
        )
        out.description = wrapped.text
        out.next_offset = wrapped.next_offset
    return out


def calendar_router(
    credentials: Credentials,
    provider: CalendarProvider,
    session_dependency: Callable[..., AgentSession],
    features: Features,
    clock: Callable[[], datetime],
) -> APIRouter:
    """Routes for `ea calendar`, run through `provider`; refused while calendar is not on.

    A list with no window runs from `clock()` for a week.
    """
    router = APIRouter(
        prefix="/agent/calendar", dependencies=[Depends(features.gate("calendar"))]
    )

    def run[T](
        session: AgentSession,
        account: str,
        access: Access,
        verb: str,
        call: Callable[[str], T],
    ) -> T:
        """`call` with the account's token, refusals mapped to their routes' answers."""
        try:
            return credentials.use(
                session.agent, token_secret(account, access), verb, call
            )
        except REFUSALS as error:
            raise refusal(error) from error

    @router.get("/list", response_model=list[EventOut])
    def list_events(  # noqa: PLR0913, PLR0917 -- query parameters of one route
        account: str,
        session: Annotated[AgentSession, Depends(session_dependency)],
        start: str = "",
        end: str = "",
        limit: int = 20,
        descriptions: bool = False,
    ) -> list[EventOut]:
        now = clock()
        window = (
            _when(start or now.isoformat(timespec="seconds"), "from", date_ok=False),
            _when(
                end or (now + WEEK).isoformat(timespec="seconds"), "to", date_ok=False
            ),
        )
        found = run(
            session,
            account,
            "read",
            "calendar list",
            lambda credential: provider.list_events(credential, *window, limit),
        )
        return [
            _out(
                e,
                f"calendar {account} {e.id}",
                _more(account, e.id) if descriptions else None,
            )
            for e in found
        ]

    @router.get("/show", response_model=EventOut)
    def show(
        account: str,
        event_id: str,
        session: Annotated[AgentSession, Depends(session_dependency)],
        offset: int = 0,
    ) -> EventOut:
        event = run(
            session,
            account,
            "read",
            "calendar show",
            lambda credential: provider.get(credential, event_id),
        )
        return _out(
            event,
            f"calendar {account} {event_id}",
            _more(account, event_id),
            offset,
        )

    @router.post("/create", response_model=EventIdOut)
    def create(
        body: EventNew,
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> EventIdOut:
        start = _when(body.start, "start", date_ok=True)
        end = _when(body.end, "end", date_ok=True)
        made = run(
            session,
            body.account,
            "act",
            "calendar create",
            lambda credential: provider.create(
                credential,
                NewEvent(
                    body.title, start, end, tuple(body.attendees), body.description
                ),
            ),
        )
        return EventIdOut(id=made)

    @router.post("/respond", status_code=204)
    def respond(
        body: EventRespond,
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> None:
        answer = next((r for r in RESPONSES if r == body.response), None)
        if answer is None:
            raise refuse(422, f"response is one of {', '.join(RESPONSES)}")
        run(
            session,
            body.account,
            "act",
            "calendar respond",
            lambda credential: provider.respond(credential, body.event_id, answer),
        )

    @router.post("/update", status_code=204)
    def update(
        body: EventChange,
        session: Annotated[AgentSession, Depends(session_dependency)],
    ) -> None:
        changes: dict[str, Any] = {
            "start": body.start and _when(body.start, "start", date_ok=True),
            "end": body.end and _when(body.end, "end", date_ok=True),
        }
        if all(v is None for v in (body.title, body.description, *changes.values())):
            raise refuse(
                422, "nothing to change: give --title, --start, --end or --description"
            )
        run(
            session,
            body.account,
            "act",
            "calendar update",
            lambda credential: provider.update(
                credential,
                body.event_id,
                EventChanges(
                    body.title, changes["start"], changes["end"], body.description
                ),
            ),
        )

    return router
