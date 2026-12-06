"""Calendar signals: the daemon polls each calendar and records what changed.

No model runs here. For every Google account with a read token, the poller lists the next
`WINDOW` of events through the calendar provider and diffs them against the **cursor** it
kept last time (setting `calendar.cursor.<account>`: each event's `updated` stamp and times).

Signals (what an `on calendar.<x>` routine filters on; every subject has `account`,
`event` (the id) and `title`):

- `calendar.added`: an event appeared in the window.
- `calendar.changed`: an event's `updated` stamp moved.
- `calendar.cancelled`: an event that had not ended left the window, and the provider
  says it was deleted (it reads back as cancelled, or not at all). One rescheduled past
  the window still reads back, so it is not cancelled; one that merely ended is not asked.
- `calendar.starting`: an event is about to start. A routine asks by filtering on
  `minutes`, as in `--filter minutes=10`: it hears one signal when the event is that
  many minutes away. Only the minutes some active routine asks for are announced. The
  check runs every tick from the kept cursor (no provider call), so it is on time even
  though polls are minutes apart. All-day events do not start.

The first poll of an account only sets its cursor: events already there are not news. The
description never rides in a signal. A feature that is off polls nothing; an account that
fails (token refused, outage) is skipped with its cursor kept, and the others still poll.
"""

import asyncio
import contextlib
import json
import logging
from datetime import UTC, datetime, timedelta

from ea import signals
from ea.calendars import CalendarEvent, CalendarProvider
from ea.credentials import Credentials, SecretRefusedError
from ea.features import ON, Features
from ea.google import parse_token_name, token_secret
from ea.mail import ProviderError
from ea.routine_triggers import OnSignal
from ea.routines import Routines
from ea.signals import Signals
from ea.store import ACTIVE, Store
from ea.untrusted import mark as mark_untrusted
from ea.vault import VaultError

log = logging.getLogger(__name__)

ADDED = "calendar.added"
CHANGED = "calendar.changed"
CANCELLED = "calendar.cancelled"
STARTING = "calendar.starting"
FIELDS = ("account", "event", "title")
signals.EXTRA_SIGNALS[ADDED] = FIELDS
signals.EXTRA_SIGNALS[CHANGED] = FIELDS
signals.EXTRA_SIGNALS[CANCELLED] = FIELDS
signals.EXTRA_SIGNALS[STARTING] = (*FIELDS, "minutes")
for _type in (ADDED, CHANGED, CANCELLED, STARTING):
    signals.OUTSIDE_FIELDS[_type] = ("title",)

POLL_EVERY = timedelta(minutes=3)  # an account is polled this often
TICK_SECONDS = 30.0  # how often the daemon asks whether a poll or a start is due
WINDOW = timedelta(days=7)  # how far ahead a poll looks
LIMIT = 250  # events a poll looks at

CURSOR_KEY = "calendar.cursor.{}"
STARTED_KEY = "calendar.starting.{}"
POLLED_KEY = "calendar.polled_at"

# An event as the cursor keeps it: id -> [updated, start, end, title].
Seen = dict[str, list[str]]


