"""The daemon's way into the Stores, which live in one directory, a file per agent.

Held on `app.state.memory`. The daemon opens a Store it reads read-only, and calls it
off the event loop (`anyio.to_thread.run_sync`) unless the route is a plain `def`, which
FastAPI already runs in a thread.
"""

from pathlib import Path

from ea.home import EaHome
from ea.memory.recall import warm
from ea.memory.settings import MemorySettings
from ea.memory.store import Clock, MemoryStore


class MemoryStores:
    """Open any agent's Store under `root`."""

    def __init__(self, root: Path, clock: Clock) -> None:
        """Serve the Stores in `root` (`EaHome.stores`), stamping with `clock`."""
        self.root = root
        self._clock = clock

    def warm(self) -> None:
        """Load what a first recall imports, once, so recall meets its budget."""
        warm(EaHome(self.root.parent).memory_settings("").language)

    def agents(self) -> list[str]:
        """Every agent with a Store file, by name."""
        if not self.root.is_dir():
            return []
        return sorted(path.stem for path in self.root.glob("*.db"))

    def settings(self, agent: str) -> MemorySettings:
        """`agent`'s memory settings, from `settings.json` beside the Stores."""
        return EaHome(self.root.parent).memory_settings(agent)

    def open(self, agent: str, *, read_only: bool = True) -> MemoryStore:
        """`agent`'s Store with its settings; read-only by default, as the daemon reads.

        Settings are the agent's, from `settings.json` beside the Stores' directory.
        """
        store = MemoryStore.open(
            self.root / f"{agent}.db", self._clock, read_only=read_only
        )
        store.settings = self.settings(agent)
        return store
