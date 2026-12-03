"""Database engine and session factory (SQLAlchemy 2.0, async).

Async access was chosen in phase 1 and recorded in ``docs/decisions.md``.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.infrastructure.config import Settings


class Base(DeclarativeBase):
    """Declarative base for ORM models (tables arrive in later phases)."""


def build_engine(settings: Settings) -> AsyncEngine:
    """Create an async engine; no connection is opened until first use."""
    return create_async_engine(
        settings.database_url,
        echo=settings.database_echo,
        pool_size=settings.database_pool_size,
        pool_timeout=settings.database_pool_timeout_seconds,
        pool_pre_ping=True,
    )


def build_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory bound to ``engine``."""
    return async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
