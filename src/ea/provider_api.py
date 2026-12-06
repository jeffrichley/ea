"""What the daemon's credentialed provider routes (mail, drive, ...) share.

The refusals a call can end in, and where outside files are kept: an agent's `inbox/`
folder, one per task, every file in it untrusted.
"""

import re
from pathlib import Path

from fastapi import HTTPException

from ea.api_common import refuse
from ea.credentials import SecretRefusedError
from ea.mail import ProviderError
from ea.tokens import AgentSession
from ea.vault import VaultError

INBOX_DIR = "inbox"  # under an agent's home: one folder per task

REFUSALS = (SecretRefusedError, VaultError, ProviderError)


def refusal(error: Exception) -> HTTPException:
    """The answer for a call that did not happen: 403 refused, 503 no vault, 502 provider."""
    if isinstance(error, SecretRefusedError):
        return refuse(403, str(error))
    if isinstance(error, VaultError):
        return refuse(503, str(error))
    return refuse(502, str(error))


def safe_name(name: str) -> str:
    """A file name that can't leave its folder."""
    base = re.sub(r"[^\w.\- ]", "_", Path(name.replace("\\", "/")).name).strip(" .")
    return base or "attachment"


def save_file(folder: Path, name: str, data: bytes) -> Path:
    """Write `data` as `name` into `folder` without replacing a file already there."""
    folder.mkdir(parents=True, exist_ok=True)
    name = safe_name(name)
    target = folder / name
    n = 1
    while target.exists():
        n += 1
        target = folder / f"{Path(name).stem}-{n}{Path(name).suffix}"
    target.write_bytes(data)
    return target


def task_folder(agents_root: Path, session: AgentSession) -> Path:
    """The folder this session's outside files go in: its task's, else its thread's."""
    key = session.task_id or f"thread-{session.thread_id or 'none'}"
    return agents_root / session.agent / INBOX_DIR / key
