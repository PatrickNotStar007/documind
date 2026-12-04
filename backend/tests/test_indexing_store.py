"""Versioned indexing persistence against the real test database."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.domain.entities import (
    DocumentChunk,
    IndexVersionStatus,
    Source,
    SourceStatus,
    SourceType,
    Technology,
)
from app.domain.errors import AppError, ErrorCode
from app.domain.values import Slug
from app.infrastructure.config import Settings
from app.infrastructure.database import build_session_factory
from app.infrastructure.indexing_store import SqlAlchemyIndexingStore
from app.infrastructure.models import DocumentChunkModel, IndexVersionModel
from app.infrastructure.repositories import (
    SqlAlchemySourceRepository,
    SqlAlchemyTechnologyRepository,
)

pytestmark = pytest.mark.integration


@pytest.fixture
async def session_factory(clean_database: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(clean_database, poolclass=NullPool)
    try:
        yield build_session_factory(engine)
    finally:
        await engine.dispose()


async def _create_source(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[Technology, Source]:
    async with factory() as session:
        technology = Technology.create(
            name="Guide",
            slug=Slug.parse(f"guide-{uuid4().hex[:8]}"),
            description=None,
        )
        await SqlAlchemyTechnologyRepository(session).add(technology)
        source = Source.create(
            technology_id=technology.id,
            source_type=SourceType.MARKDOWN,
            title="guide.md",
            file_name="guide.md",
        )
        await SqlAlchemySourceRepository(session).add(source)
        return technology, source


def _chunk(
    *,
    source: Source,
    version_id: UUID,
    index: int,
    dimension: int,
    content: str = "content",
) -> DocumentChunk:
    return DocumentChunk.create(
        source_id=source.id,
        index_version_id=version_id,
        technology_id=source.technology_id,
        chunk_index=index,
        content=content,
        embedding=[0.01] * dimension,
        metadata={
            "index_version_id": str(version_id),
            "heading": "Guide",
            "url": None,
            "page": None,
        },
    )


async def _add_one_chunk(
    store: SqlAlchemyIndexingStore,
    *,
    source: Source,
    version_id: UUID,
    dimension: int,
) -> None:
    await store.add_chunks(
        [_chunk(source=source, version_id=version_id, index=0, dimension=dimension)]
    )


async def test_begin_indexing_creates_staging_version_and_processing_source(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _technology, source = await _create_source(session_factory)
    store = SqlAlchemyIndexingStore(session_factory)

    version = await store.begin_indexing(source.id, embedding_model="fake-embedding-v1")

    assert version is not None
    assert version.status is IndexVersionStatus.STAGING
    assert version.embedding_model == "fake-embedding-v1"
    refreshed = await store.get_source(source.id)
    assert refreshed is not None
    assert refreshed.status is SourceStatus.PROCESSING


async def test_parallel_begin_indexing_is_rejected(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _technology, source = await _create_source(session_factory)
    store = SqlAlchemyIndexingStore(session_factory)
    await store.begin_indexing(source.id, embedding_model="fake")

    with pytest.raises(AppError) as exc_info:
        await store.begin_indexing(source.id, embedding_model="fake")

    assert exc_info.value.code is ErrorCode.INVALID_INPUT


async def test_activation_switches_version_and_removes_old_chunks(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    _technology, source = await _create_source(session_factory)
    store = SqlAlchemyIndexingStore(session_factory)

    first = await store.begin_indexing(source.id, embedding_model="fake")
    assert first is not None
    await _add_one_chunk(
        store,
        source=source,
        version_id=first.id,
        dimension=settings.embedding_dim,
    )
    indexed_at = datetime.now(UTC)
    await store.activate(
        first.id,
        chunk_count=1,
        title="First title",
        indexed_at=indexed_at,
    )

    second = await store.begin_indexing(source.id, embedding_model="fake")
    assert second is not None
    await _add_one_chunk(
        store,
        source=source,
        version_id=second.id,
        dimension=settings.embedding_dim,
    )
    await store.activate(
        second.id,
        chunk_count=1,
        title="Second title",
        indexed_at=indexed_at,
    )

    refreshed = await store.get_source(source.id)
    assert refreshed is not None
    assert refreshed.status is SourceStatus.READY
    assert refreshed.active_index_version_id == second.id
    assert refreshed.title == "Second title"

    async with session_factory() as session:
        versions = list((await session.execute(select(IndexVersionModel))).scalars().all())
        chunks = list((await session.execute(select(DocumentChunkModel))).scalars().all())
    assert len(versions) == 1
    assert versions[0].id == second.id
    assert versions[0].status is IndexVersionStatus.ACTIVE
    assert len(chunks) == 1
    assert chunks[0].index_version_id == second.id


async def test_failed_reindex_preserves_the_previous_active_version(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    _technology, source = await _create_source(session_factory)
    store = SqlAlchemyIndexingStore(session_factory)

    first = await store.begin_indexing(source.id, embedding_model="fake")
    assert first is not None
    await _add_one_chunk(
        store,
        source=source,
        version_id=first.id,
        dimension=settings.embedding_dim,
    )
    await store.activate(first.id, chunk_count=1, title="Kept", indexed_at=datetime.now(UTC))

    second = await store.begin_indexing(source.id, embedding_model="fake")
    assert second is not None
    await _add_one_chunk(
        store,
        source=source,
        version_id=second.id,
        dimension=settings.embedding_dim,
    )
    await store.fail(second.id, error_message="INDEXING_FAILED: boom")

    refreshed = await store.get_source(source.id)
    assert refreshed is not None
    assert refreshed.status is SourceStatus.READY
    assert refreshed.active_index_version_id == first.id

    async with session_factory() as session:
        failed = await session.get(IndexVersionModel, second.id)
        chunks = list(
            (
                await session.execute(
                    select(DocumentChunkModel).where(
                        DocumentChunkModel.index_version_id == second.id
                    )
                )
            )
            .scalars()
            .all()
        )
    assert failed is not None
    assert failed.status is IndexVersionStatus.FAILED
    assert failed.error_message == "INDEXING_FAILED: boom"
    assert chunks == []


async def test_failed_first_index_marks_source_failed(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _technology, source = await _create_source(session_factory)
    store = SqlAlchemyIndexingStore(session_factory)

    version = await store.begin_indexing(source.id, embedding_model="fake")
    assert version is not None
    await store.fail(version.id, error_message="DOCUMENT_PARSE_FAILED: empty")

    refreshed = await store.get_source(source.id)
    assert refreshed is not None
    assert refreshed.status is SourceStatus.FAILED


async def test_recovery_restores_a_usable_previous_index(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    _technology, source = await _create_source(session_factory)
    store = SqlAlchemyIndexingStore(session_factory)

    first = await store.begin_indexing(source.id, embedding_model="fake")
    assert first is not None
    await _add_one_chunk(
        store,
        source=source,
        version_id=first.id,
        dimension=settings.embedding_dim,
    )
    await store.activate(first.id, chunk_count=1, title="Kept", indexed_at=datetime.now(UTC))

    interrupted = await store.begin_indexing(source.id, embedding_model="fake")
    assert interrupted is not None
    report = await store.recover_unfinished()

    assert report.versions_failed == 1
    assert report.sources_restored_ready == 1
    refreshed = await store.get_source(source.id)
    assert refreshed is not None
    assert refreshed.status is SourceStatus.READY
    assert refreshed.active_index_version_id == first.id
    async with session_factory() as session:
        version = await session.get(IndexVersionModel, interrupted.id)
    assert version is not None
    assert version.status is IndexVersionStatus.FAILED


async def test_recovery_fails_a_processing_source_without_an_index(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    _technology, source = await _create_source(session_factory)
    store = SqlAlchemyIndexingStore(session_factory)
    await store.begin_indexing(source.id, embedding_model="fake")

    report = await store.recover_unfinished()

    assert report.sources_failed == 1
    refreshed = await store.get_source(source.id)
    assert refreshed is not None
    assert refreshed.status is SourceStatus.FAILED
