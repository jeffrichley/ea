"""Where an install keeps its files, and the record of its running daemon."""

import contextlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from ea.memory.settings import MemorySettings
from ea.sessions import SessionSettings


@dataclass(frozen=True)
class DaemonState:
    """What a running daemon wrote about itself."""

    pid: int
    host: str
    port: int

    @property
    def url(self) -> str:
        """The address the daemon serves on, where the PWA will be."""
        return f"http://{self.host}:{self.port}/"


def process_alive(pid: int) -> bool:
    """Whether `pid` is a live process. A finished child of ours is reaped first."""
    with contextlib.suppress(ChildProcessError):  # not our child: nothing to reap
        os.waitpid(pid, os.WNOHANG)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def default_data_dir() -> Path:
    """The OS's per-user data directory for ea, on native disk (also under WSL)."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ea"
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "ea"


class EaHome:
    """The install's directory: the store, the daemon's state file and log, agent homes."""

    def __init__(self, root: Path, files: Path | None = None) -> None:
        """Use `root` as the data directory and `files` as the homes' directory.

        `root` holds the stores and the daemon's files, on native disk; `files`
        (`~/ea/` by default) holds what the principal reads and edits: the agents' homes.
        """
        self.root = root
        self.files = files if files is not None else Path.home() / "ea"

    @classmethod
    def from_env(cls) -> "EaHome":
        """The data dir named by `EA_HOME`, else the OS's; the files dir by `EA_DIR`."""
        files = os.environ.get("EA_DIR")
        return cls(
            Path(os.environ.get("EA_HOME") or default_data_dir()),
            Path(files) if files else None,
        )

    @property
    def db(self) -> Path:
        """The daemon store's SQLite file."""
        return self.root / "ea.db"

    @property
    def state_file(self) -> Path:
        """Written by the daemon while it runs."""
        return self.root / "daemon.json"

    @property
    def log_file(self) -> Path:
        """The daemon's stdout and stderr."""
        return self.root / "daemon.log"

    @property
    def vault(self) -> Path:
        """The encrypted vault file; its key is in the OS keyring or `vault_key_file`."""
        return self.root / "vault.enc"

    @property
    def vault_key_file(self) -> Path:
        """The vault's key where there is no OS keyring; mode 0600."""
        return self.root / "vault.key"

    @property
    def agents(self) -> Path:
        """The directory holding each agent's home, in the files dir."""
        return self.files / "agents"

    @property
    def stores(self) -> Path:
        """The directory holding each agent's Store, on native disk, never in a home."""
        return self.root / "stores"

    def store_path(self, agent: str) -> Path:
        """The SQLite file of `agent`'s Store: one per agent."""
        return self.stores / f"{agent}.db"

    @property
    def settings_file(self) -> Path:
        """The install's settings, a JSON object the principal may edit."""
        return self.root / "settings.json"

    def models(self) -> dict[str, str]:
        """The model each agent runs on, from settings `{"models": {agent: model}}`.

        An agent with no entry runs on Claude Code's own default.
        """
        try:
            settings = json.loads(self.settings_file.read_text())
        except FileNotFoundError:
            return {}
        return {
            str(agent): str(model)
            for agent, model in settings.get("models", {}).items()
        }

    def session_settings(self) -> SessionSettings:
        """The session lifecycle's settings, from `{"sessions": {...}}` in settings.

        Keys: `idle_minutes`, `compact_tokens`, `max_sessions` (the install's cap),
        `max_sessions_per_agent` ({agent: cap}) and `crash_resumes`. A missing key
        keeps its default; the caps default to none.
        """
        try:
            raw = json.loads(self.settings_file.read_text()).get("sessions", {})
        except FileNotFoundError:
            return SessionSettings()
        defaults = SessionSettings()
        return SessionSettings(
            idle_seconds=int(raw.get("idle_minutes", defaults.idle_seconds / 60) * 60),
            compact_tokens=int(raw.get("compact_tokens", defaults.compact_tokens)),
            max_sessions=raw.get("max_sessions"),
            max_sessions_per_agent=dict(raw.get("max_sessions_per_agent", {})),
            crash_resumes=int(raw.get("crash_resumes", defaults.crash_resumes)),
        )

    def memory_settings(self, agent: str) -> MemorySettings:
        """`agent`'s memory settings: `{"memory": {...}}` in settings, then its override.

        See `ea.memory.settings` for the keys; a missing file or key keeps its default.
        """
        try:
            raw = json.loads(self.settings_file.read_text())
        except FileNotFoundError:
            raw = {}
        return MemorySettings.from_raw(raw, agent)

    def write_state(self, state: DaemonState) -> None:
        """Record the running daemon."""
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(state.__dict__))

    def clear_state(self) -> None:
        """Forget the daemon."""
        self.state_file.unlink(missing_ok=True)

    def running(self) -> DaemonState | None:
        """The daemon's state if its process is alive, else None."""
        try:
            state = DaemonState(**json.loads(self.state_file.read_text()))
        except (FileNotFoundError, ValueError, TypeError):
            return None
        return state if process_alive(state.pid) else None
