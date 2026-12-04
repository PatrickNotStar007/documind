"""Schema-level acceptance checks for phases 2-4 (SPEC section 8, FR-11)."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.conftest import BACKEND_DIR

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


@pytest.mark.integration
async def test_chunk_embedding_column_is_384_dimensional(clean_database: str) -> None:
    engine = create_async_engine(clean_database, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            column_type = (
                await connection.execute(
                    text(
                        "SELECT format_type(a.atttypid, a.atttypmod) "
                        "FROM pg_attribute a "
                        "JOIN pg_class c ON c.oid = a.attrelid "
                        "WHERE c.relname = 'document_chunks' "
                        "AND a.attname = 'embedding'"
                    )
                )
            ).scalar_one()
    finally:
        await engine.dispose()

    assert column_type == "vector(384)"


def _alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(BACKEND_DIR / "app" / "infrastructure" / "migrations"),
    )
    config.set_main_option("sqlalchemy.url", database_url)
    return config


@pytest.mark.integration
async def test_dimension_migration_resets_indexes_and_keeps_sources(
    clean_database: str,
) -> None:
    """0004 is destructive for indexes only: sources remain and become pending."""
    config = _alembic_config(clean_database)
    technology_id = uuid4()
    source_id = uuid4()
    version_id = uuid4()
    old_embedding = "[" + ",".join(["0.1"] * 1536) + "]"

    try:
        # Alembic's env.py calls asyncio.run(), which cannot run inside the test loop.
        await asyncio.to_thread(command.downgrade, config, "0003_single_active_index")
        engine = create_async_engine(clean_database, poolclass=NullPool)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "INSERT INTO technologies (id, name, slug) "
                        "VALUES (:id, 'Kept technology', 'kept-technology')"
                    ),
                    {"id": technology_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO sources "
                        "(id, technology_id, source_type, title, file_name, status, "
                        "last_indexed_at) "
                        "VALUES (:id, :technology_id, 'markdown', 'guide.md', 'guide.md', "
                        "'ready', now())"
                    ),
                    {
                        "id": source_id,
                        "technology_id": technology_id,
                    },
                )
                await connection.execute(
                    text(
                        "INSERT INTO index_versions "
                        "(id, source_id, status, embedding_model, chunk_count, created_at) "
                        "VALUES (:id, :source_id, 'active', 'fake-embedding-v1', 1, now())"
                    ),
                    {"id": version_id, "source_id": source_id},
                )
                await connection.execute(
                    text(
                        "UPDATE sources SET active_index_version_id = :version_id "
                        "WHERE id = :source_id"
                    ),
                    {"version_id": version_id, "source_id": source_id},
                )
                await connection.execute(
                    text(
                        "INSERT INTO document_chunks "
                        "(source_id, index_version_id, technology_id, chunk_index, content, "
                        "embedding, metadata) "
                        "VALUES (:source_id, :version_id, :technology_id, 0, 'old chunk', "
                        "CAST(:embedding AS vector), '{}'::jsonb)"
                    ),
                    {
                        "source_id": source_id,
                        "version_id": version_id,
                        "technology_id": technology_id,
                        "embedding": old_embedding,
                    },
                )
        finally:
            await engine.dispose()

        await asyncio.to_thread(command.upgrade, config, "head")

        engine = create_async_engine(clean_database, poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                source_row = (
                    await connection.execute(
                        text(
                            "SELECT status, active_index_version_id, last_indexed_at "
                            "FROM sources WHERE id = :id"
                        ),
                        {"id": source_id},
                    )
                ).one()
                versions = (
                    await connection.execute(text("SELECT count(*) FROM index_versions"))
                ).scalar_one()
                chunks = (
                    await connection.execute(text("SELECT count(*) FROM document_chunks"))
                ).scalar_one()
                technologies = (
                    await connection.execute(text("SELECT count(*) FROM technologies"))
                ).scalar_one()
                column_type = (
                    await connection.execute(
                        text(
                            "SELECT format_type(a.atttypid, a.atttypmod) "
                            "FROM pg_attribute a "
                            "JOIN pg_class c ON c.oid = a.attrelid "
                            "WHERE c.relname = 'document_chunks' "
                            "AND a.attname = 'embedding'"
                        )
                    )
                ).scalar_one()
        finally:
            await engine.dispose()
    finally:
        # Always leave the session-wide test schema at head for the other tests.
        await asyncio.to_thread(command.upgrade, config, "head")

    assert source_row.status == "pending"
    assert source_row.active_index_version_id is None
    assert source_row.last_indexed_at is None
    assert versions == 0
    assert chunks == 0
    assert technologies == 1
    assert column_type == "vector(384)"
