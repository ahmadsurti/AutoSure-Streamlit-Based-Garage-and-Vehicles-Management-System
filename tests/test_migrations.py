"""Alembic migrations must build exactly the schema the models describe, and upgrade real data."""

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from database.connection import Base, make_engine

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"


@pytest.fixture
def url(tmp_path):
    return f"sqlite:///{tmp_path / 'migrate.db'}"


@pytest.fixture
def engine(url):
    """Configured exactly like the app's engine (foreign keys enforced)."""
    eng = make_engine(url)
    yield eng
    eng.dispose()


def alembic(url, cmd, *args):
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["url"] = url
    getattr(command, cmd)(cfg, *args)


def test_migrations_match_models(url, engine):
    alembic(url, "upgrade", "head")
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], (
        f"Models changed without a migration. Run: alembic revision --autogenerate\n{diff}"
    )


def test_downgrade_and_upgrade_again(url, engine):
    alembic(url, "upgrade", "head")
    alembic(url, "downgrade", "base")
    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}
    alembic(url, "upgrade", "head")
    assert "service_reminders" in inspect(engine).get_table_names()


def test_upgrade_keeps_linked_data(url, engine):
    """Regression: SQLite table rebuilds failed on FK-linked rows and left the DB half-migrated."""
    alembic(url, "upgrade", "0001")
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE alembic_version"))  # a Phase 1 DB made by create_all()
        conn.execute(text("INSERT INTO customers (id, name) VALUES (1, 'Arjun')"))
        conn.execute(
            text(
                "INSERT INTO vehicles (id, customer_id, make, model) VALUES (1, 1, 'Tata', 'Nexon')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO service_orders (order_number, customer_id, vehicle_id, status) "
                "VALUES ('WO-1', 1, 1, 'pending')"
            )
        )
    alembic(url, "stamp", "0001")
    alembic(url, "upgrade", "head")

    with engine.connect() as conn:
        assert conn.execute(text("SELECT make FROM vehicles")).scalar() == "Tata"
        assert conn.execute(text("SELECT vehicle_id FROM service_orders")).scalar() == 1
        assert conn.execute(text("SELECT reminders_opt_out FROM vehicles")).scalar() == 0
        assert conn.execute(text("PRAGMA foreign_key_check")).fetchall() == []
    assert "_alembic_tmp_vehicles" not in inspect(engine).get_table_names()


def test_sqlite_ddl_is_transactional(engine):
    """A failure after a CREATE TABLE rolls the CREATE back too (no half-applied changes)."""
    with pytest.raises(RuntimeError), engine.begin() as conn:
        conn.execute(text("CREATE TABLE half_done (id INTEGER)"))
        raise RuntimeError("migration step failed")
    assert "half_done" not in inspect(engine).get_table_names()
