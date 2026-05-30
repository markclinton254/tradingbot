"""Database engine/session management and schema initialisation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from tradingbot.config import Settings, get_settings
from tradingbot.db.models import Base
from tradingbot.logging_config import get_logger

logger = get_logger(__name__)

_engine: Engine | None = None
_SessionFactory: sessionmaker[Session] | None = None


def _create_database_if_missing(settings: Settings) -> None:
    """Create the target MySQL database if it does not yet exist.

    No-op for SQLite (database is the file itself).
    """
    url = settings.sqlalchemy_url
    if url.startswith("sqlite"):
        return
    server_engine = create_engine(settings.server_url, pool_pre_ping=True)
    try:
        with server_engine.connect() as conn:
            conn.execute(
                text(
                    f"CREATE DATABASE IF NOT EXISTS `{settings.db_name}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
            )
            conn.commit()
            logger.info("Ensured database '%s' exists", settings.db_name)
    finally:
        server_engine.dispose()


def get_engine(settings: Settings | None = None) -> Engine:
    """Return a process-wide SQLAlchemy engine, creating it on first use."""
    global _engine, _SessionFactory
    if _engine is not None:
        return _engine

    settings = settings or get_settings()
    _engine = create_engine(
        settings.sqlalchemy_url,
        pool_pre_ping=True,
        pool_recycle=3600,
        future=True,
    )
    _SessionFactory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def init_db(settings: Settings | None = None) -> Engine:
    """Create the database (if needed) and all tables. Returns the engine."""
    settings = settings or get_settings()
    _create_database_if_missing(settings)
    engine = get_engine(settings)
    Base.metadata.create_all(engine)
    logger.info("Database schema initialised (%d tables)", len(Base.metadata.tables))
    return engine


def get_session() -> Session:
    """Return a new ORM session."""
    if _SessionFactory is None:
        get_engine()
    assert _SessionFactory is not None
    return _SessionFactory()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transactional scope around a series of operations."""
    session = get_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


class Database:
    """Convenience wrapper bundling engine + session helpers for an explicit
    :class:`Settings` instance (useful for tests with isolated configs)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def init(self) -> Engine:
        return init_db(self.settings)

    @contextmanager
    def session(self) -> Iterator[Session]:
        with session_scope() as s:
            yield s


def reset_engine() -> None:
    """Dispose and clear the cached engine (primarily for tests)."""
    global _engine, _SessionFactory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None
