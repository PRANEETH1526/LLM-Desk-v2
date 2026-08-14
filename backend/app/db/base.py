"""Async SQLAlchemy engine, session factory, and declarative base.

The engine is created from ``DATABASE_URL``. Postgres (asyncpg) is used in
production; SQLite (aiosqlite) in dev/test. The session factory yields
``AsyncSession`` instances via the FastAPI dependency in ``app.api.deps``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine():
    settings = get_settings()
    connect_args = {}
    is_sqlite = settings.database_url.startswith("sqlite")
    if is_sqlite:
        # Disable thread check for async pooling; allow waiting on locks.
        connect_args["check_same_thread"] = False
        connect_args["timeout"] = 30
    eng = create_async_engine(
        settings.database_url,
        echo=False,
        future=True,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
    if is_sqlite:
        # WAL + busy timeout so the background agent task and request handlers can
        # write concurrently without "database is locked".
        @event.listens_for(eng.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _):  # pragma: no cover - driver hook
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

    return eng


engine = _make_engine()
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


async def create_all() -> None:
    """Create tables directly (used by tests and first-run dev bootstrap).

    Production uses Alembic migrations instead.
    """
    # Import models so they register on Base.metadata.
    from app.db import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
