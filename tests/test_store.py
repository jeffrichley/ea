import pytest
import sqlalchemy as sa
from alembic import command

from ea.store import Store, alembic_config, migrate, schema_state
from helpers import fixed_clock


@pytest.fixture
def store(tmp_path):
    migrate(tmp_path / "ea.db")
    return Store(tmp_path / "ea.db", clock=fixed_clock())


def test_upgrade_from_empty_reaches_head(tmp_path):
    db = tmp_path / "ea.db"
    assert schema_state(db) == "missing"

    migrate(db)

    assert schema_state(db) == "current"


def test_models_and_migrations_agree(tmp_path):
    """`alembic check`: the migrations produce what the table definitions say."""
    db = tmp_path / "ea.db"
    migrate(db)

    command.check(alembic_config(db))


def test_a_store_at_an_unknown_revision_is_outdated(tmp_path):
    db = tmp_path / "ea.db"
    migrate(db)
    engine = sa.create_engine(f"sqlite:///{db}")
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE alembic_version SET version_num = 'ffff'"))

    assert schema_state(db) == "outdated"


def test_store_uses_wal(store, tmp_path):
    store.create_thread("Hello", holder="assistant")
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'ea.db'}")
    with engine.connect() as conn:
        mode = conn.execute(sa.text("PRAGMA journal_mode")).scalar()

    assert mode == "wal"


def test_items_come_back_in_order_and_after_a_seq(store):
    thread = store.create_thread("Hello", holder="assistant")
    first = store.add_item(thread.id, "message", "one", {"text": "one"}, "principal")
    second = store.add_item(thread.id, "message", "two", {"text": "two"}, "assistant")

    assert [i.gist for i in store.list_items(thread.id)] == ["one", "two"]
    assert [i.id for i in store.list_items(thread.id, after=first.seq)] == [second.id]


def test_an_item_needs_a_gist(store):
    thread = store.create_thread("Hello", holder="assistant")

    with pytest.raises(sa.exc.IntegrityError):
        store.add_item(thread.id, "message", "  ", {}, "principal")


def test_items_are_append_only(store, tmp_path):
    thread = store.create_thread("Hello", holder="assistant")
    store.add_item(thread.id, "message", "one", {}, "principal")
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'ea.db'}")

    with pytest.raises(sa.exc.DBAPIError), engine.begin() as conn:
        conn.execute(sa.text("UPDATE items SET gist = 'changed'"))
    with pytest.raises(sa.exc.DBAPIError), engine.begin() as conn:
        conn.execute(sa.text("DELETE FROM items"))


def test_a_threads_session_id_is_kept_per_holder(store):
    thread = store.create_thread("Hello", holder="assistant")
    assert store.get_session_id(thread.id, "assistant") is None

    store.set_session_id(thread.id, "assistant", "s1")
    store.set_session_id(thread.id, "assistant", "s2")

    assert store.get_session_id(thread.id, "assistant") == "s2"
    assert store.get_session_id(thread.id, "other") is None
