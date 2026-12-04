"""Attachments: files the principal attaches to a message, kept by the daemon.

Each upload is saved under `<root>/<thread id>/<attachment id>/<name>` (its media
type beside it, as `<attachment id>.type`), so a file is
reachable by id within its thread only, and the agent can be handed its path.
Files are not kept for ever: `sweep` deletes a sent one `KEEP_DAYS` after it was
sent, and a staged one never sent after `STAGED_DAYS`.
"""

import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 20 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # the model's API refuses an image above this
STAGED = "_staged"  # where a file picked before its thread exists waits for it
KEEP_DAYS = 30  # a sent file is deleted this long after it was sent
STAGED_DAYS = 1  # a file picked for a thread never started is deleted after this
_DAY = 24 * 60 * 60


@dataclass(frozen=True)
class StoredAttachment:
    """One saved attachment: what the item records, and where the bytes are."""

    id: str
    name: str
    media_type: str
    size_bytes: int
    path: Path

    def described(self) -> dict[str, object]:
        """The attachment as an item's body carries it: no path."""
        return {
            "id": self.id,
            "name": self.name,
            "media_type": self.media_type,
            "size_bytes": self.size_bytes,
        }


def safe_name(name: str) -> str:
    """The file name alone: no directories, never empty."""
    base = Path(name.replace("\\", "/")).name
    return base if base not in ("", ".", "..") else "attachment"


class AttachmentStore:
    """Saves and finds attachments under one directory."""

    def __init__(self, root: Path) -> None:
        """Keep attachments under `root`, created on first save."""
        self._root = root

    def save(
        self, thread_id: str, name: str, media_type: str, data: bytes
    ) -> StoredAttachment:
        """Write `data` as a new attachment of the thread."""
        attachment_id = uuid.uuid4().hex
        name = safe_name(name)
        path = self._root / thread_id / attachment_id / name
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        self._type_file(thread_id, attachment_id).write_text(media_type)
        return StoredAttachment(attachment_id, name, media_type, len(data), path)

    def find(self, thread_id: str, attachment_id: str) -> StoredAttachment | None:
        """The thread's attachment with this id, or None."""
        folder = self._root / thread_id / safe_name(attachment_id)
        media_type = self._type_file(thread_id, safe_name(attachment_id))
        files = list(folder.glob("*")) if folder.is_dir() else []
        if len(files) != 1 or not media_type.is_file():
            return None
        return StoredAttachment(
            attachment_id,
            files[0].name,
            media_type.read_text(),
            files[0].stat().st_size,
            files[0],
        )

    def adopt(self, thread_id: str, attachment_id: str) -> StoredAttachment | None:
        """Move a staged attachment into the thread; None if none is staged."""
        staged = self.find(STAGED, attachment_id)
        if staged is None:
            return None
        (self._root / thread_id).mkdir(parents=True, exist_ok=True)
        shutil.move(staged.path.parent, self._root / thread_id / attachment_id)
        shutil.move(
            self._type_file(STAGED, attachment_id),
            self._type_file(thread_id, attachment_id),
        )
        adopted = self.find(thread_id, attachment_id)
        if adopted is not None:
            os.utime(adopted.path)  # its days are counted from now, when it is sent
        return adopted

    def sweep(self, now: float) -> None:
        """Delete every attachment past its days at `now` (epoch seconds).

        Its days count from when its file was saved, or sent if it was staged.
        """
        if not self._root.is_dir():
            return
        for thread in self._root.iterdir():
            days = STAGED_DAYS if thread.name == STAGED else KEEP_DAYS
            for folder in [f for f in thread.iterdir() if f.is_dir()]:
                files = list(folder.glob("*"))
                if files and now - files[0].stat().st_mtime < days * _DAY:
                    continue
                shutil.rmtree(folder)
                (thread / f"{folder.name}.type").unlink(missing_ok=True)

    def _type_file(self, thread_id: str, attachment_id: str) -> Path:
        return self._root / thread_id / f"{attachment_id}.type"
