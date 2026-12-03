"""The Agent SDK launcher: runs sessions on the principal's own Claude subscription.

The one module that imports the Agent SDK. It implements `ea.launcher.Launcher`: each
`start` runs one turn through the SDK, which drives the `claude` executable, and maps
what the SDK yields onto the launcher's events. The SDK runs in its own task and hands
events over a queue, so a stop, a cap or an abandoned stream never meets the SDK's task
scopes from the wrong task.

Sessions answer in `bypassPermissions` by default (ADR 0008), so nothing waits for a
hand-accepted prompt.
"""

import asyncio
import base64
import contextlib
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    PermissionMode,
    RateLimitEvent,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolUseBlock,
)

from ea.attachments import KEEP_DAYS
from ea.launcher import (
    Attachment,
    LauncherEvent,
    RateLimit,
    Result,
    SessionStarted,
    StartRequest,
    TextDelta,
    ToolUse,
    Usage,
    WarmRequest,
)

# How long a stop or a cap waits for the session to wind down before giving up on it.
WIND_DOWN_SECONDS = 5
COMPACT_COMMAND = "/compact"
# What Claude takes as image input; any other attachment is given by path.
IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})


# The largest single message from `claude` the launcher reads (64 MiB).
MAX_MESSAGE_BYTES = 64 * 1024 * 1024


@dataclass
class _Spare:
    """A connected `claude` process waiting for its first turn."""

    request: WarmRequest
    claim: "asyncio.Future[tuple[StartRequest, asyncio.Queue[LauncherEvent | None]]]"
    task: "asyncio.Task[None]"


@dataclass
class _Turn:
    """What one turn has learned about its session so far."""

    session_id: str
    known: set[str] = field(default_factory=set)


