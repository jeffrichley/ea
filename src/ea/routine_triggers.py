"""Routine triggers: when a routine fires, and what it does about fires it missed.

A trigger is a small pydantic model tagged by `type`, stored as JSON and looked up in
`TRIGGERS`, so a new trigger is one class and one registry entry; the table and the
loop do not change. `next_slot` is the one place a trigger and active hours meet.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from enum import StrEnum
from itertools import pairwise
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cronsim import CronSim, CronSimError
from fastapi import HTTPException
from pydantic import BaseModel, Field

from ea.api_common import refuse
from ea.signals import require_filter
from ea.store import TriggerType
from ea.timeutil import system_timezone


class AtTrigger(BaseModel):
    """Fires once, at a time."""

    type: Literal[TriggerType.AT] = TriggerType.AT
    at: datetime

    def first_fire(self, now: datetime) -> datetime | None:  # noqa: ARG002 - the shared shape
        """When it fires first."""
        return self.at

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:  # noqa: ARG002 - the shared shape
        """When it fires after the fire for `fired`: never, it is a one-shot."""
        return None


MIN_INTERVAL = timedelta(minutes=15)  # a run job with no check wakes a model
MIN_CHEAP_INTERVAL = timedelta(minutes=1)  # a script, a reminder or a check costs none


def too_often(floor: timedelta, flag: str) -> HTTPException:
    """The refusal for a schedule faster than `floor`, saying what may go faster."""
    if floor == MIN_INTERVAL:
        return refuse(
            422,
            f"a run job with no check repeats at most every 15 minutes: fix `{flag}`; "
            "a `--command`, a `--remind` or a routine with `--check` may repeat "
            "every minute",
        )
    return refuse(422, f"a routine repeats at most every minute: fix `{flag}`")


DEFAULT_CHECK_AT = "09:00"
SLOT_SCAN_LIMIT = 2000  # slots looked at for one inside the active hours
_INTERVAL = re.compile(r"(\d+)([smhd])")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def parse_interval(text: str, flag: str = "--every") -> timedelta:
    """An interval like `30m`, `2h` or `1d`; refuse anything else."""
    match = _INTERVAL.fullmatch(text.strip())
    if match is None:
        raise refuse(422, f"an interval looks like `30m`, `2h` or `1d`: fix `{flag}`")
    return timedelta(**{_UNITS[match.group(2)]: int(match.group(1))})


def _zone(tz: str | None) -> ZoneInfo:
    if tz is None:
        return system_timezone()
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise refuse(
            422, f"no timezone {tz}: pass a name like `--tz Europe/London`"
        ) from None


class EveryTrigger(BaseModel):
    """Fires on a fixed interval, counted from the moment it was added."""

    type: Literal[TriggerType.EVERY] = TriggerType.EVERY
    every: timedelta
    tz: str | None = None

    def zone(self) -> ZoneInfo:
        """The zone active hours are read in: the system's."""
        return _zone(self.tz)

    def first_fire(self, now: datetime) -> datetime | None:
        """One interval from now."""
        return now + self.every

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:
        """The first slot on the interval after both `fired` and `now`."""
        after = max(fired, now)
        elapsed = (after - fired) // self.every
        return fired + (elapsed + 1) * self.every


class CronTrigger(BaseModel):
    """Fires by a five-field cron expression, read on the wall clock of a timezone.

    The system timezone unless `tz` pins one. A slot the clocks skip (spring) fires
    once, at the shifted time; a slot they repeat (autumn) fires at its first pass.
    """

    type: Literal[TriggerType.CRON] = TriggerType.CRON
    expr: str
    tz: str | None = None

    def zone(self) -> ZoneInfo:
        """The zone the expression is read in."""
        return _zone(self.tz)

    def check(self, floor: timedelta = MIN_INTERVAL) -> None:
        """Refuse an expression that is not cron, or that fires oftener than `floor`."""
        try:
            CronSim(self.expr, datetime(2026, 1, 1))
        except CronSimError:
            raise refuse(
                422, f"`{self.expr}` is not a cron expression: fix `--cron`"
            ) from None
        self.zone()
        slots = []
        after = datetime(2026, 1, 1, tzinfo=UTC)
        for _ in range(10):
            slot = self.next_fire(after, after)
            assert slot is not None
            slots.append(slot)
            after = slot
        gaps = [b - a for a, b in pairwise(slots)]
        if min(gaps) < floor:
            raise too_often(floor, "--cron")

    def first_fire(self, now: datetime) -> datetime | None:
        """The first slot after now."""
        return self.next_fire(now, now)

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:
        """The first slot after both `fired` and `now`."""
        after = max(fired, now)
        zone = self.zone()
        # Walk the wall clock, from before `after` so a slot in a skipped hour (which
        # fires later than its wall time) is still seen; keep the first one past it.
        wall = after.astimezone(zone).replace(tzinfo=None) - timedelta(hours=3)
        for wall_slot in CronSim(self.expr, wall):
            slot = wall_slot.replace(tzinfo=zone).astimezone(UTC)
            if slot > after:
                return slot
        return None  # unreachable: CronSim yields for good


