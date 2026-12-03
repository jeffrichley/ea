"""Alembic environment: migrations run against the URL in the config."""

from alembic import context
from sqlalchemy import create_engine

from ea.store import metadata

config = context.config
connectable = create_engine(config.get_main_option("sqlalchemy.url") or "")
with connectable.connect() as connection:
    context.configure(connection=connection, target_metadata=metadata)
    with context.begin_transaction():
        context.run_migrations()
connectable.dispose()
