"""Alembic environment: uses the app's engine and models, so migrations always match config.py."""

from logging.config import fileConfig

from alembic import context

import database.models  # noqa: F401  (registers every model on Base.metadata)
from database.connection import Base, engine

if context.config.config_file_name:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)

# Tests and scripts can pass their own connection via config.attributes["connection"].
connectable = context.config.attributes.get("connection") or engine


def run_migrations() -> None:
    def configure(connection) -> None:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            render_as_batch=connection.dialect.name == "sqlite",  # SQLite can't ALTER most things
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()

    if hasattr(connectable, "connect"):
        with connectable.connect() as connection:
            configure(connection)
    else:
        configure(connectable)


run_migrations()