class ActiveHours(BaseModel):
    """A daily window, `HH:MM` to `HH:MM`, that may wrap midnight; fires outside it move."""

    start: str
    end: str
    tz: str | None = None

    def _bounds(self) -> tuple[time, time]:
        try:
            return time.fromisoformat(self.start), time.fromisoformat(self.end)
        except ValueError:
            raise refuse(
                422, "active hours look like `09:00-17:00`: fix `--hours`"
            ) from None

    def check(self) -> None:
        """Refuse hours that cannot be read or are empty."""
        start, end = self._bounds()
        _zone(self.tz)
        if start == end:
            raise refuse(
                422, "active hours start and end at different times: fix `--hours`"
            )

    def contains(self, moment: datetime, fallback: ZoneInfo) -> bool:
        """Whether `moment` falls inside the window, read in `tz` (else `fallback`)."""
        start, end = self._bounds()
        wall = moment.astimezone(_zone(self.tz) if self.tz else fallback).time()
        if start < end:
            return start <= wall < end
        return wall >= start or wall < end


def parse_hours(text: str, tz: str | None = None) -> ActiveHours:
    """Active hours from `09:00-17:00`."""
    start, _, end = text.partition("-")
    hours = ActiveHours(start=start.strip(), end=end.strip(), tz=tz)
    hours.check()
    return hours


class OnSignal(BaseModel):
    """Fires when a signal arrives, once for all that arrive within a minute.

    It has no time of its own: `next_fire_at` is set when the first signal of a burst
    is gathered (see `ea.signals`), and the routine stays active between bursts.
    """

    type: Literal[TriggerType.ON] = TriggerType.ON
    on: str
    filter: dict[str, str] = Field(default_factory=dict)

    def first_fire(self, now: datetime) -> datetime | None:  # noqa: ARG002 - the shared shape
        """When it fires first: when a signal arrives, so no time yet."""
        return None

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:  # noqa: ARG002 - the shared shape
        """When it fires after a fire: when the next signal arrives, so no time yet."""
        return None


class SilenceTrigger(BaseModel):
    """Fires at a check time when nothing matching has happened for the whole window.

    "Matching" is a signal type (`silence`) and a `filter` on its subject, as for
    `OnSignal`. The routine keeps when the silence began (`silent_since`, a column):
    when it was added, when a matching signal last arrived (`Signals.record` resets it),
    or when it last fired. Its times are the daily `check_at` wall-clock times in a
    timezone; at each, the loop fires it only if `window` has passed since the silence
    began (`Routines.silent`), so it fires once per window and a missed check follows the
    routine's catch-up policy like any schedule.
    """

    type: Literal[TriggerType.SILENCE] = TriggerType.SILENCE
    silence: str
    filter: dict[str, str] = Field(default_factory=dict)
    window: timedelta
    check_at: list[str] = Field(default_factory=lambda: [DEFAULT_CHECK_AT])
    tz: str | None = None

    def zone(self) -> ZoneInfo:
        """The zone the check times are read in."""
        return _zone(self.tz)

    def times(self) -> list[time]:
        """The check times of the day, earliest first; refuse one that is not `HH:MM`."""
        try:
            parsed = {time.fromisoformat(t) for t in self.check_at}
        except ValueError:
            raise refuse(
                422, "check times look like `09:00,17:30`: fix `--check-at`"
            ) from None
        if not parsed or any(t.second or t.microsecond or t.tzinfo for t in parsed):
            raise refuse(422, "check times look like `09:00,17:30`: fix `--check-at`")
        return sorted(parsed)

    def check(self) -> None:
        """Refuse a silence that cannot be watched: bad window, signal, filter or times."""
        if self.window <= timedelta(0):
            raise refuse(422, "a silence lasts more than zero: lengthen `--for`")
        require_filter(self.silence, self.filter)
        self.times()
        self.zone()

    def first_fire(self, now: datetime) -> datetime | None:
        """The first check time after now."""
        return self.next_fire(now, now)

    def next_fire(self, fired: datetime, now: datetime) -> datetime | None:
        """The first check time after both `fired` and `now`."""
        after = max(fired, now)
        zone = self.zone()
        day = after.astimezone(zone).date()
        for offset in range(0, 3):  # today, tomorrow, and one more for a skipped hour
            for at in self.times():
                wall = datetime.combine(day + timedelta(days=offset), at)
                slot = wall.replace(tzinfo=zone).astimezone(UTC)
                if slot > after:
                    return slot
        return None  # unreachable: the times repeat every day


