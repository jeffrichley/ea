"""The session manager: one chat session per thread and holder, and its lifecycle.

A message from the principal queues a turn on its thread's lane (one per thread and
holder). A lane runs one turn at a time, the principal's turns before queued notices,
each through the launcher, resuming the session id kept in the store; the id is saved
the moment a new session announces it. The turn's plain text output is streamed to the
thread's subscribers as deltas and then saved as a message item by the holder. A turn
that crashes is resumed once by its id; one that still fails saves an event item.
`stop` interrupts a lane's current turn. A thread an agent opened has no session until
the principal replies; that first turn's prompt is led by the opener's gist.

Around the turns: a spare Assistant process is kept warm for the next new thread; a
quiet lane is compacted (when its context is large) and then closed after
`idle_seconds`, keeping its id; and session caps (none by default) hold turns back
until a slot is free. Time comes from the injected clock; `sweep` does the idle work and
the daemon calls it on a timer.
"""

import asyncio
import heapq
import itertools
from collections import defaultdict
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from pathlib import Path
from typing import Any

from ea.attachments import StoredAttachment
from ea.launcher import (
    Attachment,
    Launcher,
    RateLimit,
    Result,
    SessionStarted,
    StartRequest,
    TextDelta,
    WarmRequest,
)
from ea.limits import REJECTED, UsageLimits
from ea.store import Item, Store, make_gist
from ea.tokens import AgentSession, TokenRegistry

Publish = Callable[[str, str, dict[str, Any], int | None], None]
Clock = Callable[[], datetime]

SPARE_AGENT = "assistant"
RESUME_PROMPT = (
    "Your last run was interrupted before you finished. Pick up where you left off "
    "and answer the principal's last message; do not repeat what you already did."
)


class Priority(IntEnum):
    """Who a queued turn is for; a lower value is handled first."""

    PRINCIPAL = 0
    NOTICE = 1


@dataclass(frozen=True)
class SessionSettings:
    """The lifecycle's settings; the caps are None (no cap) by default."""

    idle_seconds: int = 15 * 60
    compact_tokens: int = 150_000
    max_sessions: int | None = None
    max_sessions_per_agent: Mapping[str, int] = field(default_factory=dict)
    crash_resumes: int = 1


@dataclass
class _Lane:
    """The state of one thread's session with one holder."""

    thread_id: str
    holder: str
    queue: list[tuple[int, int, str, tuple[Attachment, ...]]] = field(
        default_factory=list
    )
    running: bool = False  # a task owns the lane: a turn, or the idle sweep
    in_turn: bool = False
    session_id: str | None = None
    stop_requested: bool = False
    stop_pending: bool = False
    context_tokens: int = 0
    last_active: datetime | None = None
    closed: bool = False
    hit_limit: bool = False
    received: bool = False  # the attempt's session started, so it has the prompt
    told: set[int] = field(default_factory=set)  # held entries told of the limit


@dataclass
class _Outcome:
    """How one attempt at a turn ended."""

    text: str
    failure: str | None = None
    result: Result | None = None
    limited: bool = False


