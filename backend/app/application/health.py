"""Application service: database connectivity probe used by the health endpoint."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.errors import DatabaseUnavailableError

logger = logging.getLogger(__name__)

_PROBE_STATEMENT = text("SELECT 1")


async def check_database(session: AsyncSession, *, timeout_seconds: float) -> None:
    """Raise ``DatabaseUnavailableError`` when the database cannot answer a probe."""
    try:
        async with asyncio.timeout(timeout_seconds):
            await session.execute(_PROBE_STATEMENT)
    except (SQLAlchemyError, OSError) as exc:
        # TimeoutError is an OSError subclass, so an expired probe also lands here.
        logger.warning("Database health probe failed: %s", type(exc).__name__)
        raise DatabaseUnavailableError() from exc
