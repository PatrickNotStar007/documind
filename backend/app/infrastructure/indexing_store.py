"""Versioned indexing persistence (SPEC FR-05, section 8).

Each method is a short transaction. Fetching, parsing and embedding never run
inside a transaction, and activation switches the active version atomically.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.entities import (
    SOURCE_TITLE_MAX_LENGTH,
    DocumentChunk,
    IndexVersion,
    IndexVersionStatus,
    Source,
    SourceStatus,
)
from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import RecoveryReport
from app.domain.text import truncate_text
from app.infrastructure.models import (
    DocumentChunkModel,
    IndexVersionModel,
    SourceModel,
)
from app.infrastructure.repositories import to_source

_CHUNK_BATCH_SIZE = 64
_ERROR_MESSAGE_MAX_LENGTH = 2000


def _now() -> datetime:
    return datetime.now(UTC)


def _to_index_version(model: IndexVersionModel) -> IndexVersion:
    return IndexVersion(
        id=model.id,
        source_id=model.source_id,
        status=model.status,
        embedding_model=model.embedding_model,
        chunk_count=model.chunk_count,
        error_message=model.error_message,
        created_at=model.created_at,
        completed_at=model.completed_at,
    )


def _to_chunk_model(chunk: DocumentChunk) -> DocumentChunkModel:
    return DocumentChunkModel(
        id=chunk.id,
        source_id=chunk.source_id,
        index_version_id=chunk.index_version_id,
        technology_id=chunk.technology_id,
        chunk_index=chunk.chunk_index,
        content=chunk.content,
        embedding=list(chunk.embedding),
        chunk_metadata=chunk.metadata,
    )


class SqlAlchemyIndexingStore:
    """Repository implementation for one indexing run at a time per source."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get_source(self, source_id: UUID) -> Source | None:
        async with self._session_factory() as session:
            model = await session.get(SourceModel, source_id)
            return None if model is None else to_source(model)

    async def begin_indexing(
        self,
        source_id: UUID,
        *,
        embedding_model: str,
    ) -> IndexVersion | None:
        async with self._session_factory() as session:
            try:
                source = await session.get(SourceModel, source_id, with_for_update=True)
                if source is None:
                    return None
                if source.status is SourceStatus.PROCESSING:
                    raise AppError(
                        ErrorCode.INVALID_INPUT,
                        "Indexing is already running for this source.",
                    )
                now = _now()
                version = IndexVersionModel(
                    id=uuid4(),
                    source_id=source_id,
                    status=IndexVersionStatus.STAGING,
                    embedding_model=embedding_model,
                    chunk_count=0,
                    created_at=now,
                )
                session.add(version)
                source.status = SourceStatus.PROCESSING
                source.updated_at = now
                await session.commit()
                return _to_index_version(version)
            except SQLAlchemyError:
                await session.rollback()
                raise
            except AppError:
                await session.rollback()
                raise

    async def add_chunks(self, chunks: Sequence[DocumentChunk]) -> None:
        if not chunks:
            return
        version_id = chunks[0].index_version_id
        async with self._session_factory() as session:
            try:
                version = await session.get(IndexVersionModel, version_id)
                if version is None or version.status is not IndexVersionStatus.STAGING:
                    raise AppError(
                        ErrorCode.INDEXING_FAILED,
                        "The index version is no longer accepting chunks.",
                    )
                for start in range(0, len(chunks), _CHUNK_BATCH_SIZE):
                    batch = chunks[start : start + _CHUNK_BATCH_SIZE]
                    session.add_all([_to_chunk_model(chunk) for chunk in batch])
                    await session.commit()
            except SQLAlchemyError:
                await session.rollback()
                raise

    async def activate(
        self,
        version_id: UUID,
        *,
        chunk_count: int,
        title: str | None,
        indexed_at: datetime,
    ) -> None:
        async with self._session_factory() as session:
            try:
                version = await session.get(IndexVersionModel, version_id, with_for_update=True)
                if version is None:
                    raise AppError(ErrorCode.INDEXING_FAILED, "The index version was not found.")
                source = await session.get(
                    SourceModel,
                    version.source_id,
                    with_for_update=True,
                )
                if source is None:
                    raise AppError(ErrorCode.INDEXING_FAILED, "The source was not found.")
                if version.status is not IndexVersionStatus.STAGING:
                    raise AppError(
                        ErrorCode.INDEXING_FAILED,
                        "The index version is not staging.",
                    )

                await session.execute(
                    update(IndexVersionModel)
                    .where(
                        IndexVersionModel.source_id == source.id,
                        IndexVersionModel.status == IndexVersionStatus.ACTIVE,
                        IndexVersionModel.id != version.id,
                    )
                    .values(status=IndexVersionStatus.SUPERSEDED)
                )
                version.status = IndexVersionStatus.ACTIVE
                version.chunk_count = chunk_count
                version.completed_at = indexed_at
                version.error_message = None

                source.active_index_version_id = version.id
                source.last_indexed_at = indexed_at
                source.status = SourceStatus.READY
                source.updated_at = indexed_at
                if title:
                    source.title = truncate_text(title, max_length=SOURCE_TITLE_MAX_LENGTH)

                await session.flush()
                # The previous active version is only removed after the switch, so a
                # failed run never loses the last usable index (FR-05).
                await session.execute(
                    delete(IndexVersionModel).where(
                        IndexVersionModel.source_id == source.id,
                        IndexVersionModel.status == IndexVersionStatus.SUPERSEDED,
                    )
                )
                await session.commit()
            except SQLAlchemyError:
                await session.rollback()
                raise
            except AppError:
                await session.rollback()
                raise

    async def fail(self, version_id: UUID, *, error_message: str) -> None:
        async with self._session_factory() as session:
            try:
                version = await session.get(IndexVersionModel, version_id, with_for_update=True)
                if version is None or version.status is not IndexVersionStatus.STAGING:
                    return
                source = await session.get(
                    SourceModel,
                    version.source_id,
                    with_for_update=True,
                )
                await session.execute(
                    delete(DocumentChunkModel).where(
                        DocumentChunkModel.index_version_id == version.id
                    )
                )
                now = _now()
                version.status = IndexVersionStatus.FAILED
                version.error_message = error_message[:_ERROR_MESSAGE_MAX_LENGTH]
                version.completed_at = now
                if source is not None:
                    # A previous active index keeps working; the source stays ready.
                    source.status = (
                        SourceStatus.READY
                        if source.active_index_version_id is not None
                        else SourceStatus.FAILED
                    )
                    source.updated_at = now
                await session.commit()
            except SQLAlchemyError:
                await session.rollback()
                raise

    async def recover_unfinished(self) -> RecoveryReport:
        async with self._session_factory() as session:
            try:
                now = _now()
                staging_ids = list(
                    (
                        await session.execute(
                            select(IndexVersionModel.id).where(
                                IndexVersionModel.status == IndexVersionStatus.STAGING
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if staging_ids:
                    await session.execute(
                        delete(DocumentChunkModel).where(
                            DocumentChunkModel.index_version_id.in_(staging_ids)
                        )
                    )
                    await session.execute(
                        update(IndexVersionModel)
                        .where(IndexVersionModel.id.in_(staging_ids))
                        .values(
                            status=IndexVersionStatus.FAILED,
                            error_message="Indexing was interrupted by a server restart.",
                            completed_at=now,
                        )
                    )

                sources = list(
                    (
                        await session.execute(
                            select(SourceModel).where(SourceModel.status == SourceStatus.PROCESSING)
                        )
                    )
                    .scalars()
                    .all()
                )
                restored = 0
                failed = 0
                for source in sources:
                    if source.active_index_version_id is not None:
                        source.status = SourceStatus.READY
                        restored += 1
                    else:
                        source.status = SourceStatus.FAILED
                        failed += 1
                    source.updated_at = now
                await session.commit()
                return RecoveryReport(
                    sources_failed=failed,
                    sources_restored_ready=restored,
                    versions_failed=len(staging_ids),
                )
            except SQLAlchemyError:
                await session.rollback()
                raise
