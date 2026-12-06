"""Signals: records that something changed inside ea, which routines can fire on.

A **signal** is one row in the daemon store: a type (`task.done`, `item.message`; the
Integrations spec adds `mail.received` through `record`), a subject that a routine's
filter matches on, and a gist for the run it wakes. The ledger records `task.*`
signals as tasks change, the session manager's observer records `item.<type>`, and the
loop records `task.overdue` (`sweep_overdue`).

A `silence` routine does not gather: a matching signal only restarts its window
(`silent_since`).

An `on <signal>` routine gathers signals in its **inbox**. The first one matching opens a
window of `GATHER_SECONDS` (the routine's `next_fire_at`); when the loop fires the routine
it gets every signal gathered, in one run (`take`).

Two guards keep loops out. A signal remembers the routine whose run caused it (the run
that made the change), and that routine never gathers it. A signal also has a depth: one
more than the depth of the run that caused it (0 for a run no signal started). Signals
deeper than the cap (setting `depth_cap`, 3 unless set; one setting, shared later with
ledger chains) are not run: `take` hands them back to the loop, which raises a
Needs-you card.

Who caused a signal is read from the acting session's task, which the API marks for the
request (`Signals.acting`); for a task's own signals with no session acting, from the
task itself.
"""

import contextlib
import contextvars
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa

from ea.api_common import refuse
from ea.store import (
    ACTIVE,
    Store,
    TriggerType,
    make_gist,
    routines_table,
    signal_inbox_table,
    signals_table,
    tasks_table,
)
from ea.timeutil import iso
from ea.untrusted import mark

if TYPE_CHECKING:
    from ea.ledger import Ledger, Task
    from ea.store import Item

GATHER_SECONDS = 60.0
DEFAULT_DEPTH_CAP = 3
DEPTH_CAP_SETTING = "depth_cap"
KEEP_DAYS = 14

TASK_FIELDS = ("task", "name", "assignee", "requester", "thread", "status")
ITEM_FIELDS = ("thread", "author", "item")
TASK_SIGNALS = (
    "task.created",
    "task.assigned",
    "task.done",
    "task.blocked",
    "task.overdue",
)
FEATURE_SIGNALS = ("feature.changed",)
FEATURE_FIELDS = ("feature", "state", "by")
# Signals other modules own (`mail.received`): name -> the subject fields a filter may
# name. A module adds its own here, once, at import.
EXTRA_SIGNALS: dict[str, tuple[str, ...]] = {}
# The subject fields of those signals that hold outside text (a sender, a title): a
# run's brief shows them marked untrusted. Filters still match the raw value.
OUTSIDE_FIELDS: dict[str, tuple[str, ...]] = {}
ITEM_PREFIX = "item."

# The task whose session is making the request being served, if there is one.
_acting: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "acting_task", default=None
)


def set_acting(task_id: str | None) -> None:
    """Mark the rest of this request as done by the session working `task_id`.

    For the API's dependency, which runs in the request's own context; elsewhere use
    `Signals.acting`.
    """
    _acting.set(task_id)


def fields_of(signal: str) -> tuple[str, ...]:
    """The subject fields a filter on this signal may name, or refuse an unknown signal."""
    if signal in TASK_SIGNALS:
        return TASK_FIELDS
    if signal in FEATURE_SIGNALS:
        return FEATURE_FIELDS
    if signal in EXTRA_SIGNALS:
        return EXTRA_SIGNALS[signal]
    if signal.startswith(ITEM_PREFIX) and len(signal) > len(ITEM_PREFIX):
        return ITEM_FIELDS
    raise refuse(
        422,
        f"no signal {signal}: one of {', '.join(TASK_SIGNALS + FEATURE_SIGNALS + tuple(EXTRA_SIGNALS))}, or item.<type> "
        "like item.message",
    )


def require_filter(signal: str, filter_: dict[str, str]) -> None:
    """Refuse a filter that names a field the signal's subject does not have."""
    allowed = fields_of(signal)
    for key in filter_:
        if key not in allowed:
            raise refuse(
                422,
                f"{signal} has no field {key}: filter on {', '.join(allowed)}",
            )


def parse_filter(pairs: list[str]) -> dict[str, str]:
    """Read `key=value` pairs, or refuse one that is not."""
    parsed: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            raise refuse(422, f"--filter is key=value, like assignee=writer: {pair}")
        parsed[key.strip()] = value.strip()
    return parsed


