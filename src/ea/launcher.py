"""The session launcher: the one interface every Claude Code session goes through.

`Launcher.start` runs one turn of a session and yields its events, always ending in a
`Result`. `stop` interrupts a session by id; `compact` shrinks a session's context.
`FakeLauncher` is the first implementation and the test double: it plays a script
instead of running Claude. The Agent SDK launcher (a later ticket) implements the same
protocol, and one contract suite runs over both.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Caps:
    """Limits on one run; None means no cap."""

    max_turns: int | None = None
    max_seconds: float | None = None


@dataclass(frozen=True)
class Attachment:
    """A file the principal attached to the message this turn answers."""

    name: str
    media_type: str
    path: Path


@dataclass(frozen=True)
class StartRequest:
    """One turn: which agent, from which home, saying what, resuming which session.

    `model` is a per-job override of the agent's model setting. `env` is added to the
    session's environment: the daemon's token and URL for `ea`. `attachments` are the
    message's files: a launcher shows the session images as image input and tells it
    the path of any other file.
    """

    agent: str
    home: Path
    prompt: str
    caps: Caps = field(default_factory=Caps)
    resume_id: str | None = None
    model: str | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    attachments: Sequence[Attachment] = ()


@dataclass(frozen=True)
class TextDelta:
    """A piece of the session's plain text output."""

    text: str


@dataclass(frozen=True)
class ToolUse:
    """The session called a tool."""

    name: str
    input: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class RateLimit:
    """The subscription's rate-limit state changed: `window` is which limit (e.g. five_hour)."""

    status: str
    resets_at: str | None = None
    window: str | None = None


@dataclass(frozen=True)
class Usage:
    """Tokens a run used."""

    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class Result:
    """The last event of a turn: the session id to resume and how it ended.

    `cap` says which limit ended the turn: "turns" or "time". `turns`, `model` and
    `transcript` (where the session's transcript is kept) fill the run's record.
    """

    session_id: str
    is_error: bool = False
    usage: Usage = field(default_factory=Usage)
    cost_usd: float | None = None
    turns: int = 0
    model: str | None = None
    transcript: str | None = None
    cap: str | None = None


@dataclass(frozen=True)
class SessionStarted:
    """A new session's id, as soon as it is known, before any text or the `Result`.

    Only a turn that starts a new session yields it (a resumed turn already has its
    id), so the daemon can save the id at once and `stop` a first turn by it.
    """

    session_id: str


@dataclass(frozen=True)
class WarmRequest:
    """A spare process to keep ready: the agent, its home and the session environment."""

    agent: str
    home: Path
    env: Mapping[str, str] = field(default_factory=dict)


LauncherEvent = TextDelta | ToolUse | RateLimit | Result | SessionStarted


class Launcher(Protocol):
    """Runs sessions. Every implementation ends each `start` stream in a `Result`."""

    def start(self, request: StartRequest) -> AsyncIterator[LauncherEvent]:
        """Run one turn and yield its events, the last being a `Result`."""
        ...

    async def stop(self, session_id: str) -> None:
        """Interrupt the session's current turn."""
        ...

    async def compact(self, session_id: str) -> None:
        """Compact the session's context."""
        ...

    async def close(self, session_id: str) -> None:
        """Let go of the session's process while idle; its id still resumes."""
        ...

    async def warm(self, request: WarmRequest) -> None:
        """Start a spare process for an agent's next new session.

        The next `start` with no resume id, the same agent, home and env takes it.
        """
        ...


@dataclass(frozen=True)
class Hang:
    """Fake only: the session stalls here until it is stopped or its time cap passes."""


Script = Callable[[StartRequest], Sequence[LauncherEvent | Hang]]


def echo_script(request: StartRequest) -> Sequence[LauncherEvent | Hang]:
    """Reply with the prompt, quoted."""
    return [TextDelta(f"You said: {request.prompt}")]


class FakeLauncher:
    """A launcher that plays `script` for each turn and records what it was asked.

    A script returns the events of a turn. If it does not end in a `Result`, one is
    added: it resumes `request.resume_id`, or issues a new id (kept in `session_ids`).
    A `Hang` in the script stalls the turn until `stop` or the request's `max_seconds`
    cap, and the turn then ends in an error `Result`.
    """

    def __init__(self, script: Script = echo_script) -> None:
        """Play `script` for every turn."""
        self._script = script
        self._stop_events: dict[str, asyncio.Event] = {}
        self.started: list[StartRequest] = []
        self.stopped: list[str] = []
        self.compacted: list[str] = []
        self.closed: list[str] = []
        self.warmed: list[WarmRequest] = []
        self.spares_taken: list[WarmRequest] = []
        self.session_ids: list[str] = []

    async def start(self, request: StartRequest) -> AsyncIterator[LauncherEvent]:
        """Yield the script's events for this turn, then its `Result`."""
        self.started.append(request)
        session_id = request.resume_id
        if session_id is None:
            session_id = f"fake-{len(self.session_ids) + 1}"
            self.session_ids.append(session_id)
            self._take_spare(request)
        # In a thread: a script may shell out to `ea`, which calls this very daemon.
        events = list(await asyncio.to_thread(self._script, request))
        if not (events and isinstance(events[-1], Result)):
            events.append(Result(session_id))
        stopped = self._stop_events[session_id] = asyncio.Event()
        try:
            if request.resume_id is None:
                yield SessionStarted(session_id)
            for event in events:
                await asyncio.sleep(0)
                if isinstance(event, Hang):
                    cap = None
                    try:
                        async with asyncio.timeout(request.caps.max_seconds):
                            await stopped.wait()
                    except TimeoutError:
                        cap = "time"
                    yield Result(session_id, is_error=True, cap=cap)
                    return
                yield event
        finally:
            self._stop_events.pop(session_id, None)

    async def stop(self, session_id: str) -> None:
        """Record the stop, and release a turn hanging on this session."""
        self.stopped.append(session_id)
        if session_id in self._stop_events:
            self._stop_events[session_id].set()

    async def compact(self, session_id: str) -> None:
        """Record the compaction."""
        self.compacted.append(session_id)

    async def close(self, session_id: str) -> None:
        """Record the close."""
        self.closed.append(session_id)

    async def warm(self, request: WarmRequest) -> None:
        """Record a spare, kept until a new session takes it."""
        self.warmed.append(request)

    def _take_spare(self, request: StartRequest) -> None:
        wanted = WarmRequest(request.agent, request.home, dict(request.env))
        for spare in self.warmed:
            if spare not in self.spares_taken and spare == wanted:
                self.spares_taken.append(spare)
                return
