"""Wake summaries: what the routines did about the fires a stretch away made them miss.

When the loop finds it was away (a laptop waking, or a daemon restarting), it records one
summary, "Slept 9h: ran 4, skipped 3, failed 1", for Home's Done section. Summaries are kept in
the store's settings as one small JSON list, newest last, so a restart still shows them.

The label is only as sure as what is known. The loop keeps when it last ran, in memory
and in the store. A running loop that finds the clock jumped past `MISSED_AFTER` was
suspended with the machine: "Slept". A loop that has just started reads the stored time
instead: the daemon was not running, and ea cannot say the machine slept, so the word is
"Off". With nothing stored (a first start) the length is the oldest fire it missed.

A fire counts as "ran" once its job was started, as "skipped" when it was dropped on
purpose (catch-up dropped it, or collapsed it into a later run, its previous run was
still going, or its check said nothing to do), and as "failed" when it was due but did not
run for any other reason (its check errored, its job raised as it started, the routine
was paused or removed meanwhile). Every missed fire lands in exactly one of the three, so
the three always add up to the fires that were due. A routine with a check is counted
when the check finishes (`WakeTally`). A run that starts and is lost later is not seen
here: the summary is written when the fires settle.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from ea.store import Store

KEY = "wake_summaries"
LAST_PASS_KEY = "routine_loop_last_pass"
KEPT = 20
RAN = "ran"
SKIPPED = "skipped"
FAILED = "failed"
SLEPT = "slept"
OFF = "off"
_WORDS = {SLEPT: "Slept", OFF: "Off"}


@dataclass(frozen=True)
class WakeSummary:
    """One wake: how long the loop was away and what became of the missed fires."""

    at: str
    slept_seconds: int
    ran: int
    skipped: int
    failed: int = 0
    kind: str = SLEPT

    @property
    def gist(self) -> str:
        """The line Home shows, like `Slept 9h: ran 4, skipped 3, failed 1`.

        The failed count shows only when something failed.
        """
        word = _WORDS[self.kind]
        line = (
            f"{word} {_span(self.slept_seconds)}: ran {self.ran}, "
            f"skipped {self.skipped}"
        )
        return f"{line}, failed {self.failed}" if self.failed else line


@dataclass
class WakeTally:
    """The missed fires of one wake, counted as each settles."""

    kind: str
    ran: int = 0
    skipped: int = 0
    failed: int = 0
    touched: bool = False
    waiting: dict[str, int] = field(default_factory=dict)  # routine id -> fires missed

    def settle(self, count: int, fate: str) -> None:
        """`count` fires were missed; one of them met `fate`, the rest collapsed into it.

        A fate of `RAN` or `FAILED` is the one run started or lost; the others of the
        `count` were folded into it by catch-up, so they are skipped.
        """
        self.touched = True
        ran = 1 if fate == RAN else 0
        failed = 1 if fate == FAILED else 0
        self.ran += ran
        self.failed += failed
        self.skipped += count - ran - failed

    def wait(self, routine_id: str, count: int) -> None:
        """The routine's `count` missed fires wait for its check to say."""
        self.touched = True
        self.waiting[routine_id] = count

    def resolve(self, routine_id: str, fate: str) -> None:
        """The routine's check finished: its fires ran, were skipped, or failed."""
        count = self.waiting.pop(routine_id, None)
        if count is not None:
            self.settle(count, fate)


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

    def record(self, slept: timedelta, tally: WakeTally) -> WakeSummary:
        """Save one summary of `tally`, dropping the oldest past `KEPT`."""
        summary = WakeSummary(
            self._store.now().isoformat(),
            int(slept.total_seconds()),
            tally.ran,
            tally.skipped,
            tally.failed,
            tally.kind,
        )
        kept = [*self._all(), summary][-KEPT:]
        self._store.set_setting(KEY, json.dumps([asdict(s) for s in kept]))
        return summary

    def last_pass(self) -> datetime | None:
        """When the loop last ran, as stored, or None if it never has."""
        raw = self._store.setting(LAST_PASS_KEY)
        return datetime.fromisoformat(raw) if raw else None

    def note_pass(self, when: datetime) -> None:
        """Store when the loop ran, so a restart can tell how long it was off."""
        self._store.set_setting(LAST_PASS_KEY, when.isoformat())

    def recent(self, since: datetime | None = None) -> list[WakeSummary]:
        """The summaries, newest first; only those from `since` on when given."""
        found = [s for s in self._all() if since is None or s.at >= since.isoformat()]
        return list(reversed(found))

    def _all(self) -> list[WakeSummary]:
        raw = self._store.setting(KEY)
        return [WakeSummary(**item) for item in json.loads(raw)] if raw else []
