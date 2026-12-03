"""What the daemon's principal routes and agent routes share."""

from typing import Annotated, Any

from fastapi import HTTPException
from pydantic import BaseModel, StringConstraints

from ea.store import Store, Thread

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ItemOut(BaseModel):
    """One item of a thread."""

    seq: int
    id: str
    thread_id: str
    type: str
    schema_version: int
    gist: str
    author: str
    body: dict[str, Any]
    created_at: str


def refuse(status: int, message: str) -> HTTPException:
    """A refusal: one line naming the next command."""
    return HTTPException(status_code=status, detail=message)


def require_thread(store: Store, thread_id: str) -> Thread:
    """Return the thread, or answer 404."""
    thread = store.get_thread(thread_id)
    if thread is None:
        raise refuse(
            404, "no such thread: `ea whoami` shows the thread of this session"
        )
    return thread
