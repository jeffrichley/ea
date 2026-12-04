"""Delivering a routine run's result to the routine's output.

A run that finishes its task has "ran"; its result reaching the output is a separate
fact, kept on the run as `delivery`:

- `delivered`: posted as an item, in the standing thread or in a thread opened for it.
- `quiet`: the run was closed `--quiet` (nothing to report), so nothing was posted and no thread opened.
- `none`: the routine's output is none.
- `error`: the output could not be written; `delivery_error` says why. A run that
  never finished its task has no delivery at all.

A standing thread that no longer exists is re-created with the same title, and an
event in it says so.
"""

import logging
from collections.abc import Callable
from typing import Any

from ea.ledger import Ledger, Task
from ea.outcomes import DELIVERED, ERROR, NONE, QUIET
from ea.routine_jobs import NewThreadOutput, NoOutput, ThreadOutput
from ea.routines import Routine, Routines
from ea.store import Item, Store, make_gist

log = logging.getLogger(__name__)

Append = Callable[[str, str, str, dict[str, Any], str], Item]


class Delivery:
    """Puts finished routine runs' results where their routines say."""

    def __init__(
        self, store: Store, routines: Routines, ledger: Ledger, append: Append
    ) -> None:
        """Deliver through `append(thread, type, gist, body, author)`, which saves an item."""
        self._store = store
        self._routines = routines
        self._ledger = ledger
        self._append = append

    def deliver(self, task: Task, run_id: str) -> None:
        """Deliver the result of the run on `task`, and record how that went."""
        routine = self._routines.get(task.routine_id) if task.routine_id else None
        if routine is None:
            return
        done = self._ledger.require(task.id)
        self.deliver_text(routine, done.result_gist or "", run_id, quiet=done.quiet)

    def deliver_text(
        self, routine: Routine, text: str, run_id: str, *, quiet: bool = False
    ) -> None:
        """Deliver `text` as the result of `run_id`; blank text is quiet, as `quiet` is."""
        gist = text.strip()
        try:
            outcome = self._post(routine, gist, run_id, quiet or not gist)
        except Exception as error:
            log.exception("routine %s: output failed", routine.id)
            self._ledger.set_delivery(
                run_id, ERROR, make_gist(f"{type(error).__name__}: {error}")
            )
            return
        self._ledger.set_delivery(run_id, outcome)

    def _post(self, routine: Routine, gist: str, run_id: str, quiet: bool) -> str:
        output = routine.output
        if isinstance(output, NoOutput):
            return NONE
        if quiet:
            return QUIET
        if isinstance(output, ThreadOutput):
            thread_id = self._standing_thread(routine, output)
        elif isinstance(output, NewThreadOutput):
            thread_id = self._store.create_thread(routine.name, routine.owner).id
        else:  # pragma: no cover - every output type is handled above
            return NONE
        body = {"text": gist, "routine": routine.id, "run": run_id}
        self._append(thread_id, "message", make_gist(gist), body, routine.owner)
        return DELIVERED

    def _standing_thread(self, routine: Routine, output: ThreadOutput) -> str:
        """The standing thread's id, re-creating it (with an event) if it is gone."""
        if self._store.get_thread(output.thread_id) is not None:
            return output.thread_id
        thread = self._store.create_thread(output.title or routine.name, routine.owner)
        self._routines.set_output(
            routine, ThreadOutput(thread_id=thread.id, title=thread.title)
        )
        self._append(
            thread.id,
            "event",
            make_gist(
                f"{routine.name}: this thread was re-created, the old one was gone"
            ),
            {"kind": "thread_recreated", "routine": routine.id},
            "daemon",
        )
        return thread.id
