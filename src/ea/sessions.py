"""The session manager: one chat session per thread and holder.

A message from the principal runs one turn of its thread's chat session through the
launcher, resuming the session id kept in the store. Turns of one thread run in the
order they came. The turn's plain text output is streamed to the thread's subscribers
as deltas and then saved as a message item by the holder. A turn that ends in error
saves an event item instead.
"""

import asyncio
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ea.launcher import Launcher, Result, StartRequest, TextDelta
from ea.store import Item, Store, make_gist

Publish = Callable[[str, str, dict[str, Any], int | None], None]


class SessionManager:
    """Runs a thread's turns through the launcher and posts what comes out."""

    def __init__(
        self,
        store: Store,
        launcher: Launcher,
        publish: Publish,
        agents_root: Path,
    ) -> None:
        """Wire the manager; `publish(thread_id, event, data, id)` feeds subscribers."""
        self._store = store
        self._launcher = launcher
        self._publish = publish
        self._agents_root = agents_root
        self._locks: defaultdict[tuple[str, str], asyncio.Lock] = defaultdict(
            asyncio.Lock
        )
        self._tasks: set[asyncio.Task[None]] = set()

    def post(self, thread_id: str, author: str, text: str) -> Item:
        """Save the principal's message to a thread and start the holder's turn."""
        thread = self._store.get_thread(thread_id)
        if thread is None:
            raise KeyError(thread_id)
        item = self.append(
            thread_id, "message", make_gist(text), {"text": text}, author
        )
        task = asyncio.get_running_loop().create_task(
            self._turn(thread.id, thread.holder, text)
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

    async def _turn(self, thread_id: str, holder: str, prompt: str) -> None:
        async with self._locks[(thread_id, holder)]:
            request = StartRequest(
                agent=holder,
                home=self._agents_root / holder,
                prompt=prompt,
                resume_id=self._store.get_session_id(thread_id, holder),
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
                self.append(
                    thread_id, "message", make_gist(text), {"text": text}, holder
                )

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