def _instant(value: str) -> datetime:
    """`value` as a point in time (a bare date is midnight, UTC)."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _is_instant(start: str) -> bool:
    """Whether `start` is a time of day (an all-day event's is a bare date)."""
    return "T" in start


class CalendarPoller:
    """Turns calendar changes into signals, while the calendar feature is on."""

    def __init__(  # noqa: PLR0913, PLR0917 -- the daemon's pieces
        self,
        store: Store,
        signals_: Signals,
        features: Features,
        credentials: Credentials,
        provider: CalendarProvider,
        routines: Routines,
        every: timedelta = POLL_EVERY,
    ) -> None:
        """Poll `provider` every `every` with `credentials`' read tokens; cursors in `store`."""
        self._store = store
        self._signals = signals_
        self._features = features
        self._credentials = credentials
        self._provider = provider
        self._routines = routines
        self._every = every

    async def run_forever(self) -> None:  # pragma: no cover -- the timer
        """Look every `TICK_SECONDS` whether a poll or a start is due, for the daemon's life."""
        while True:
            with contextlib.suppress(Exception):  # one bad pass must not end the timer
                await asyncio.to_thread(self.tick)
            await asyncio.sleep(TICK_SECONDS)

    def tick(self) -> int:
        """One timer pass: poll if due, then announce starts; the signals recorded."""
        return (self.poll_due() or 0) + self.announce_starting()

    def accounts(self) -> list[str]:
        """Every account with a read token in the vault."""
        found = {
            parsed[0]
            for name in self._credentials.names()
            if (parsed := parse_token_name(name)) is not None and parsed[1] == "read"
        }
        return sorted(found)

    def _on(self) -> bool:
        return self._features.get("calendar").state == ON

    def poll_due(self) -> int | None:
        """Poll if the last poll was long enough ago: the signals recorded, else None.

        None also while the feature is off: nothing is asked, so the first tick after it
        turns on polls straight away.
        """
        if not self._on():
            return None
        now = self._store.now()
        last = self._store.setting(POLLED_KEY)
        if last is not None and now - datetime.fromisoformat(last) < self._every:
            return None
        count = self.poll()
        self._store.set_setting(POLLED_KEY, now.isoformat())
        return count

    def poll(self) -> int:
        """Poll every account now (if the feature is on); how many signals were recorded."""
        if not self._on():
            return 0
        try:
            accounts = self.accounts()
        except VaultError as error:
            log.warning("calendar poll: the vault is closed: %s", error)
            return 0
        count = 0
        for account in accounts:
            try:
                count += self._poll_one(account)
            except (ProviderError, SecretRefusedError, VaultError) as error:
                log.warning("calendar poll of %s failed: %s", account, error)
        return count

    def _seen(self, account: str) -> Seen | None:
        raw = self._store.setting(CURSOR_KEY.format(account))
        return None if raw is None else json.loads(raw)

    def _poll_one(self, account: str) -> int:
        now = self._store.now()
        horizon = now + WINDOW
        events = self._credentials.with_value(
            token_secret(account, "read"),
            lambda token: self._provider.list_events(
                token, now.isoformat(), horizon.isoformat(), LIMIT
            ),
        )
        if len(events) >= LIMIT:
            log.warning(
                "calendar poll of %s: a whole page; later events missed", account
            )
        current: Seen = {e.id: [e.updated, e.start, e.end, e.title] for e in events}
        before = self._seen(account)
        count = 0
        if before is not None:
            for event in events:
                if event.id not in before:
                    count += self._record(ADDED, account, event, "New event")
                elif before[event.id][0] != event.updated:
                    count += self._record(CHANGED, account, event, "Changed event")
            for event_id, (_, start, end, title) in before.items():
                if (
                    event_id not in current
                    and _instant(end) > now
                    and self._deleted(account, event_id)
                ):
                    gone = CalendarEvent(event_id, title, start, end)
                    count += self._record(CANCELLED, account, gone, "Cancelled event")
        self._store.set_setting(CURSOR_KEY.format(account), json.dumps(current))
        return count

    def _deleted(self, account: str, event_id: str) -> bool:
        """Whether the provider says `event_id` was deleted: cancelled, or gone."""
        try:
            event = self._credentials.with_value(
                token_secret(account, "read"),
                lambda token: self._provider.get(token, event_id),
            )
        except ProviderError as error:
            if error.kind == "not_found":
                return True
            raise
        return event.cancelled

    def _record(self, type_: str, account: str, event: CalendarEvent, what: str) -> int:
        subject = {"account": account, "event": event.id, "title": event.title}
        title = mark_untrusted(event.title, f"calendar {account} {event.id}")
        self._signals.record(type_, subject, f"{what}: {title} at {event.start}")
        return 1

    def _asked_minutes(self) -> set[int]:
        """The minutes-ahead some active routine on `calendar.starting` filters for."""
        asked: set[int] = set()
        for routine in self._routines.list_all():
            trigger = routine.trigger
            if (
                routine.state == ACTIVE
                and isinstance(trigger, OnSignal)
                and trigger.on == STARTING
                and trigger.filter.get("minutes", "").isdigit()
            ):
                asked.add(int(trigger.filter["minutes"]))
        return asked

    def announce_starting(self) -> int:
        """Record `calendar.starting` for events within a minute count some routine asked for.

        Works from the cursor, so it asks the provider nothing. Each (event, start,
        minutes) is announced once, and only while the event has not started.
        """
        if not self._on():
            return 0
        asked = self._asked_minutes()
        if not asked:
            return 0
        now = self._store.now()
        count = 0
        for account in self.accounts():
            seen = self._seen(account)
            if seen is None:
                continue
            key = STARTED_KEY.format(account)
            raw = self._store.setting(key)
            told: set[str] = set(json.loads(raw)) if raw else set()
            for event_id, (_, start, _end, title) in seen.items():
                if not _is_instant(start):
                    continue
                begins = _instant(start)
                for minutes in sorted(asked):
                    mark = f"{event_id}|{start}|{minutes}"
                    if (
                        mark in told
                        or not begins - timedelta(minutes=minutes) <= now < begins
                    ):
                        continue
                    told.add(mark)
                    self._store.set_setting(key, json.dumps(sorted(told)))
                    subject = {
                        "account": account,
                        "event": event_id,
                        "title": title,
                        "minutes": str(minutes),
                    }
                    self._signals.record(
                        STARTING,
                        subject,
                        f"{mark_untrusted(title, f'calendar {account} {event_id}')}"
                        f" starts in {minutes} minutes",
                    )
                    count += 1
            kept = {m for m in told if m.split("|")[0] in seen}
            if kept != told:
                self._store.set_setting(key, json.dumps(sorted(kept)))
        return count
