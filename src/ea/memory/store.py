"""The one module that opens an agent's Store file.

The CLI uses `MemoryStore` directly; the daemon reaches it through `MemoryStores`, off
the event loop with `anyio.to_thread`. Writes from several processes contend on the
file, so it runs in WAL with a busy timeout, and every mutation is one `txn()` that
also writes its change-log row.
"""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from ea import exitcodes
from ea.memory.errors import MemoryRefusal
from ea.memory.models import Action
from ea.memory.schema import STEPS
from ea.memory.settings import MemorySettings

BUSY_TIMEOUT_MS = 5000
Clock = Callable[[], datetime]
DEFAULT_LANGUAGE = "en"


class StoreMissing(MemoryRefusal):
    """A read-only open of a file that does not exist yet."""

    code = exitcodes.FAILED


def current_record_sql(alias: str = "records") -> str:
    """The one definition of a current record, as a SQL condition on table `alias`.

    Current means not superseded and not past its `valid_to`. Bind `:now` to
    `store.now()`. Ended and superseded records stay in the file (`ea show` still shows
    them); every current view (find, timeline, the index) filters with this.
    """
    return (
        f"({alias}.valid_to IS NULL OR {alias}.valid_to > :now)"
        " AND NOT EXISTS (SELECT 1 FROM links sup WHERE sup.from_kind = 'record'"
        f" AND sup.from_id = {alias}.id AND sup.type = 'superseded_by')"
    )


class MemoryStore:
    """One agent's Store file, open."""

    def __init__(self, db: sqlite3.Connection, clock: Clock) -> None:
        """Wrap `db`; use `MemoryStore.open` to get one."""
        self.db = db
        self._clock = clock
        self.language = DEFAULT_LANGUAGE  # what `stems` are written and queried in
        self.settings = MemorySettings()  # the owning agent's, set by `open_store`

    @classmethod
    def open(
        cls, path: Path, clock: Clock, *, read_only: bool = False
    ) -> "MemoryStore":
        """Open `path`, creating and migrating it to the latest schema unless read-only.

        A read-only open (another agent's Store, for the Assistant) never writes the
        file: it refuses if the file is missing or older than this version of ea.
        """
        if read_only:
            if not path.exists():
                raise StoreMissing(
                    "that agent has no Store yet: ask it with `ea ask` instead"
                )
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, isolation_level=None)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(path, isolation_level=None)
        db.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
        db.execute("PRAGMA foreign_keys=ON")
        store = cls(db, clock)
        if read_only:
            if store.version() != len(STEPS):
                raise StoreMissing(
                    "that Store is not at this version of ea: its agent upgrades it"
                    " on its next write"
                )
            # Its stems are in the language it was last written in ("" = plain words).
            store.language = store.stored_language() or ""
        else:
            db.execute("PRAGMA journal_mode=WAL")
            store._migrate()
        return store

    def stored_language(self) -> str | None:
        """The language the file's `stems` were written in, None before the first."""
        row = self.db.execute(
            "SELECT value FROM meta WHERE key = 'language'"
        ).fetchone()
        return None if row is None else str(row[0])

    def version(self) -> int:
        """How many schema steps the file has had applied."""
        return int(self.db.execute("PRAGMA user_version").fetchone()[0])

    def _migrate(self) -> None:
        for number in range(self.version(), len(STEPS)):
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if self.version() > number:  # another process migrated first
                    self.db.execute("ROLLBACK")
                    continue
                for statement in STEPS[number]:
                    self.db.execute(statement)
                self.db.execute(f"PRAGMA user_version={number + 1}")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def current_record_ids(self) -> set[int]:
        """The ids of every current record (see `current_record_sql`)."""
        rows = self.db.execute(
            f"SELECT id FROM records WHERE {current_record_sql()}",
            {"now": self.now()},
        )
        return {row[0] for row in rows}

    def now(self) -> str:
        """The clock's time as the ISO text the file stores."""
        return self._clock().isoformat()

    def moment(self) -> datetime:
        """The clock's time as a datetime."""
        return datetime.fromisoformat(self.now())

    def today(self) -> date:
        """The clock's date."""
        return self.moment().date()

    @contextmanager
    def txn(self) -> Iterator[None]:
        """One write transaction: all of it lands, or none of it."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def log(
        self,
        action: Action,
        subject_kind: str,
        subject_id: int | str,
        actor: str,
        reason: str | None = None,
        **detail: object,
    ) -> None:
        """Append a change-log row; call inside the `txn()` of the change it records."""
        self.db.execute(
            "INSERT INTO change_log(at, actor, action, subject_kind, subject_id,"
            " reason, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                self.now(),
                actor,
                str(action),
                subject_kind,
                str(subject_id),
                reason,
                json.dumps(detail) if detail else None,
            ),
        )

    def close(self) -> None:
        """Close the file."""
        self.db.close()
