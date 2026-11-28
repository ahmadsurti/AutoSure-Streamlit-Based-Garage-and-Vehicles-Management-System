"""Alembic environment: migrates the database configured in config.py.

SQLite note: Alembic changes a SQLite table by rebuilding it (copy, drop, rename). With
foreign keys enforced, dropping a table that other rows point at is refused, so
migrations use their own connection with foreign-key checks OFF, as Alembic recommends.
The whole migration still runs in one transaction and rolls back on failure.
"""

from logging.config import fileConfig

from alembic import context

import config
import database.models  # noqa: F401  (registers every model on Base.metadata)
from database.connection import Base, make_engine

if context.config.config_file_name:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)

# Tests point migrations at a scratch database with config.attributes["url"].
url = context.config.attributes.get("url") or config.app_config.DATABASE_URL
engine = make_engine(url, foreign_keys=False)

with engine.begin() as connection:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=connection.dialect.name == "sqlite",  # SQLite can't ALTER most things
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
