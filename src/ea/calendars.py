"""The calendar provider interface, and a fake provider behind it.

Like `ea.mail`: a provider takes the credential the daemon hands it for one call and does
the work; nothing else holds the credential. The Google adapter (`ea.gcal`) plugs in behind
the same interface. Times are ISO 8601 strings with an offset, or a bare date for an
all-day event. `ProviderError` is shared with mail.
"""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal, Protocol

from ea.mail import ProviderError

Response = Literal["accepted", "declined", "tentative"]
RESPONSES: tuple[Response, ...] = ("accepted", "declined", "tentative")


@dataclass(frozen=True)
class CalendarEvent:
    """An event. `description` is outside text: wrap it before an agent sees it.

    `response` is the account's own answer to an invitation (`needsAction`, `accepted`,
    `declined`, `tentative`), None when the account was not invited. `updated` changes
    whenever the event does, for a poller (#152) to tell what is new. `cancelled` is the
    provider's own word that the event was deleted: `get` still answers for it (Google
    keeps a deleted event as `status: "cancelled"`), `list_events` leaves it out.
    """

    id: str
    title: str
    start: str
    end: str
    attendees: tuple[str, ...] = ()
    description: str = ""
    location: str = ""
    response: str | None = None
    updated: str = ""
    cancelled: bool = False


@dataclass(frozen=True)
class NewEvent:
    """What `create` is given: an event's own fields."""

    title: str
    start: str
    end: str
    attendees: tuple[str, ...] = ()
    description: str = ""


@dataclass(frozen=True)
class EventChanges:
    """What `update` is given: the fields to change; None leaves one as it is."""

    title: str | None = None
    start: str | None = None
    end: str | None = None
    description: str | None = None


class CalendarProvider(Protocol):
    """What every calendar provider does, for the credential it is handed.

    The calendar is the account's own (its primary one).
    """

    def list_events(
        self, credential: str, start: str, end: str, limit: int
    ) -> list[CalendarEvent]:
        """Events overlapping `start`..`end`, earliest first, at most `limit`."""
        ...

    def get(self, credential: str, event_id: str) -> CalendarEvent:
        """One event."""
        ...

    def create(self, credential: str, event: NewEvent) -> str:
        """Make an event, inviting its attendees; return its id."""
        ...

    def respond(self, credential: str, event_id: str, response: Response) -> None:
        """Answer an invitation as the account."""
        ...

    def update(self, credential: str, event_id: str, changes: EventChanges) -> None:
        """Change the fields that are not None."""
        ...


def _instant(value: str) -> datetime:
    """`value` as a point in time (a bare date is midnight, UTC)."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


@dataclass
class FakeCalendarProvider:
    """A calendar in memory. It accepts only `credential` when one is set.

    `seen` lists the credentials it was handed, so a test can show the value reached it.
    """

    events: list[CalendarEvent] = field(default_factory=list)
    credential: str | None = None
    seen: list[str] = field(default_factory=list)
    down: ProviderError | None = None  # when set, every call fails with it

    def _check(self, credential: str) -> None:
        self.seen.append(credential)
        if self.down is not None:
            raise self.down
        if self.credential is not None and credential != self.credential:
            raise ProviderError("the provider rejected the credential", "auth")

    def _find(self, event_id: str) -> int:
        for i, event in enumerate(self.events):
            if event.id == event_id:
                return i
        raise ProviderError(f"no event {event_id}", "not_found")

    def list_events(
        self, credential: str, start: str, end: str, limit: int
    ) -> list[CalendarEvent]:
        """Events that overlap the window, earliest first."""
        self._check(credential)
        lo, hi = _instant(start), _instant(end)
        inside = [
            e
            for e in self.events
            if _instant(e.start) < hi and _instant(e.end) > lo and not e.cancelled
        ]
        inside.sort(key=lambda e: _instant(e.start))
        return inside[:limit]

    def get(self, credential: str, event_id: str) -> CalendarEvent:
        """The event with `event_id`."""
        self._check(credential)
        return self.events[self._find(event_id)]

    def create(self, credential: str, event: NewEvent) -> str:
        """Keep a new event."""
        self._check(credential)
        made = f"evt-new-{len(self.events) + 1}"
        self.events.append(
            CalendarEvent(
                made,
                event.title,
                event.start,
                event.end,
                event.attendees,
                event.description,
                response=None,
            )
        )
        return made

    def respond(self, credential: str, event_id: str, response: Response) -> None:
        """Record the answer on an event the account was invited to."""
        self._check(credential)
        i = self._find(event_id)
        if self.events[i].response is None:
            raise ProviderError("the account is not invited to this event")
        self.events[i] = replace(self.events[i], response=response)

    def update(self, credential: str, event_id: str, changes: EventChanges) -> None:
        """Change the fields given."""
        self._check(credential)
        i = self._find(event_id)
        event = self.events[i]
        self.events[i] = replace(
            event,
            title=event.title if changes.title is None else changes.title,
            start=event.start if changes.start is None else changes.start,
            end=event.end if changes.end is None else changes.end,
            description=(
                event.description
                if changes.description is None
                else changes.description
            ),
        )
