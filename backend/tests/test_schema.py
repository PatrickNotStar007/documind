"""Schema-level acceptance checks for phase 2 (SPEC section 8, FR-11)."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

EXPECTED_TABLES = {"document_chunks", "index_versions", "sources", "technologies"}


@pytest.mark.integration
async def test_catalog_schema_exists_and_has_no_chat_history(clean_database: str) -> None:
    engine = create_async_engine(clean_database, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            )
            table_names = {row[0] for row in result}
    finally:
        await engine.dispose()

    assert table_names >= EXPECTED_TABLES
    assert not any("chat" in name or "message" in name for name in table_names)


@pytest.mark.integration
async def test_one_active_index_version_per_source_is_enforced(clean_database: str) -> None:
    engine = create_async_engine(clean_database, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE schemaname = 'public' "
                    "AND indexname = 'uq_index_versions_one_active_per_source'"
                )
            )
            indexdef = result.scalar_one_or_none()
    finally:
        await engine.dispose()

    assert indexdef is not None
    assert "UNIQUE" in indexdef
    assert "status = 'active'" in indexdef
