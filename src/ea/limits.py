"""The subscription's usage limit: what the launcher reported, and whether work must wait.

Every `RateLimit` event is recorded with its window and reset time. A window whose
latest event is `rejected` holds new session work until its reset (or, with no reset
time given, `RETRY_AFTER_SECONDS` after the event); a later event for that window that
is not rejected lifts the hold early. The state is read from the store, so a restarted
daemon still knows. Time comes from the store's injected clock.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

import sqlalchemy as sa

from ea.launcher import RateLimit
from ea.store import Store, rate_limits_table

REJECTED = "rejected"
RETRY_AFTER_SECONDS = 15 * 60
DEFAULT_WINDOW = "unknown"


@dataclass(frozen=True)
class RateLimitRecord:
    """One recorded rate-limit event."""

    id: int
    observed_at: str
    window: str
    status: str
    resets_at: str | None


class UsageLimits:
    """Records rate-limit events and says until when new work has to wait."""

    def __init__(self, store: Store) -> None:
        """Read and write limits through `store`."""
        self._store = store

    def record(self, event: RateLimit) -> None:
        """Save a rate-limit event."""
        with self._store.engine.begin() as conn:
            conn.execute(
                sa.insert(rate_limits_table).values(
                    observed_at=self._store.now().isoformat(),
                    window=event.window or DEFAULT_WINDOW,
                    status=event.status,
                    resets_at=event.resets_at,
                )
            )

    def history(self) -> list[RateLimitRecord]:
        """Every recorded event, oldest first."""
        with self._store.engine.connect() as conn:
            rows = conn.execute(
                sa.select(rate_limits_table).order_by(rate_limits_table.c.id)
            ).all()
        return [RateLimitRecord(**row._mapping) for row in rows]

    def waiting_until(self) -> datetime | None:
        """When the hold ends, or None if no window is rejected right now."""
        now = self._store.now()
        latest: dict[str, RateLimitRecord] = {}
        for record in self.history():
            latest[record.window] = record
        ends = [
            end
            for record in latest.values()
            if record.status == REJECTED
            and (end := self._ends(record)) is not None
            and end > now
        ]
        return max(ends, default=None)

    def _ends(self, record: RateLimitRecord) -> datetime:
        if record.resets_at is not None:
            return datetime.fromisoformat(record.resets_at)
        return datetime.fromisoformat(record.observed_at) + timedelta(
            seconds=RETRY_AFTER_SECONDS
        )
