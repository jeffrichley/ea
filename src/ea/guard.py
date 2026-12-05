"""The home guard: the Store is the one place facts live.

In an agent's home, data and memory files (`.md`, `.json`, `.db`, ...) may be written
only at the allowed paths; everything else belongs in the Store.
"""

import os
from pathlib import Path

DATA_SUFFIXES = frozenset(
    {
        ".md",
        ".json",
        ".jsonl",
        ".yaml",
        ".yml",
        ".toml",
        ".csv",
        ".txt",
        ".db",
        ".sqlite",
        ".sqlite3",
    }
)
# Relative to the home. A trailing slash means everything beneath it.
ALLOWED = ("CLAUDE.md", "playbooks/", "skills/", ".claude/skills/")
ALLOWED_SETTINGS = frozenset({".claude/settings.json", ".claude/settings.local.json"})


def refusal(home: Path, target: str) -> str | None:
    """Why writing `target` in `home` is refused; None when it is allowed."""
    path = Path(os.path.normpath(Path(home) / target))
    try:
        relative = path.relative_to(os.path.normpath(home)).as_posix()
    except ValueError:
        return None  # outside the home: a work product
    if path.suffix.lower() not in DATA_SUFFIXES:
        return None
    if relative in ALLOWED_SETTINGS or relative == "CLAUDE.md":
        return None
    if any(a.endswith("/") and relative.startswith(a) for a in ALLOWED):
        return None
    return (
        f"{relative}: facts live in the Store, not in files. Use `ea add`, `ea write`, `ea find`; "
        "files in the home are written only at CLAUDE.md, playbooks/, skills/ and "
        ".claude/settings.json."
    )
