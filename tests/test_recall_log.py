"""The recall log in the daemon store: its migration, its retention, and the links from
`ea find`s to the recall they followed.

Internals, with reason: the log is the daemon's table, its migration and the clock-driven
retention have no verb; the CLI path is covered in test_memory_recall_hook."""

import sqlalchemy as sa
from alembic import command

from ea.recall_log import RecallLog
from ea.store import Store, alembic_config, migrate
from helpers import ManualClock


def make(tmp_path):
    db = tmp_path / "ea.db"
    migrate(db)
    clock = ManualClock()
    return Store(db, clock=clock), clock, db


def entry(log, message="hello", session="s1", *, keep_days=90, injected=None):
    log.record(
        agent="assistant",
        session=session,
        message=message,
        injected=injected or [],
        elapsed_ms=3,
        keep_days=keep_days,
    )


def messages(store):
    with store.engine.connect() as conn:
        return [m for (m,) in conn.execute(sa.text("SELECT message FROM recall_log"))]


def test_the_migration_upgrades_a_store_that_has_data_without_losing_it(tmp_path):
    """From the store as the last release shipped it (0015): built by migrating there."""
    db = tmp_path / "ea.db"
    command.upgrade(alembic_config(db), "0015")
    engine = sa.create_engine(f"sqlite:///{db}")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO threads (id, title, holder, created_at, updated_at) "
                "VALUES ('t1', 'kept', 'assistant', 'x', 'x')"
            )
        )

    command.upgrade(alembic_config(db), "head")

    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT title FROM threads")).scalar() == "kept"
        assert conn.execute(sa.text("SELECT count(*) FROM recall_log")).scalar() == 0
        assert (
            conn.execute(sa.text("SELECT count(*) FROM recall_followups")).scalar() == 0
        )
    command.check(alembic_config(db))


def test_the_migration_downgrades_cleanly(tmp_path):
    db = tmp_path / "ea.db"
    migrate(db)

    command.downgrade(alembic_config(db), "0015")

    tables = sa.inspect(sa.create_engine(f"sqlite:///{db}")).get_table_names()
    assert "recall_log" not in tables
    assert "recall_followups" not in tables


def test_entries_older_than_ninety_days_are_removed_on_the_next_recall(tmp_path):
    store, clock, _db = make(tmp_path)
    log = RecallLog(store)
    entry(log, "old")
    clock.advance(89 * 86400)
    entry(log, "recent")
    clock.advance(2 * 86400)  # "old" is now 91 days old, "recent" 2

    entry(log, "new")

    assert messages(store) == ["recent", "new"]


def test_retention_is_the_agents_setting(tmp_path):
    store, clock, _db = make(tmp_path)
    log = RecallLog(store)
    entry(log, "old")
    clock.advance(8 * 86400)

    entry(log, "new", keep_days=7)

    assert messages(store) == ["new"]


def test_removing_an_entry_removes_its_follow_ups(tmp_path):
    store, clock, _db = make(tmp_path)
    log = RecallLog(store)
    entry(log, "old")
    assert log.follow_up("s1", "a query")
    clock.advance(91 * 86400)

    entry(log, "new")

    with store.engine.connect() as conn:
        assert (
            conn.execute(sa.text("SELECT count(*) FROM recall_followups")).scalar() == 0
        )


def test_one_agents_recall_removes_an_idle_agents_expired_entries(tmp_path):
    store, clock, _db = make(tmp_path)
    log = RecallLog(store)
    entry(log, "idle agent's old")
    clock.advance(91 * 86400)

    log.record(
        agent="researcher",
        session="s2",
        message="theirs",
        injected=[],
        elapsed_ms=1,
        keep_days=90,
    )

    assert messages(store) == ["theirs"]


def test_pruning_at_start_removes_every_agents_expired_entries_by_its_retention(
    tmp_path,
):
    store, clock, _db = make(tmp_path)
    log = RecallLog(store, lambda agent: 7 if agent == "assistant" else 90)
    entry(log, "assistant old")
    log.record(
        agent="researcher",
        session="s2",
        message="researcher old",
        injected=[],
        elapsed_ms=1,
        keep_days=90,
    )
    clock.advance(8 * 86400)

    log.prune()

    assert messages(store) == ["researcher old"]


def test_a_follow_up_with_no_recall_in_its_session_is_not_linked(tmp_path):
    store, _clock, _db = make(tmp_path)

    assert RecallLog(store).follow_up("s1", "dentist") is False


def test_touched_is_the_entities_a_sessions_recalls_injected(tmp_path):
    store, _clock, _db = make(tmp_path)
    log = RecallLog(store)
    entry(log, "one", injected=["e2", "r7"])
    entry(log, "two", injected=["e5"])
    entry(log, "elsewhere", session="s2", injected=["e9"])

    assert log.touched("s1") == frozenset({2, 5})