def _matches(have: Any, want: str) -> bool:  # noqa: ANN401 -- a subject value: text or a list of text
    """Whether a subject field has the filter's value: equal, or one of a list (labels)."""
    if isinstance(have, list):
        return want in have
    return bool(have == want)


@dataclass(frozen=True)
class Signal:
    """One recorded signal."""

    seq: int
    id: str
    type: str
    subject: dict[str, Any]
    gist: str
    cause_routine_id: str | None
    depth: int
    created_at: str

    def line(self) -> str:
        """The signal as a line of a run's brief."""
        outside = OUTSIDE_FIELDS.get(self.type, ())
        subject = {
            k: mark(v, f"{self.type} {k}") if k in outside and isinstance(v, str) else v
            for k, v in self.subject.items()
        }
        return f"{self.created_at} {self.type}: {self.gist} {subject}"


def _signal(row: sa.Row[Any]) -> Signal:
    return Signal(**row._mapping)


class Signals:
    """Records signals in the daemon's store and hands them to routines."""

    def __init__(
        self, store: Store, on_match: Callable[[], None] | None = None
    ) -> None:
        """Keep signals in `store`; `on_match` is called when a routine has one to gather."""
        self._store = store
        self._engine = store.engine
        self.on_match = on_match

    # --- who caused it ----------------------------------------------------------

    @staticmethod
    @contextlib.contextmanager
    def acting(task_id: str | None) -> Iterator[None]:
        """Mark that what happens inside is done by the session working `task_id`."""
        mark = _acting.set(task_id)
        try:
            yield
        finally:
            _acting.reset(mark)

    def _context(self, own_task: str | None) -> tuple[str | None, int]:
        """The routine behind the change, and the depth of a signal it makes."""
        task_id = _acting.get() or own_task
        if task_id is None:
            return None, 1
        cause, depth = self._origin(task_id)
        return cause, depth + 1

    def _origin(self, task_id: str) -> tuple[str | None, int]:
        """The routine behind a task, and how deep its chain sits: (None, 0) if none."""
        with self._engine.connect() as conn:
            row = conn.execute(
                sa.select(
                    tasks_table.c.routine_id,
                    tasks_table.c.cause_routine_id,
                    tasks_table.c.signal_depth,
                ).where(tasks_table.c.id == task_id)
            ).first()
        if row is None:
            return None, 0
        return row.routine_id or row.cause_routine_id, row.signal_depth

    def acting_origin(self) -> tuple[str | None, int]:
        """The origin of the session now acting, for a task it creates to inherit."""
        task_id = _acting.get()
        return self._origin(task_id) if task_id else (None, 0)

    # --- recording --------------------------------------------------------------

    def task(self, kind: str, task: "Task") -> Signal:
        """Record that `task` was created, assigned, done, blocked or is overdue."""
        subject = {
            "task": task.id,
            "name": task.name,
            "assignee": task.assignee,
            "requester": task.requester,
            "thread": task.thread_id,
            "status": task.status,
        }
        return self.record(kind, subject, make_gist(task.name), own_task=task.id)

    def item_posted(self, item: "Item") -> Signal:
        """Record that an item was posted, as `item.<type>`."""
        subject = {"thread": item.thread_id, "author": item.author, "item": item.id}
        return self.record(f"{ITEM_PREFIX}{item.type}", subject, item.gist)

    def record(  # noqa: PLR0913 -- a signal is these fields
        self,
        type_: str,
        subject: dict[str, Any],
        gist: str,
        *,
        own_task: str | None = None,
        cause_routine_id: str | None = None,
        depth: int | None = None,
    ) -> Signal:
        """Record a signal, and put it in the inbox of every routine it fires.

        Unless given, the cause and depth come from the acting session's task, else
        `own_task`. A routine that caused the signal is skipped.
        """
        cause, deep = self._context(own_task)
        cause = cause_routine_id or cause
        deep = depth if depth is not None else deep
        now = self._store.now()
        with self._engine.begin() as conn:
            result = conn.execute(
                sa.insert(signals_table).values(
                    id=uuid.uuid4().hex,
                    type=type_,
                    subject=subject,
                    gist=gist,
                    cause_routine_id=cause,
                    depth=deep,
                    created_at=iso(now),
                )
            )
            seq = int(result.lastrowid)
            matched = self._gather(conn, seq, type_, subject, cause)
            row = conn.execute(
                sa.select(signals_table).where(signals_table.c.seq == seq)
            ).one()
        if matched and self.on_match is not None:
            self.on_match()
        return _signal(row)

    def _gather(
        self,
        conn: sa.Connection,
        seq: int,
        type_: str,
        subject: dict[str, Any],
        cause: str | None,
    ) -> bool:
        now = self._store.now()
        listening = conn.execute(
            sa.select(routines_table.c.id, routines_table.c.trigger).where(
                routines_table.c.state == ACTIVE,
                sa.func.json_extract(routines_table.c.trigger, "$.type").in_(
                    (TriggerType.ON, TriggerType.SILENCE)
                ),
            )
        ).all()
        matched = False
        for routine in listening:
            wants = routine.trigger
            if wants.get("on", wants.get("silence")) != type_ or routine.id == cause:
                continue
            if not all(
                _matches(subject.get(k), v) for k, v in wants.get("filter", {}).items()
            ):
                continue
            if wants["type"] == TriggerType.SILENCE:
                # Heard: the silence starts over. Nothing to gather, nothing to wake.
                conn.execute(
                    sa.update(routines_table)
                    .where(routines_table.c.id == routine.id)
                    .values(silent_since=iso(now))
                )
                continue
            matched = True
            conn.execute(
                sa.insert(signal_inbox_table).values(
                    routine_id=routine.id, signal_seq=seq
                )
            )
            # The first signal opens the window; the rest ride in it.
            conn.execute(
                sa.update(routines_table)
                .where(
                    routines_table.c.id == routine.id,
                    routines_table.c.next_fire_at.is_(None),
                )
                .values(next_fire_at=iso(now + timedelta(seconds=GATHER_SECONDS)))
            )
        return matched

    # --- handing them to a routine ----------------------------------------------

    def depth_cap(self) -> int:
        """How deep a signal chain may run: the setting, else 3."""
        kept = self._store.setting(DEPTH_CAP_SETTING)
        return int(kept) if kept and kept.isdigit() else DEFAULT_DEPTH_CAP

    def take(self, routine_id: str) -> tuple[list[Signal], list[Signal]]:
        """Empty the routine's inbox: the signals to run on, and those too deep to run."""
        with self._engine.begin() as conn:
            rows = conn.execute(
                sa.select(signals_table)
                .join(
                    signal_inbox_table,
                    signal_inbox_table.c.signal_seq == signals_table.c.seq,
                )
                .where(signal_inbox_table.c.routine_id == routine_id)
                .order_by(signals_table.c.seq)
            ).all()
            conn.execute(
                sa.delete(signal_inbox_table).where(
                    signal_inbox_table.c.routine_id == routine_id
                )
            )
        cap = self.depth_cap()
        signals = [_signal(r) for r in rows]
        return (
            [s for s in signals if s.depth <= cap],
            [s for s in signals if s.depth > cap],
        )

    def regather(self, routine_id: str) -> None:
        """Open a new window for a routine whose inbox still holds signals."""
        with self._engine.begin() as conn:
            waiting = conn.execute(
                sa.select(signal_inbox_table.c.signal_seq).where(
                    signal_inbox_table.c.routine_id == routine_id
                )
            ).first()
            if waiting is not None:
                due = self._store.now() + timedelta(seconds=GATHER_SECONDS)
                conn.execute(
                    sa.update(routines_table)
                    .where(
                        routines_table.c.id == routine_id,
                        routines_table.c.next_fire_at.is_(None),
                    )
                    .values(next_fire_at=iso(due))
                )

    # --- upkeep, from the loop ---------------------------------------------------

    def sweep(self, ledger: "Ledger") -> None:
        """Record `task.overdue` once for each open task past its due time; drop old rows."""
        now = self._store.now()
        with self._engine.connect() as conn:
            told = {
                r[0]
                for r in conn.execute(
                    sa.select(
                        sa.func.json_extract(signals_table.c.subject, "$.task")
                    ).where(signals_table.c.type == "task.overdue")
                )
            }
        for task in ledger.tasks():
            if task.status in ("done", "cancelled") or task.due is None:
                continue
            if task.id in told or datetime.fromisoformat(task.due) > now:
                continue
            self.task("task.overdue", task)
        cutoff = iso(now - timedelta(days=KEEP_DAYS))
        with self._engine.begin() as conn:
            conn.execute(
                sa.delete(signals_table).where(signals_table.c.created_at < cutoff)
            )

    def list_all(self, type_: str | None = None) -> list[Signal]:
        """Every signal kept, oldest first; only of one type when given."""
        stmt = sa.select(signals_table).order_by(signals_table.c.seq)
        if type_ is not None:
            stmt = stmt.where(signals_table.c.type == type_)
        with self._engine.connect() as conn:
            return [_signal(r) for r in conn.execute(stmt)]
