"""What a failed routine run leads to: a retry, a Needs-you card, an auto-pause.

A run fails when it crashes, hits a cap, ends in error or without finishing, or a
command job's script fails or times out. A rate-limit deferral is not a failure. Every
failure counts on the routine (`consecutive_failures`); a success resets the count, and
`resume` does.

- A one-shot is retried at 1, 5 and 15 minutes; when the last retry fails too, one card.
- A recurring routine (every, cron, silence or on-signal) is not retried: it waits for
  its next slot. Its second failure in a row raises one card, later failures update that card's count, and the third pauses
  the routine (reason "failed 3", with the multiplication sign), says so on the same
  card and sends a push: a routine that switched itself off is worth a buzz.

The card is a thread-less notice on Home, one per routine (`Ledger.raise_routine_card`),
for run jobs and command jobs alike.
"""

from collections.abc import Callable
from datetime import timedelta

from ea.ledger import Ledger
from ea.push import PushService
from ea.routine_triggers import is_recurring
from ea.routines import Routine, Routines
from ea.store import make_gist

RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
CARD_AT = 2
AUTO_PAUSE_AT = 3
AUTO_PAUSE_REASON = f"failed {AUTO_PAUSE_AT}×"  # noqa: RUF001 -- the ticket's wording


class RoutineFailures:
    """Counts routines' failures and acts on them."""

    def __init__(
        self,
        routines: Routines,
        ledger: Ledger,
        wake: Callable[[], None] = lambda: None,
        push: PushService | None = None,
    ) -> None:
        """Act on `routines`' failures; `wake` makes the loop see a retry just set.

        An auto-pause is pushed (`push`): a routine that went quiet by itself. The other
        cards are not.
        """
        self._routines = routines
        self._ledger = ledger
        self.wake = wake
        self._push = push

    def succeeded(self, routine_id: str) -> None:
        """A run of the routine succeeded: its failures start over."""
        self._routines.note_success(routine_id)

    def failed(self, routine_id: str, why: str, run_id: str | None = None) -> None:
        """A run of the routine failed, for the reason `why`."""
        routine = self._routines.note_failure(routine_id)
        if routine is None:
            return
        count = routine.consecutive_failures
        if is_recurring(routine.trigger):
            self._recurring(routine, count, why, run_id)
        else:
            self._one_shot(routine, count, why, run_id)

    def _recurring(
        self, routine: Routine, count: int, why: str, run_id: str | None
    ) -> None:
        if count < CARD_AT:
            return
        gist = f"Routine {routine.name} failed {count}× in a row: {why}"  # noqa: RUF001
        if count >= AUTO_PAUSE_AT and self._routines.auto_pause(
            routine, AUTO_PAUSE_REASON
        ):
            gist = f"Routine {routine.name} paused, it {AUTO_PAUSE_REASON}: {why}"
            if self._push is not None:
                self._push.heads_up(
                    "Routine paused", make_gist(gist), urgent=True, url="#/home"
                )
        self._card(routine, gist, count, run_id)

    def _one_shot(
        self, routine: Routine, count: int, why: str, run_id: str | None
    ) -> None:
        if count <= len(RETRY_DELAYS):
            if self._routines.schedule_retry(routine, RETRY_DELAYS[count - 1]):
                self.wake()
            return
        gist = f"Routine {routine.name} failed after {len(RETRY_DELAYS)} retries: {why}"
        self._card(routine, gist, count, run_id)

    def _card(
        self, routine: Routine, gist: str, count: int, run_id: str | None
    ) -> None:
        self._ledger.raise_routine_card(
            routine.owner, routine.id, make_gist(gist), count, run_id=run_id
        )
