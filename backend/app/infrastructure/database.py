"""Database engine and session factory (SQLAlchemy 2.0, async).

Async access was chosen in phase 1 and recorded in ``docs/decisions.md``.
"""

from __future__ import annotations

import logging
import re

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.domain.errors import AppError, ErrorCode
from app.infrastructure.config import Settings

logger = logging.getLogger(__name__)

_VECTOR_TYPE_RE = re.compile(r"vector\((\d+)\)")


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


async def verify_vector_dimension(
    session_factory: async_sessionmaker[AsyncSession],
    expected_dimension: int,
) -> None:
    """Fail fast when the pgvector column does not match the embedding provider.

    A reachable database with a mismatched column is a configuration error: writing
    vectors of the wrong width would either fail at insert time or, worse, silently
    poison the active index. An unreachable database is only logged here because
    health checks and each request already surface ``DATABASE_ERROR``.
    """
    statement = text(
        "SELECT format_type(a.atttypid, a.atttypmod) "
        "FROM pg_attribute a "
        "JOIN pg_class c ON c.oid = a.attrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relname = 'document_chunks' "
        "AND a.attname = 'embedding' "
        "AND n.nspname = current_schema() "
        "AND NOT a.attisdropped"
    )
    try:
        async with session_factory() as session:
            column_type = (await session.execute(statement)).scalar_one_or_none()
    except (SQLAlchemyError, OSError):
        # asyncpg may raise a bare ConnectionRefusedError before SQLAlchemy wraps it.
        logger.warning("Skipped pgvector dimension check: database is unavailable")
        return

    if column_type is None:
        logger.warning("Skipped pgvector dimension check: document_chunks is missing")
        return

    match = _VECTOR_TYPE_RE.fullmatch(str(column_type))
    if match is None or int(match.group(1)) != expected_dimension:
        logger.error(
            "pgvector dimension mismatch: column=%s expected=%s",
            column_type,
            expected_dimension,
        )
        raise AppError(
            ErrorCode.EMBEDDING_PROVIDER_ERROR,
            "The pgvector column dimension does not match EMBEDDING_DIM. "
            "Apply the current migration and re-index the sources.",
        )
