"""The session manager: one chat session per thread and holder.

A message from the principal runs one turn of its thread's chat session through the
launcher, resuming the session id kept in the store. Turns of one thread run in the
order they came. The turn's plain text output is streamed to the thread's subscribers
as deltas and then saved as a message item by the holder. A turn that ends in error
saves an event item instead.
"""

import asyncio
from collections import defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from ea.attachments import StoredAttachment
from ea.launcher import Attachment, Launcher, Result, StartRequest, TextDelta
from ea.store import Item, Store, make_gist
from ea.tokens import AgentSession, TokenRegistry

Publish = Callable[[str, str, dict[str, Any], int | None], None]


class SessionManager:
    """Runs a thread's turns through the launcher and posts what comes out."""

    def __init__(
        self,
        store: Store,
        launcher: Launcher,
        publish: Publish,
        agents_root: Path,
        tokens: TokenRegistry,
    ) -> None:
        """Wire the manager; `publish(thread_id, event, data, id)` feeds subscribers."""
        self._store = store
        self._launcher = launcher
        self._publish = publish
        self._agents_root = agents_root
        self._tokens = tokens
        self._locks: defaultdict[tuple[str, str], asyncio.Lock] = defaultdict(
            asyncio.Lock
        )
        self._tasks: set[asyncio.Task[None]] = set()

    def post(
        self,
        thread_id: str,
        author: str,
        text: str,
        attachments: Sequence[StoredAttachment] = (),
    ) -> Item:
        """Save the principal's message to a thread and start the holder's turn.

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
        files = tuple(Attachment(a.name, a.media_type, a.path) for a in attachments)
        task = asyncio.get_running_loop().create_task(
            self._turn(thread.id, thread.holder, text, files)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return item

    def append(
        self, thread_id: str, type_: str, gist: str, body: dict[str, Any], author: str
    ) -> Item:
        """Save an item and publish it to the thread's subscribers."""
        item = self._store.add_item(thread_id, type_, gist, body, author)
        self._publish(thread_id, "item", item_data(item), item.seq)
        return item

    def progress(
        self, thread_id: str, agent: str, task: str, text: str, state: str
    ) -> Item:
        """Post progress for `task`: update its running item in place, or start one.

        A `done` or `failed` update settles the item; progress posted for the task
        after that starts a new item.
        """
        body = {"task": task, "state": state, "text": text}
        live = self._store.find_live_progress(thread_id, task)
        if live is None:
            return self.append(thread_id, "progress", make_gist(text), body, agent)
        item = self._store.update_progress(live, make_gist(text), body)
        # No event id: the item's seq was streamed already, and an id would make the
        # stream drop this update as a repeat. Clients replace the item by its id.
        self._publish(thread_id, "item", item_data(item), None)
        return item

    async def _turn(
        self,
        thread_id: str,
        holder: str,
        prompt: str,
        attachments: Sequence[Attachment],
    ) -> None:
        async with self._locks[(thread_id, holder)]:
            session = self._tokens.issue(holder, thread_id)
            try:
                await self._run(thread_id, holder, prompt, attachments, session)
            finally:
                self._tokens.revoke(session.token)

    async def _run(
        self,
        thread_id: str,
        holder: str,
        prompt: str,
        attachments: Sequence[Attachment],
        session: AgentSession,
    ) -> None:
        request = StartRequest(
            agent=holder,
            home=self._agents_root / holder,
            prompt=prompt,
            resume_id=self._store.get_session_id(thread_id, holder),
            env=self._tokens.env(session),
            attachments=attachments,
        )
        parts: list[str] = []
        result: Result | None = None
        try:
            async for event in self._launcher.start(request):
                if isinstance(event, TextDelta):
                    parts.append(event.text)
                    self._publish(thread_id, "delta", {"text": event.text}, None)
                elif isinstance(event, Result):
                    result = event
        except Exception as error:
            # A crashed run must reach the thread, not vanish in a task.
            self._fail(thread_id, f"{type(error).__name__}: {error}")
            return
        if result is None or result.is_error:
            self._fail(thread_id, "the session ended in error")
            return
        self._store.set_session_id(thread_id, holder, result.session_id)
        text = "".join(parts).strip()
        if text:
            self.append(thread_id, "message", make_gist(text), {"text": text}, holder)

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
