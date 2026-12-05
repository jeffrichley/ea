"""The daemon's way into the Stores, which live in one directory, a file per agent.

Held on `app.state.memory`. The daemon opens a Store it reads read-only, and calls it
off the event loop (`anyio.to_thread.run_sync`) unless the route is a plain `def`, which
FastAPI already runs in a thread.
"""

from pathlib import Path

from ea.memory.store import Clock, MemoryStore


class MemoryStores:
    """Open any agent's Store under `root`."""

    def __init__(self, root: Path, clock: Clock) -> None:
        """Serve the Stores in `root` (`EaHome.stores`), stamping with `clock`."""
        self.root = root
        self._clock = clock

    def open(self, agent: str, *, read_only: bool = True) -> MemoryStore:
        """`agent`'s Store; read-only by default, as the daemon only reads."""
        return MemoryStore.open(
            self.root / f"{agent}.db", self._clock, read_only=read_only
        )
