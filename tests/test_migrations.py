"""Alembic migrations must build exactly the schema the models describe."""

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from database.connection import Base

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


@pytest.fixture
def engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'migrate.db'}")
    yield eng
    eng.dispose()


def run(engine, *args):
    """Run an alembic command against `engine` instead of the app's database."""
    cfg = Config(str(ALEMBIC_INI))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        getattr(command, args[0])(cfg, *args[1:])


def test_migrations_match_models(engine):
    run(engine, "upgrade", "head")
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], (
        f"Models changed without a migration. Run: alembic revision --autogenerate\n{diff}"
    )


def test_downgrade_and_upgrade_again(engine):
    run(engine, "upgrade", "head")
    run(engine, "downgrade", "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    run(engine, "upgrade", "head")
    assert "audit_log" in inspect(engine).get_table_names()


def test_pre_migration_database_is_adopted(engine):
    """A Phase 1 database (built by create_all, no audit table) upgrades in place."""
    phase1_tables = [t for name, t in Base.metadata.tables.items() if name != "audit_log"]
    Base.metadata.create_all(engine, tables=phase1_tables)
    run(engine, "stamp", "0001")
    run(engine, "upgrade", "head")
    assert "audit_log" in inspect(engine).get_table_names()