class SessionManager:
    """Runs a thread's turns through the launcher and posts what comes out."""

    def __init__(  # noqa: PLR0913, PLR0917 - wiring: the manager's collaborators
        self,
        store: Store,
        launcher: Launcher,
        publish: Publish,
        agents_root: Path,
        tokens: TokenRegistry,
        clock: Clock,
        settings: SessionSettings | None = None,
        limits: UsageLimits | None = None,
        observe: Callable[[Item], None] | None = None,
    ) -> None:
        """Wire the manager; `publish(thread_id, event, data, id)` feeds subscribers.

        `observe` sees every item the moment it is saved (not in-place updates).
        """
        self._store = store
        self._launcher = launcher
        self._publish = publish
        self._agents_root = agents_root
        self._tokens = tokens
        self._clock = clock
        self._settings = settings or SessionSettings()
        self._limits = limits or UsageLimits(store)
        self._observe = observe
        self._lanes: dict[tuple[str, str], _Lane] = {}
        self._order = itertools.count()
        self._tasks: set[asyncio.Task[None]] = set()
        self._spares: dict[str, AgentSession] = {}
        self._slots: defaultdict[str, int] = defaultdict(int)
        self._slot_freed = asyncio.Condition()
        self._waiting: list[_Lane] = []  # lanes whose next turn waits for a slot

    def post(
        self,
        thread_id: str,
        author: str,
        text: str,
        attachments: Sequence[StoredAttachment] = (),
    ) -> Item:
        """Save the principal's message to a thread and queue the holder's turn.

        The message item records `attachments`; the holder is handed them with `text`.
        """
        thread = self._store.get_thread(thread_id)
        if thread is None:
            raise KeyError(thread_id)
        body: dict[str, Any] = {"text": text}
        if attachments:
            body["attachments"] = [a.described() for a in attachments]
        gist = make_gist(text) if text else _attachments_gist(attachments)
        item = self.append(thread_id, "message", gist, body, author)
        told = self._tell_limit(thread.id)
        files = tuple(Attachment(a.name, a.media_type, a.path) for a in attachments)
        order = self.enqueue(thread.id, thread.holder, text, Priority.PRINCIPAL, files)
        if told:
            self._lane(thread.id, thread.holder).told.add(order)
        return item

    def enqueue(
        self,
        thread_id: str,
        holder: str,
        prompt: str,
        priority: Priority,
        attachments: tuple[Attachment, ...] = (),
    ) -> int:
        """Queue a turn on the lane, and return its order.

        Lower priorities run first, the rest in order.
        """
        lane = self._lane(thread_id, holder)
        order = next(self._order)
        heapq.heappush(lane.queue, (priority, order, prompt, attachments))
        self._kick(lane)
        return order

    def turn_running(self, thread_id: str) -> bool:
        """Whether the thread's holder is in a turn right now."""
        thread = self._store.get_thread(thread_id)
        lane = self._lanes.get((thread.id, thread.holder)) if thread else None
        return lane is not None and lane.in_turn

    async def stop(self, thread_id: str) -> bool:
        """Interrupt the current turn of the thread's holder at once.

        False when no turn is running. Queued turns are untouched and run next.
        """
        thread = self._store.get_thread(thread_id)
        if thread is None:
            raise KeyError(thread_id)
        lane = self._lanes.get((thread.id, thread.holder))
        if lane is None or not lane.in_turn:
            return False
        lane.stop_requested = True
        lane.stop_pending = True
        if lane.session_id:
            await self._launcher.stop(lane.session_id)
        return True

    async def warm_spare(self, agent: str = SPARE_AGENT) -> None:
        """Keep one spare process ready for the agent's next new thread."""
        if agent in self._spares:
            return
        session = self._tokens.reserve(agent)
        request = WarmRequest(
            agent, self._agents_root / agent, self._tokens.env(session)
        )
        try:
            await self._launcher.warm(request)
        except Exception:
            self._tokens.revoke(session.token)
            raise
        self._spares[agent] = session

    async def sweep(self) -> None:
        """Compact (if large) and close every lane that has been quiet long enough."""
        now = self._clock()
        for lane in list(self._lanes.values()):
            quiet = lane.last_active is not None and (
                (now - lane.last_active).total_seconds() >= self._settings.idle_seconds
            )
            session_id = self._store.get_session_id(lane.thread_id, lane.holder)
            if lane.running or lane.closed or not quiet or session_id is None:
                continue
            lane.running = True  # new turns queue until the sweep is done with it
            try:
                await self._idle(lane, session_id)
            finally:
                lane.running = False
                self._kick(lane)

    async def _idle(self, lane: _Lane, session_id: str) -> None:
        lane.closed = True
        if lane.context_tokens >= self._settings.compact_tokens:
            try:
                await self._launcher.compact(session_id)
            except Exception as error:
                self.append(
                    lane.thread_id,
                    "event",
                    "Compacting the session failed",
                    {"kind": "compact_failed", "reason": f"{type(error).__name__}"},
                    "daemon",
                )
            lane.context_tokens = 0
        await self._launcher.close(session_id)

    def append(
        self, thread_id: str, type_: str, gist: str, body: dict[str, Any], author: str
    ) -> Item:
        """Save an item and publish it to the thread's subscribers."""
        item = self._store.add_item(thread_id, type_, gist, body, author)
        self._publish(thread_id, "item", item_data(item), item.seq)
        if self._observe is not None:
            self._observe(item)
        return item

    def progress(  # noqa: PLR0913 -- a progress item is these fields
        self,
        thread_id: str,
        agent: str,
        *,
        task: str,
        task_name: str,
        text: str,
        state: str,
    ) -> Item:
        """Post progress for `task`: update its running item in place, or start one.

        A `done` or `failed` update settles the item; progress posted for the task
        after that starts a new item.
        """
        body = {"task": task, "task_name": task_name, "state": state, "text": text}
        live = self._store.find_live_progress(thread_id, task)
        if live is None:
            return self.append(thread_id, "progress", make_gist(text), body, agent)
        item = self._store.update_progress(live, make_gist(text), body)
        # No event id: the item's seq was streamed already, and an id would make the
        # stream drop this update as a repeat. Clients replace the item by its id.
        self._publish(thread_id, "item", item_data(item), None)
        return item

    def settle_progress(self, task: str, state: str, text: str) -> None:
        """Settle every running progress item for `task` as `state`, saying `text`."""
        for live in self._store.live_progress_for_task(task):
            body = {**live.body, "state": state, "text": text}
            item = self._store.update_progress(live, make_gist(text), body)
            self._publish(item.thread_id, "item", item_data(item), None)

    def revise_ask(self, item: Item, body: dict[str, Any]) -> Item:
        """Change an open ask's state or answer in place and tell its subscribers."""
        revised = self._store.revise_ask(item, body)
        # No event id, as for progress: clients replace the item by its id.
        self._publish(item.thread_id, "item", item_data(revised), None)
        return revised

    def _lane(self, thread_id: str, holder: str) -> _Lane:
        return self._lanes.setdefault((thread_id, holder), _Lane(thread_id, holder))

    def _kick(self, lane: _Lane) -> None:
        if lane.running or not lane.queue:
            return
        lane.running = True
        self._spawn(self._drain_lane(lane))

    def _spawn(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def resume(self) -> None:
        """Start the turns held back by a usage limit that has since lifted."""
        if self._limits.waiting_until() is not None:
            return
        for lane in list(self._lanes.values()):
            self._kick(lane)

    def _tell_limit(self, thread_id: str) -> bool:
        """Tell a thread the usage limit is hit and when it resets, if it is."""
        until = self._limits.waiting_until()
        if until is None:
            return False
        self.append(
            thread_id,
            "event",
            make_gist(f"Usage limit reached; work resumes at {until.isoformat()}"),
            {"kind": "limit_hit", "resets_at": until.isoformat()},
            "daemon",
        )
        return True

    def _tell_held(self, lane: _Lane) -> None:
        """Tell each held principal message, once, that the limit is hit."""
        for priority, order, _, _ in sorted(lane.queue):
            if (
                priority == Priority.PRINCIPAL
                and order not in lane.told
                and self._tell_limit(lane.thread_id)
            ):
                lane.told.add(order)

    async def _drain_lane(self, lane: _Lane) -> None:
        try:
            while lane.queue and self._limits.waiting_until() is None:
                if await self._turn(lane):
                    if not lane.stop_requested:
                        self._tell_held(lane)
                    break
        finally:
            lane.running = False

    async def _turn(self, lane: _Lane) -> bool:
        """Run the lane's best turn; True if a usage limit stopped it (it is held)."""
        await self._acquire(lane)
        entry = heapq.heappop(lane.queue)  # popped last: a better one may have come
        _, _, prompt, attachments = entry
        lane.in_turn = True
        self._publish(lane.thread_id, "turn", {"running": True}, None)
        lane.closed = False
        lane.hit_limit = False
        lane.stop_requested = lane.stop_pending = False
        try:
            outcome = await self._attempt(lane, prompt, attachments)
            resumes = 0
            while (
                outcome.failure
                and not lane.stop_requested
                and not lane.hit_limit
                and resumes < self._settings.crash_resumes
                and self._store.get_session_id(lane.thread_id, lane.holder)
            ):
                # A crash: pick the session up again by its id. If it already took the
                # prompt, say so instead of sending it twice.
                resumes += 1
                if lane.received:
                    prompt, attachments = RESUME_PROMPT, ()
                outcome = await self._attempt(lane, prompt, attachments)
            self._finish(lane, outcome)
            if outcome.limited:
                heapq.heappush(lane.queue, entry)  # held until the limit resets
            return outcome.limited
        finally:
            lane.in_turn = False
            self._publish(lane.thread_id, "turn", {"running": False}, None)
            lane.last_active = self._clock()
            await self._release(lane.holder)

    def _finish(self, lane: _Lane, outcome: _Outcome) -> None:
        if outcome.limited and not lane.stop_requested:
            return  # the turn runs again after the reset; _drain_lane says so
        if outcome.text:
            self.append(
                lane.thread_id,
                "message",
                make_gist(outcome.text),
                {"text": outcome.text},
                lane.holder,
            )
        if lane.stop_requested:
            self.append(
                lane.thread_id,
                "event",
                "You stopped the run",
                {"kind": "run_stopped"},
                "daemon",
            )
        elif outcome.failure:
            self._fail(lane.thread_id, outcome.failure)
        elif outcome.result is not None:
            lane.context_tokens = outcome.result.usage.input_tokens

    async def _attempt(
        self, lane: _Lane, prompt: str, attachments: Sequence[Attachment]
    ) -> _Outcome:
        thread_id, holder = lane.thread_id, lane.holder
        resume_id = self._store.get_session_id(thread_id, holder)
        spare = self._spares.pop(holder, None) if resume_id is None else None
        if spare is not None:
            session = self._tokens.bind(spare.token, thread_id)
        else:
            session = self._tokens.issue(holder, thread_id)
        request = StartRequest(
            agent=holder,
            home=self._agents_root / holder,
            prompt=prompt if resume_id else self._with_brief(thread_id, prompt),
            resume_id=resume_id,
            env=self._tokens.env(session),
            attachments=attachments,
        )
        lane.session_id = resume_id
        lane.received = False
        parts: list[str] = []
        result: Result | None = None
        failure: str | None = None
        try:
            if spare is not None:
                self._spawn(self._refill(holder))
            result = await self._stream(lane, request, parts)
        except Exception as error:
            # A crashed run must reach the thread, not vanish in a task.
            failure = f"{type(error).__name__}: {error}"
        finally:
            self._tokens.revoke(session.token)
            lane.session_id = None
        if failure is None and (result is None or result.is_error):
            failure = "the session ended in error"
        if result is not None and not result.is_error and result.session_id:
            self._store.set_session_id(thread_id, holder, result.session_id)
        limited = failure is not None and lane.hit_limit
        return _Outcome("".join(parts).strip(), failure, result, limited)

    def _with_brief(self, thread_id: str, prompt: str) -> str:
        """A new session's first prompt; for an agent-opened thread, led by its brief."""
        first = next(iter(self._store.list_items(thread_id)), None)
        opener = first.body.get("opened_by") if first else None
        if first is None or not opener:
            return prompt
        return (
            f"{opener} opened this thread to reach the principal: {first.gist}\n"
            f"(`ea thread read {thread_id}` has the whole of it.)\n\n"
            f"The principal replies: {prompt}"
        )

    async def _stream(
        self, lane: _Lane, request: StartRequest, parts: list[str]
    ) -> Result | None:
        result: Result | None = None
        async for event in self._launcher.start(request):
            if isinstance(event, SessionStarted):
                lane.received = True
                lane.session_id = event.session_id
                self._store.set_session_id(
                    lane.thread_id, lane.holder, event.session_id
                )
                if lane.stop_requested:
                    await self._launcher.stop(event.session_id)
            elif isinstance(event, TextDelta):
                parts.append(event.text)
                self._publish(lane.thread_id, "delta", {"text": event.text}, None)
            elif isinstance(event, RateLimit):
                self._limits.record(event)
                lane.hit_limit = lane.hit_limit or event.status == REJECTED
            elif isinstance(event, Result):
                result = event
            if lane.stop_pending and lane.session_id:
                lane.stop_pending = False
                await self._launcher.stop(lane.session_id)
        return result

    async def _refill(self, agent: str) -> None:
        try:
            await self.warm_spare(agent)
        except Exception:
            # A spare that will not start only costs the next thread its head start.
            return

    def _cap(self, agent: str) -> int | None:
        return self._settings.max_sessions_per_agent.get(agent)

    def _full(self, agent: str) -> bool:
        install = self._settings.max_sessions
        per_agent = self._cap(agent)
        return (install is not None and sum(self._slots.values()) >= install) or (
            per_agent is not None and self._slots[agent] >= per_agent
        )

    def _may_start(self, lane: _Lane) -> bool:
        """Whether the lane's turn is the best of those a free slot could go to."""
        if self._full(lane.holder):
            return False
        best = min(w.queue[0][:2] for w in self._waiting if not self._full(w.holder))
        return lane.queue[0][:2] == best

    async def _acquire(self, lane: _Lane) -> None:
        """Wait for a slot: the principal's turns go before queued notices."""
        self._waiting.append(lane)
        try:
            async with self._slot_freed:
                await self._slot_freed.wait_for(lambda: self._may_start(lane))
                self._slots[lane.holder] += 1
        finally:
            self._waiting.remove(lane)

    async def _release(self, agent: str) -> None:
        async with self._slot_freed:
            self._slots[agent] -= 1
            self._slot_freed.notify_all()

    def _fail(self, thread_id: str, reason: str) -> None:
        self.append(
            thread_id,
            "event",
            "The run failed",
            {"kind": "run_failed", "reason": reason},
            "daemon",
        )

    async def drain(self) -> None:
        """Wait for every running turn to finish."""
        while self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)


def _attachments_gist(attachments: Sequence[StoredAttachment]) -> str:
    names = ", ".join(a.name for a in attachments)
    return make_gist(f"Attached {names}")


def item_data(item: Item) -> dict[str, Any]:
    """An item as the JSON object the API and the stream carry."""
    return {
        "seq": item.seq,
        "id": item.id,
        "thread_id": item.thread_id,
        "type": item.type,
        "schema_version": item.schema_version,
        "gist": item.gist,
        "author": item.author,
        "body": item.body,
        "created_at": item.created_at,
    }
