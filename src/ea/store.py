"""The daemon store: SQLite through sync SQLAlchemy Core, in WAL mode.

Only the daemon migrates the store (`migrate`, run when it starts). Everything else
that opens it, the CLI included, asks `schema_state` first and refuses one that is not
`current`.

Items are append-only: triggers refuse DELETE on them, and UPDATE except of a progress
item that is still running (`update_progress`) and of an approval request or choice that
is still open or overdue (`revise_ask`), whose body may change until it is answered or
withdrawn.
"""

import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection, Engine, Row

metadata = sa.MetaData()

threads_table = sa.Table(
    "threads",
    metadata,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("title", sa.String, nullable=False),
    sa.Column("holder", sa.String, nullable=False),
    sa.Column("created_at", sa.String, nullable=False),
    sa.Column("updated_at", sa.String, nullable=False),
)

items_table = sa.Table(
    "items",
    metadata,
    sa.Column("seq", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("id", sa.String, nullable=False, unique=True),
    sa.Column("thread_id", sa.ForeignKey("threads.id"), nullable=False, index=True),
    sa.Column("type", sa.String, nullable=False),
    sa.Column("schema_version", sa.Integer, nullable=False),
    sa.Column("gist", sa.String, nullable=False),
    sa.Column("author", sa.String, nullable=False),
    sa.Column("body", sa.JSON, nullable=False),
    sa.Column("created_at", sa.String, nullable=False),
    sa.CheckConstraint("length(trim(gist)) > 0", name="ck_items_gist_not_blank"),
)

chat_sessions_table = sa.Table(
    "chat_sessions",
    metadata,
    sa.Column("thread_id", sa.ForeignKey("threads.id"), primary_key=True),
    sa.Column("holder", sa.String, primary_key=True),
    sa.Column("session_id", sa.String, nullable=False),
)

tasks_table = sa.Table(
    "tasks",
    metadata,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("name", sa.String, nullable=False, index=True),
    sa.Column("kind", sa.String, nullable=False),
    sa.Column("assignee", sa.String, nullable=False),
    sa.Column("requester", sa.String, nullable=False),
    sa.Column("status", sa.String, nullable=False),
    sa.Column("brief", sa.String, nullable=False),
    sa.Column("due", sa.String),
    sa.Column("not_before", sa.String),
    sa.Column("not_before_reason", sa.String),
    sa.Column("thread_id", sa.ForeignKey("threads.id")),
    sa.Column("parent_id", sa.ForeignKey("tasks.id")),
    sa.Column("result_gist", sa.String),
    sa.Column("result_refs", sa.JSON, nullable=False),
    sa.Column("block_reason", sa.String),
    sa.Column("max_turns", sa.Integer),
    sa.Column("max_seconds", sa.Float),
    sa.Column("model", sa.String),
    sa.Column("routine_id", sa.ForeignKey("routines.id", ondelete="SET NULL")),
    # How deep a signal chain the task's routine run sits in; 0 for any other task.
    sa.Column("signal_depth", sa.Integer, nullable=False, server_default="0"),
    # The routine whose run caused this task (made it, or made what made it), so a
    # chain of routines and tasks stays one chain; None for a task no routine caused.
    sa.Column("cause_routine_id", sa.String),
    # A routine run closed with `--quiet`: it had nothing to report.
    sa.Column("quiet", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("created_at", sa.String, nullable=False),
    sa.Column("updated_at", sa.String, nullable=False),
)

task_edges_table = sa.Table(
    "task_edges",
    metadata,
    sa.Column("task_id", sa.ForeignKey("tasks.id"), primary_key=True),
    sa.Column("blocker_id", sa.ForeignKey("tasks.id"), primary_key=True),
)

# The ledger item for a commitment in an agent's Store (see ea.commitment_tasks).
commitment_tasks_table = sa.Table(
    "commitment_tasks",
    metadata,
    sa.Column("task_id", sa.ForeignKey("tasks.id"), primary_key=True),
    sa.Column("agent", sa.String, nullable=False),
    sa.Column("record_ref", sa.String, nullable=False),
    sa.UniqueConstraint("agent", "record_ref"),
)

runs_table = sa.Table(
    "runs",
    metadata,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("task_id", sa.ForeignKey("tasks.id"), index=True),
    sa.Column("agent", sa.String, nullable=False),
    sa.Column("kind", sa.String, nullable=False),
    sa.Column("trigger", sa.String, nullable=False),
    sa.Column("model", sa.String),
    sa.Column("started_at", sa.String, nullable=False),
    sa.Column("ended_at", sa.String),
    sa.Column("turns", sa.Integer, nullable=False),
    sa.Column("input_tokens", sa.Integer, nullable=False),
    sa.Column("output_tokens", sa.Integer, nullable=False),
    sa.Column("cost_usd", sa.Float),
    sa.Column("outcome", sa.String, nullable=False),
    sa.Column("error_gist", sa.String),
    sa.Column("session_id", sa.String),
    sa.Column("transcript", sa.String),
    # A routine's run: how its result reached the routine's output (see ea.routine_output).
    sa.Column("delivery", sa.String),
    sa.Column("delivery_error", sa.String),
    # A command run has no task to name its routine, so it names the routine itself.
    sa.Column("routine_id", sa.String, index=True),
)

notices_table = sa.Table(
    "notices",
    metadata,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("agent", sa.String, nullable=False, index=True),
    sa.Column("thread_id", sa.ForeignKey("threads.id")),
    sa.Column("task_id", sa.ForeignKey("tasks.id")),
    sa.Column("run_id", sa.ForeignKey("runs.id")),
    sa.Column("gist", sa.String, nullable=False),
    sa.Column("urgent", sa.Boolean, nullable=False),
    sa.Column("created_at", sa.String, nullable=False),
    sa.Column("delivered_at", sa.String),
    # A routine's failure card on Home: one per routine, its count kept in place.
    sa.Column("routine_id", sa.String),
    sa.Column("count", sa.Integer, nullable=False, server_default="1"),
    sa.Column("kind", sa.String, nullable=False, server_default="failure"),
    # What else a card is about when it is not a routine's: `google:<account>`.
    sa.Column("card_key", sa.String),
)

rate_limits_table = sa.Table(
    "rate_limits",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("observed_at", sa.String, nullable=False),
    sa.Column("window", sa.String, nullable=False),
    sa.Column("status", sa.String, nullable=False),
    sa.Column("resets_at", sa.String),
)

held_asks_table = sa.Table(
    "held_asks",
    metadata,
    sa.Column("task_id", sa.ForeignKey("tasks.id"), primary_key=True),
    sa.Column("type", sa.String, nullable=False),
    sa.Column("gist", sa.String, nullable=False),
    sa.Column("author", sa.String, nullable=False),
    sa.Column("body", sa.JSON, nullable=False),
    sa.Column("created_at", sa.String, nullable=False),
)

push_subscriptions_table = sa.Table(
    "push_subscriptions",
    metadata,
    sa.Column("endpoint", sa.String, primary_key=True),
    sa.Column("p256dh", sa.String, nullable=False),
    sa.Column("auth", sa.String, nullable=False),
    sa.Column("created_at", sa.String, nullable=False),
)

settings_table = sa.Table(
    "settings",
    metadata,
    sa.Column("key", sa.String, primary_key=True),
    sa.Column("value", sa.String, nullable=False),
)

ACTIVE = "active"  # a routine that will fire at its `next_fire_at`
PAUSED = "paused"  # held, with a reason
SPENT = "spent"  # a one-shot that has fired


class TriggerType(StrEnum):
    """The tag of each kind of trigger, as stored in a routine's trigger JSON."""

    AT = "at"
    EVERY = "every"
    CRON = "cron"
    ON = "on"
    SILENCE = "silence"


routines_table = sa.Table(
    "routines",
    metadata,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("owner", sa.String, nullable=False, index=True),
    sa.Column("thread_id", sa.ForeignKey("threads.id")),
    # trigger, job and output are JSON objects tagged by "type"; see ea.routine_triggers and ea.routine_jobs.
    sa.Column("trigger", sa.JSON, nullable=False),
    sa.Column("job", sa.JSON, nullable=False),
    sa.Column("output", sa.JSON, nullable=False),
    # Columns later routine tickets fill; they are here so each does not need its own
    # migration (parallel tickets would collide on the revision chain).
    sa.Column("check_script", sa.String),
    sa.Column("catchup", sa.JSON),
    sa.Column("active_hours", sa.JSON),
    sa.Column("check_state", sa.JSON),
    # Fires skipped because the last run was still going: [{"at", "reason"}], newest last.
    sa.Column("skips", sa.JSON),
    sa.Column("state", sa.String, nullable=False),
    sa.Column("pause_reason", sa.String),
    sa.Column("consecutive_failures", sa.Integer, nullable=False),
    sa.Column("next_fire_at", sa.String, index=True),
    sa.Column("last_fired_at", sa.String),
    # A silence routine's: when the current window of silence began.
    sa.Column("silent_since", sa.String),
    sa.Column("created_at", sa.String, nullable=False),
    sa.Column("updated_at", sa.String, nullable=False),
)

signals_table = sa.Table(
    "signals",
    metadata,
    sa.Column("seq", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("id", sa.String, nullable=False, unique=True),
    # "task.done", "item.message", ...; the Integrations spec adds "mail.received" etc.
    sa.Column("type", sa.String, nullable=False, index=True),
    sa.Column("subject", sa.JSON, nullable=False),
    sa.Column("gist", sa.String, nullable=False),
    # The routine whose run caused the signal, if one did: it never fires on it.
    sa.Column("cause_routine_id", sa.String),
    sa.Column("depth", sa.Integer, nullable=False),
    sa.Column("created_at", sa.String, nullable=False, index=True),
)

# A signal waiting for a routine to gather it into a run.
signal_inbox_table = sa.Table(
    "signal_inbox",
    metadata,
    sa.Column(
        "routine_id",
        sa.ForeignKey("routines.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    sa.Column(
        "signal_seq",
        sa.ForeignKey("signals.seq", ondelete="CASCADE"),
        primary_key=True,
    ),
)

# Every auto-recall (message, the cards injected) and the `ea find`s that followed it;
# see `ea.recall_log`. Kept `log_days`, 90 by default.
recall_log_table = sa.Table(
    "recall_log",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("agent", sa.String, nullable=False, index=True),
    sa.Column("session", sa.String, nullable=False, index=True),
    sa.Column("message", sa.String, nullable=False),
    sa.Column("injected", sa.JSON, nullable=False),  # the refs injected, best first
    sa.Column("elapsed_ms", sa.Integer, nullable=False),
    sa.Column("at", sa.String, nullable=False, index=True),
)

recall_followups_table = sa.Table(
    "recall_followups",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column(
        "recall_id",
        sa.ForeignKey("recall_log.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    sa.Column("query", sa.String, nullable=False),
    sa.Column("at", sa.String, nullable=False),
)

# Which agent may use which secret (secret x agent); see `ea.credentials`. The vault
# holds the values, never this table.
secret_grants_table = sa.Table(
    "secret_grants",
    metadata,
    sa.Column("secret", sa.String, primary_key=True),
    sa.Column("agent", sa.String, primary_key=True),
)

# Every use of a secret, or refusal to use it: who, what, which verb and its tag,
# when, and how it went. Never a value.
secret_uses_table = sa.Table(
    "secret_uses",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("agent", sa.String, nullable=False, index=True),
    sa.Column("secret", sa.String, nullable=False, index=True),
    sa.Column("verb", sa.String, nullable=False),
    sa.Column("tag", sa.String, nullable=False),
    sa.Column("at", sa.String, nullable=False),
    sa.Column("outcome", sa.String, nullable=False),
)

# When each secret was first stored, so one never used can still age toward the 90-day flag.
secret_meta_table = sa.Table(
    "secret_meta",
    metadata,
    sa.Column("secret", sa.String, primary_key=True),
    sa.Column("set_at", sa.String, nullable=False),
)

# Every flip of a feature (off, pending, on): which, to what, by whom, when.
feature_flips_table = sa.Table(
    "feature_flips",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("feature", sa.String, nullable=False, index=True),
    sa.Column("state", sa.String, nullable=False),
    sa.Column("missing", sa.String),
    sa.Column("by", sa.String, nullable=False),
    sa.Column("at", sa.String, nullable=False),
)

Clock = Callable[[], datetime]
SchemaState = Literal["missing", "outdated", "current"]

ITEM_SCHEMA_VERSION = 1
GIST_MAX = 200
ASK_TYPES = ("approval_request", "choice", "secret_request")


@dataclass(frozen=True)
class PushSubscription:
    """One device's Web Push subscription."""

    endpoint: str
    p256dh: str
    auth: str


@dataclass(frozen=True)
class Thread:
    """A conversation about one thing, held by one agent."""

    id: str
    title: str
    holder: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Item:
    """One typed, append-only entry in a thread."""

    seq: int
    id: str
    thread_id: str
    type: str
    schema_version: int
    gist: str
    author: str
    body: dict[str, Any]
    created_at: str


HELD_THREAD = ""  # the thread id of an ask held for Home, which has none


def _held_item(  # noqa: PLR0913, PLR0917 -- an item's parts
    task_id: str,
    type_: str,
    gist: str,
    author: str,
    body: dict[str, Any],
    created_at: str,
) -> Item:
    return Item(
        seq=0,
        id=task_id,
        thread_id=HELD_THREAD,
        type=type_,
        schema_version=ITEM_SCHEMA_VERSION,
        gist=gist,
        author=author,
        body=body,
        created_at=created_at,
    )


def _held_row(row: Row[Any]) -> Item:
    m = row._mapping
    return _held_item(
        m["task_id"], m["type"], m["gist"], m["author"], m["body"], m["created_at"]
    )


def make_gist(text: str) -> str:
    """Return the first line of `text`, cut to the gist limit."""
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line if len(line) <= GIST_MAX else line[: GIST_MAX - 1] + "…"


def _url(db_path: Path) -> str:
    return f"sqlite:///{db_path}"


def alembic_config(db_path: Path) -> Config:
    """Alembic's config for the store at `db_path`, with the packaged migrations."""
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    config.set_main_option("sqlalchemy.url", _url(db_path).replace("%", "%%"))
    return config


def migrate(db_path: Path) -> None:
    """Bring the store at `db_path` to the newest schema, creating it if absent."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    command.upgrade(alembic_config(db_path), "head")


def schema_state(db_path: Path) -> SchemaState:
    """Say whether the store is absent, at another revision than the code, or current."""
    if not db_path.exists():
        return "missing"
    head = ScriptDirectory.from_config(alembic_config(db_path)).get_current_head()
    engine = sa.create_engine(_url(db_path))
    try:
        with engine.connect() as conn:
            has_table = sa.inspect(conn).has_table("alembic_version")
            revision = (
                conn.execute(
                    sa.text("SELECT version_num FROM alembic_version")
                ).scalar()
                if has_table
                else None
            )
    finally:
        engine.dispose()
    return "current" if revision == head else "outdated"


def _connect(db_path: Path) -> Engine:
    engine = sa.create_engine(_url(db_path))

    @sa.event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: sqlite3.Connection, _record: object) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


class Store:
    """Threads, items and chat-session ids, in the daemon's SQLite file."""

    def __init__(self, db_path: Path, clock: Clock) -> None:
        """Open the (already migrated) store at `db_path`; `clock` stamps rows."""
        self._engine = _connect(db_path)
        self._clock = clock
        self._revision = 0
        sa.event.listen(self._engine, "commit", self._committed)

    def close(self) -> None:
        """Release the connections."""
        self._engine.dispose()

    @property
    def engine(self) -> Engine:
        """The connection pool, for the ledger's queries."""
        return self._engine

    def _committed(self, _conn: Connection) -> None:
        self._revision += 1

    @property
    def revision(self) -> int:
        """How many writes have been committed: a view that sees it move asks again."""
        return self._revision

    def now(self) -> datetime:
        """The current time, from the injected clock."""
        return self._clock()

    def _now(self) -> str:
        return self._clock().isoformat()

    def create_thread(self, title: str, holder: str) -> Thread:
        """Add a thread held by `holder`."""
        now = self._now()
        row = {
            "id": uuid.uuid4().hex,
            "title": title,
            "holder": holder,
            "created_at": now,
            "updated_at": now,
        }
        with self._engine.begin() as conn:
            conn.execute(sa.insert(threads_table).values(**row))
        return Thread(**row)

    def get_thread(self, thread_id: str) -> Thread | None:
        """Return the thread, or None if there is none by that id."""
        with self._engine.connect() as conn:
            row = conn.execute(
                sa.select(threads_table).where(threads_table.c.id == thread_id)
            ).one_or_none()
        return Thread(**row._mapping) if row else None

    def list_threads(self) -> list[Thread]:
        """Return every thread, most recently active first."""
        stmt = sa.select(threads_table).order_by(threads_table.c.updated_at.desc())
        with self._engine.connect() as conn:
            return [Thread(**r._mapping) for r in conn.execute(stmt)]

    def latest_gists(self) -> dict[str, str]:
        """Return each thread's latest item's gist, by thread id."""
        newest = (
            sa.select(sa.func.max(items_table.c.seq))
            .group_by(items_table.c.thread_id)
            .scalar_subquery()
        )
        stmt = sa.select(items_table.c.thread_id, items_table.c.gist).where(
            items_table.c.seq.in_(newest)
        )
        with self._engine.connect() as conn:
            return {row.thread_id: row.gist for row in conn.execute(stmt)}

    def add_item(
        self,
        thread_id: str,
        type_: str,
        gist: str,
        body: dict[str, Any],
        author: str,
    ) -> Item:
        """Append an item to a thread. The gist is required and may not be blank."""
        now = self._now()
        item_id = uuid.uuid4().hex
        with self._engine.begin() as conn:
            result = conn.execute(
                sa.insert(items_table).values(
                    id=item_id,
                    thread_id=thread_id,
                    type=type_,
                    schema_version=ITEM_SCHEMA_VERSION,
                    gist=gist,
                    author=author,
                    body=body,
                    created_at=now,
                )
            )
            conn.execute(
                sa.update(threads_table)
                .where(threads_table.c.id == thread_id)
                .values(updated_at=now)
            )
        return Item(
            seq=int(result.lastrowid),
            id=item_id,
            thread_id=thread_id,
            type=type_,
            schema_version=ITEM_SCHEMA_VERSION,
            gist=gist,
            author=author,
            body=body,
            created_at=now,
        )

    def list_items(self, thread_id: str, after: int = 0) -> list[Item]:
        """Return a thread's items with seq above `after`, oldest first."""
        stmt = (
            sa.select(items_table)
            .where(items_table.c.thread_id == thread_id, items_table.c.seq > after)
            .order_by(items_table.c.seq)
        )
        with self._engine.connect() as conn:
            return [Item(**r._mapping) for r in conn.execute(stmt)]

    def revisable_items(self, thread_id: str, upto: int) -> list[Item]:
        """Return the thread's progress and ask items with seq up to `upto`.

        These are the items that change in place, so a client that has already seen
        them is sent them again to catch up.
        """
        stmt = (
            sa.select(items_table)
            .where(
                items_table.c.thread_id == thread_id,
                items_table.c.seq <= upto,
                items_table.c.type.in_(("progress", *ASK_TYPES)),
            )
            .order_by(items_table.c.seq)
        )
        with self._engine.connect() as conn:
            return [Item(**r._mapping) for r in conn.execute(stmt)]

    def find_live_progress(self, thread_id: str, task: str) -> Item | None:
        """Return the thread's still-running progress item for `task`, if any."""
        stmt = sa.select(items_table).where(
            items_table.c.thread_id == thread_id,
            items_table.c.type == "progress",
            sa.func.json_extract(items_table.c.body, "$.task") == task,
            sa.func.json_extract(items_table.c.body, "$.state") == "running",
        )
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return Item(**row._mapping) if row else None

    def live_progress_for_task(self, task: str) -> list[Item]:
        """Return every still-running progress item for `task`, in any thread."""
        stmt = sa.select(items_table).where(
            items_table.c.type == "progress",
            sa.func.json_extract(items_table.c.body, "$.task") == task,
            sa.func.json_extract(items_table.c.body, "$.state") == "running",
        )
        with self._engine.connect() as conn:
            return [Item(**r._mapping) for r in conn.execute(stmt)]

    def update_progress(self, item: Item, gist: str, body: dict[str, Any]) -> Item:
        """Rewrite a running progress item's gist and body, keeping its place."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(items_table)
                .where(items_table.c.id == item.id)
                .values(gist=gist, body=body)
            )
            conn.execute(
                sa.update(threads_table)
                .where(threads_table.c.id == item.thread_id)
                .values(updated_at=self._now())
            )
        return Item(**{**item.__dict__, "gist": gist, "body": body})

    def get_item(self, thread_id: str, item_id: str) -> Item | None:
        """Return the thread's item with this id, or None."""
        stmt = sa.select(items_table).where(
            items_table.c.thread_id == thread_id, items_table.c.id == item_id
        )
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return Item(**row._mapping) if row else None

    def find_ask(self, task_id: str) -> Item | None:
        """Return the approval request or choice filed for this ledger task, if any."""
        stmt = sa.select(items_table).where(
            items_table.c.type.in_(ASK_TYPES),
            sa.func.json_extract(items_table.c.body, "$.task_id") == task_id,
        )
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return Item(**row._mapping) if row else None

    def open_asks(self) -> list[Item]:
        """Return the approval requests and choices still waiting on the principal."""
        stmt = (
            sa.select(items_table)
            .where(
                items_table.c.type.in_(ASK_TYPES),
                sa.func.json_extract(items_table.c.body, "$.state") == "open",
            )
            .order_by(items_table.c.seq)
        )
        with self._engine.connect() as conn:
            return [Item(**r._mapping) for r in conn.execute(stmt)]

    def waiting_asks(self) -> list[Item]:
        """Return the asks the principal can still answer: open, or past needed-by."""
        stmt = (
            sa.select(items_table)
            .where(
                items_table.c.type.in_(ASK_TYPES),
                sa.func.json_extract(items_table.c.body, "$.state").in_(
                    ("open", "overdue")
                ),
            )
            .order_by(items_table.c.seq)
        )
        with self._engine.connect() as conn:
            return [Item(**r._mapping) for r in conn.execute(stmt)]

    def revise_ask(self, item: Item, body: dict[str, Any]) -> Item:
        """Rewrite an open or overdue ask's body (its state, its answer), in place."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(items_table)
                .where(items_table.c.id == item.id)
                .values(body=body)
            )
            conn.execute(
                sa.update(threads_table)
                .where(threads_table.c.id == item.thread_id)
                .values(updated_at=self._now())
            )
        return Item(**{**item.__dict__, "body": body})

    # --- asks held for Home: filed by a session with no thread -----------------------

    def add_held_ask(
        self, task_id: str, type_: str, gist: str, body: dict[str, Any], author: str
    ) -> Item:
        """Keep an ask that has no thread; its item id is its task's id."""
        now = self._now()
        with self._engine.begin() as conn:
            conn.execute(
                sa.insert(held_asks_table).values(
                    task_id=task_id,
                    type=type_,
                    gist=gist,
                    author=author,
                    body=body,
                    created_at=now,
                )
            )
        return _held_item(task_id, type_, gist, author, body, now)

    def get_held_ask(self, task_id: str) -> Item | None:
        """Return the ask held for this task, or None."""
        stmt = sa.select(held_asks_table).where(held_asks_table.c.task_id == task_id)
        with self._engine.connect() as conn:
            row = conn.execute(stmt).first()
        return _held_row(row) if row else None

    def waiting_held_asks(self) -> list[Item]:
        """Return the held asks the principal can still answer: open, or overdue."""
        stmt = (
            sa.select(held_asks_table)
            .where(
                sa.func.json_extract(held_asks_table.c.body, "$.state").in_(
                    ("open", "overdue")
                )
            )
            .order_by(held_asks_table.c.created_at)
        )
        with self._engine.connect() as conn:
            return [_held_row(r) for r in conn.execute(stmt)]

    def revise_held_ask(self, item: Item, body: dict[str, Any]) -> Item:
        """Rewrite a held ask's body (its state, its answer), in place."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.update(held_asks_table)
                .where(held_asks_table.c.task_id == item.id)
                .values(body=body)
            )
        return Item(**{**item.__dict__, "body": body})

    def item_seq(self, thread_id: str, item_id: str) -> int | None:
        """Return the seq of the thread's item with this id, or None."""
        stmt = sa.select(items_table.c.seq).where(
            items_table.c.thread_id == thread_id, items_table.c.id == item_id
        )
        with self._engine.connect() as conn:
            return conn.execute(stmt).scalar()

    def get_session_id(self, thread_id: str, holder: str) -> str | None:
        """Return the chat session id kept for this thread and holder, if any."""
        stmt = sa.select(chat_sessions_table.c.session_id).where(
            chat_sessions_table.c.thread_id == thread_id,
            chat_sessions_table.c.holder == holder,
        )
        with self._engine.connect() as conn:
            return conn.execute(stmt).scalar()

    def set_session_id(self, thread_id: str, holder: str, session_id: str) -> None:
        """Keep `session_id` as the thread-and-holder pair's chat session."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.delete(chat_sessions_table).where(
                    chat_sessions_table.c.thread_id == thread_id,
                    chat_sessions_table.c.holder == holder,
                )
            )
            conn.execute(
                sa.insert(chat_sessions_table).values(
                    thread_id=thread_id, holder=holder, session_id=session_id
                )
            )

    def add_push_subscription(self, sub: PushSubscription) -> None:
        """Keep a device's subscription; the same endpoint replaces its old keys."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.delete(push_subscriptions_table).where(
                    push_subscriptions_table.c.endpoint == sub.endpoint
                )
            )
            conn.execute(
                sa.insert(push_subscriptions_table).values(
                    **sub.__dict__, created_at=self._now()
                )
            )

    def remove_push_subscription(self, endpoint: str) -> None:
        """Forget a device's subscription, if it has one."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.delete(push_subscriptions_table).where(
                    push_subscriptions_table.c.endpoint == endpoint
                )
            )

    def push_subscriptions(self) -> list[PushSubscription]:
        """Every subscribed device, oldest first."""
        stmt = sa.select(
            push_subscriptions_table.c.endpoint,
            push_subscriptions_table.c.p256dh,
            push_subscriptions_table.c.auth,
        ).order_by(push_subscriptions_table.c.created_at)
        with self._engine.connect() as conn:
            return [PushSubscription(*row) for row in conn.execute(stmt)]

    def setting(self, key: str) -> str | None:
        """Return a daemon setting, or None."""
        stmt = sa.select(settings_table.c.value).where(settings_table.c.key == key)
        with self._engine.connect() as conn:
            return conn.execute(stmt).scalar()

    def set_setting(self, key: str, value: str) -> None:
        """Keep `value` under `key`, replacing any."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.text("INSERT OR REPLACE INTO settings (key, value) VALUES (:k, :v)"),
                {"k": key, "v": value},
            )

    def set_setting_once(self, key: str, value: str) -> str:
        """Keep `value` under `key` unless one is kept; return what is kept."""
        with self._engine.begin() as conn:
            conn.execute(
                sa.text("INSERT OR IGNORE INTO settings (key, value) VALUES (:k, :v)"),
                {"k": key, "v": value},
            )
            return str(
                conn.execute(
                    sa.select(settings_table.c.value).where(settings_table.c.key == key)
                ).scalar()
            )
