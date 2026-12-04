"""Wake summaries: what the routines did about the fires a sleep made them miss.

When the clock jumps past fires (a laptop waking), the loop records one summary,
"Slept 9h: ran 4, skipped 3", for Home's Done section. Summaries are kept in the
store's settings as one small JSON list, newest last, so a restart still shows them.
"""

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from ea.store import Store

KEY = "wake_summaries"
KEPT = 20


@dataclass(frozen=True)
class WakeSummary:
    """One wake: how long the clock jumped and what became of the missed fires."""

    at: str
    slept_seconds: int
    ran: int
    skipped: int

    @property
    def gist(self) -> str:
        """The line Home shows, like `Slept 9h: ran 4, skipped 3`."""
        return (
            f"Slept {_span(self.slept_seconds)}: ran {self.ran}, skipped {self.skipped}"
        )


def _span(seconds: int) -> str:
    minutes = max(seconds // 60, 1)
    if minutes < 60:  # noqa: PLR2004 -- minutes in an hour
        return f"{minutes}m"
    hours, rest = divmod(minutes, 60)
    return f"{hours}h" if rest < 30 else f"{hours}h{rest}m"  # noqa: PLR2004


class WakeSummaries:
    """Records wake summaries and lists the recent ones."""

    def __init__(self, store: Store) -> None:
        """Keep summaries in `store`."""
        self._store = store

    def record(self, slept: timedelta, ran: int, skipped: int) -> WakeSummary:
        """Save one summary, dropping the oldest past `KEPT`."""
        summary = WakeSummary(
            self._store.now().isoformat(), int(slept.total_seconds()), ran, skipped
        )
        kept = [*self._all(), summary][-KEPT:]
        self._store.set_setting(KEY, json.dumps([asdict(s) for s in kept]))
        return summary

    def recent(self, since: datetime | None = None) -> list[WakeSummary]:
        """The summaries, newest first; only those from `since` on when given."""
        found = [s for s in self._all() if since is None or s.at >= since.isoformat()]
        return list(reversed(found))

    def _all(self) -> list[WakeSummary]:
        raw = self._store.setting(KEY)
        return [WakeSummary(**item) for item in json.loads(raw)] if raw else []