class SdkLauncher:
    """Runs each turn as a Claude Code session through the Agent SDK."""

    def __init__(
        self,
        models: Mapping[str, str] | None = None,
        default_model: str | None = None,
        permission_mode: PermissionMode = "bypassPermissions",
        cli_path: Path | None = None,
    ) -> None:
        """Set the model per agent (`models`), the fallback model and the permissions.

        A request's own `model` overrides both. `cli_path` names the `claude`
        executable; None uses the SDK's own.
        """
        self._models = dict(models or {})
        self._default_model = default_model
        self._permission_mode: PermissionMode = permission_mode
        self._cli_path = cli_path
        self._active: dict[str, ClaudeSDKClient] = {}
        self._homes: dict[str, Path] = {}
        self._spares: dict[str, _Spare] = {}

    def model_for(self, request: StartRequest) -> str | None:
        """The model this turn runs on: the job's, else the agent's, else the default."""
        return request.model or self._models.get(request.agent) or self._default_model

    async def start(self, request: StartRequest) -> AsyncIterator[LauncherEvent]:
        """Run one turn and yield its events, the last being a `Result`."""
        queue: asyncio.Queue[LauncherEvent | None] = asyncio.Queue()
        spare = self._take_spare(request)
        if spare is not None:
            spare.claim.set_result((request, queue))
            task = spare.task
        else:
            task = asyncio.get_running_loop().create_task(self._run(request, queue))
        try:
            while (event := await queue.get()) is not None:
                yield event
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def stop(self, session_id: str) -> None:
        """Interrupt the session's current turn; the turn then ends in its `Result`."""
        client = self._active.get(session_id)
        if client is not None:
            await client.interrupt()

    async def compact(self, session_id: str) -> None:
        """Compact the session's context by running `/compact` on it."""
        home = self._homes.get(session_id)
        if home is None:
            return
        request = StartRequest(
            agent="", home=home, prompt=COMPACT_COMMAND, resume_id=session_id
        )
        async for _ in self.start(request):
            pass

    async def close(self, session_id: str) -> None:
        """Nothing to let go of: a turn's `claude` process ends with the turn."""

    async def warm(self, request: WarmRequest) -> None:
        """Connect a spare `claude` process; the next new session of the agent takes it.

        The process is owned by its own task, which waits to be handed its turn. A
        spare the agent already had is dropped.
        """
        old = self._spares.pop(request.agent, None)
        if old is not None:
            old.task.cancel()
            await asyncio.gather(old.task, return_exceptions=True)
        loop = asyncio.get_running_loop()
        ready: asyncio.Future[None] = loop.create_future()
        claim: asyncio.Future[
            tuple[StartRequest, asyncio.Queue[LauncherEvent | None]]
        ] = loop.create_future()
        task = loop.create_task(self._hold(request, claim, ready))
        self._spares[request.agent] = _Spare(request, claim, task)
        try:
            await ready
        except Exception:
            self._spares.pop(request.agent, None)
            raise

    def _take_spare(self, request: StartRequest) -> _Spare | None:
        spare = self._spares.get(request.agent)
        if (
            spare is None
            or request.resume_id is not None
            or spare.task.done()
            or spare.request.home != request.home
            or dict(spare.request.env) != dict(request.env)
        ):
            return None
        return self._spares.pop(request.agent)

    async def _hold(
        self,
        warm: WarmRequest,
        claim: "asyncio.Future[tuple[StartRequest, asyncio.Queue[LauncherEvent | None]]]",
        ready: "asyncio.Future[None]",
    ) -> None:
        options = self._options(
            StartRequest(agent=warm.agent, home=warm.home, prompt="", env=warm.env)
        )
        try:
            if not warm.home.is_dir():
                raise FileNotFoundError(warm.home)
            async with ClaudeSDKClient(options) as client:
                ready.set_result(None)
                request, queue = await claim
                await self._run(request, queue, client)
        except Exception as error:
            if not ready.done():
                ready.set_exception(error)

    def _options(self, request: StartRequest) -> ClaudeAgentOptions:
        caps = request.caps
        return ClaudeAgentOptions(
            cwd=request.home,
            cli_path=self._cli_path,
            model=self.model_for(request),
            resume=request.resume_id,
            max_turns=caps.max_turns,
            permission_mode=self._permission_mode,
            include_partial_messages=True,
            # The agent's identity and rules come from its own home, never the user's.
            setting_sources=["project", "local"],
            env=dict(request.env),
            # One message can be several megabytes: a PDF read as rendered pages, or
            # images. The SDK's 1 MB default ends the turn in an error.
            max_buffer_size=MAX_MESSAGE_BYTES,
        )

    async def _run(
        self,
        request: StartRequest,
        queue: asyncio.Queue[LauncherEvent | None],
        client: ClaudeSDKClient | None = None,
    ) -> None:
        """Run the turn on `client`, or on a process of its own when there is none."""
        turn = _Turn(request.resume_id or "")
        try:
            # `ea setup` creates homes; a missing one ends the turn in an error.
            if not request.home.is_dir():
                raise FileNotFoundError(request.home)
            if client is None:
                async with ClaudeSDKClient(self._options(request)) as owned:
                    await self._converse(owned, request, queue, turn)
            else:
                await self._converse(client, request, queue, turn)
        except Exception:
            # Whatever went wrong with the session, the turn still ends in a `Result`.
            queue.put_nowait(Result(turn.session_id, is_error=True))
        finally:
            for key in turn.known:
                self._active.pop(key, None)
            queue.put_nowait(None)

    async def _converse(
        self,
        client: ClaudeSDKClient,
        request: StartRequest,
        queue: asyncio.Queue[LauncherEvent | None],
        turn: _Turn,
    ) -> None:
        if request.resume_id:
            self._track(request.resume_id, client, request.home, turn.known)
        await client.query(_prompt(request))
        try:
            async with asyncio.timeout(request.caps.max_seconds):
                mapper = _Mapper()
                async for message in client.receive_response():
                    seen = _session_id(message)
                    if seen and not turn.session_id:
                        queue.put_nowait(SessionStarted(seen))
                    turn.session_id = seen or turn.session_id
                    self._track(turn.session_id, client, request.home, turn.known)
                    for event in mapper.map(message):
                        queue.put_nowait(event)
        except TimeoutError:
            await self._wind_down(client)
            queue.put_nowait(Result(turn.session_id, is_error=True, cap="time"))

    def _track(
        self, session_id: str, client: ClaudeSDKClient, home: Path, known: set[str]
    ) -> None:
        if session_id:
            self._active[session_id] = client
            self._homes[session_id] = home
            known.add(session_id)

    @staticmethod
    async def _wind_down(client: ClaudeSDKClient) -> None:
        with contextlib.suppress(Exception):
            async with asyncio.timeout(WIND_DOWN_SECONDS):
                await client.interrupt()