def parse_check_at(text: str) -> list[str]:
    """Read `--check-at`: times like `09:00,17:30`."""
    return [t.strip() for t in text.split(",") if t.strip()]


class CatchUpPolicy(StrEnum):
    """What a routine does about the fires it missed."""

    ONCE = "once"
    SKIP = "skip"


class CatchUp(BaseModel):
    """What a routine does about fires it missed (the machine slept or the daemon was off).

    `once` runs one catch-up for all the fires missed; `skip` runs none. With
    `stale_after`, a missed fire that long overdue is skipped under either policy. A
    one-shot ignores all of this: it always runs.
    """

    policy: CatchUpPolicy = CatchUpPolicy.ONCE
    stale_after: timedelta | None = None

    def runs(self, late_by: timedelta) -> bool:
        """Whether a catch-up run is made for a missed fire that is `late_by` overdue."""
        if self.policy == CatchUpPolicy.SKIP:
            return False
        return self.stale_after is None or late_by <= self.stale_after


MISSED_AFTER = timedelta(minutes=5)  # later than this, a fire was missed, not just late
MISSED_SCAN_LIMIT = 5000  # slots counted for one missed stretch


@dataclass(frozen=True)
class Missed:
    """The fires a due routine missed: how many, and how overdue the latest is."""

    count: int
    late_by: timedelta


Trigger = AtTrigger | EveryTrigger | CronTrigger | SilenceTrigger | OnSignal
TRIGGERS: dict[str, type[Trigger]] = {
    TriggerType.AT: AtTrigger,
    TriggerType.EVERY: EveryTrigger,
    TriggerType.CRON: CronTrigger,
    TriggerType.SILENCE: SilenceTrigger,
    TriggerType.ON: OnSignal,
}


def is_repeating(trigger: Trigger) -> bool:
    """Whether the trigger fires again on a schedule: every, cron, silence (not a signal)."""
    return isinstance(trigger, EveryTrigger | CronTrigger | SilenceTrigger)


def is_recurring(trigger: Trigger) -> bool:
    """Whether the routine goes on after a run: anything but a one-shot.

    Unlike `is_repeating`, a signal counts: a failed run of an on-signal routine is
    not retried, it waits for the next signal.
    """
    return not isinstance(trigger, AtTrigger)


def next_slot(
    trigger: Trigger,
    hours: ActiveHours | None,
    fired: datetime,
    now: datetime,
    *,
    inclusive: bool = False,
) -> datetime | None:
    """The slot after `fired` and `now` that is inside the active hours, or None.

    With `inclusive`, `fired` is itself a slot and counts if it is inside the hours.

    None is also the answer for a one-shot, and for a schedule that never meets the
    hours within a generous look ahead.
    """
    slot = fired if inclusive else trigger.next_fire(fired, now)
    if hours is None or isinstance(trigger, AtTrigger | OnSignal):
        return slot
    zone = trigger.zone()
    for _ in range(SLOT_SCAN_LIMIT):
        if slot is None or hours.contains(slot, zone):
            return slot
        slot = trigger.next_fire(slot, slot)
    return None
