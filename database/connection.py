"""Database engine and sessions. Works with SQLite (default) and PostgreSQL."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import MetaData, create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

import config


class Base(DeclarativeBase):
    # Predictable constraint names, so Alembic migrations can alter/drop them on any database.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def make_engine(url: str, foreign_keys: bool = True) -> Engine:
    """Create an engine. `foreign_keys=False` is only for SQLite schema migrations."""
    if not url.startswith("sqlite"):
        return create_engine(url, pool_size=10, max_overflow=20, pool_pre_ping=True)

    # Streamlit reruns scripts on different threads; SQLite needs this to share a file.
    eng = create_engine(url, connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def _on_connect(dbapi_conn, _record):
        # Python's sqlite3 driver doesn't wrap schema changes (DDL) in transactions, so a
        # failed migration could be left half-applied. Take over BEGIN ourselves (the
        # SQLAlchemy-documented recipe) so every transaction, DDL included, is atomic.
        dbapi_conn.isolation_level = None
        dbapi_conn.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")

    @event.listens_for(eng, "begin")
    def _on_begin(conn):
        conn.exec_driver_sql("BEGIN")

    return eng


engine = make_engine(config.app_config.DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@contextmanager
def get_session() -> Iterator[Session]:
    """`with get_session() as db:` gives a session that always closes, and rolls back on error."""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def test_connection() -> tuple[bool, str]:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "Database connection successful!"
    except Exception as exc:
        return False, f"Database connection failed: {exc}"


if __name__ == "__main__":
    print(test_connection()[1])