def _prompt(request: StartRequest) -> str | AsyncIterator[dict[str, Any]]:
    """The turn's prompt: plain text, or one user message of text and image blocks."""
    if not request.attachments:
        return request.prompt
    return _one(
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": _blocks(request.prompt, request.attachments),
            },
            "parent_tool_use_id": None,
        }
    )


async def _one(message: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    yield message


def _blocks(prompt: str, attachments: Sequence[Attachment]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    if prompt:
        blocks.append({"type": "text", "text": prompt})
    notes = ["The principal attached:"]
    for attachment in attachments:
        if attachment.media_type in IMAGE_TYPES:
            data = base64.b64encode(attachment.path.read_bytes()).decode()
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": attachment.media_type,
                        "data": data,
                    },
                }
            )
            shown = "shown above, "
        else:
            shown = ""
        notes.append(f"- {attachment.name} ({shown}saved at {attachment.path})")
    notes.append(
        f"These files are deleted after {KEEP_DAYS} days: "
        "copy any worth keeping somewhere lasting."
    )
    blocks.append({"type": "text", "text": "\n".join(notes)})
    return blocks


def _session_id(message: object) -> str:
    if isinstance(message, SystemMessage):
        return str(message.data.get("session_id") or "")
    return str(getattr(message, "session_id", "") or "")


class _Mapper:
    """Turns one turn's SDK messages into launcher events.

    Text arrives twice, as streamed deltas and again in the whole assistant message;
    the deltas are what is yielded, and the whole message only when none streamed.
    """

    def __init__(self) -> None:
        self._streamed = False

    def map(self, message: object) -> list[LauncherEvent]:
        """The launcher events for one SDK message (often none)."""
        if isinstance(message, StreamEvent):
            return self._stream(message)
        if isinstance(message, AssistantMessage):
            return self._assistant(message)
        if isinstance(message, RateLimitEvent):
            info = message.rate_limit_info
            resets = (
                datetime.fromtimestamp(info.resets_at, UTC).isoformat()
                if info.resets_at is not None
                else None
            )
            window = str(info.rate_limit_type) if info.rate_limit_type else None
            return [RateLimit(str(info.status), resets, window)]
        if isinstance(message, ResultMessage):
            return [_result(message)]
        return []

    def _stream(self, message: StreamEvent) -> list[LauncherEvent]:
        event = message.event
        delta = event.get("delta") or {}
        if (
            message.parent_tool_use_id is None
            and event.get("type") == "content_block_delta"
            and delta.get("type") == "text_delta"
        ):
            self._streamed = True
            return [TextDelta(str(delta.get("text", "")))]
        return []

    def _assistant(self, message: AssistantMessage) -> list[LauncherEvent]:
        if message.parent_tool_use_id is not None:
            return []
        events: list[LauncherEvent] = []
        for block in message.content:
            if isinstance(block, TextBlock) and not self._streamed:
                events.append(TextDelta(block.text))
            elif isinstance(block, ToolUseBlock):
                events.append(ToolUse(block.name, dict(block.input)))
        self._streamed = False
        return events


def _result(message: ResultMessage) -> Result:
    usage: dict[str, Any] = message.usage or {}
    return Result(
        session_id=message.session_id,
        is_error=message.is_error,
        usage=Usage(
            input_tokens=sum(
                int(usage.get(key) or 0)
                for key in (
                    "input_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                )
            ),
            output_tokens=int(usage.get("output_tokens") or 0),
        ),
        cost_usd=message.total_cost_usd,
        turns=message.num_turns,
        cap="turns" if message.subtype == "error_max_turns" else None,
    )
