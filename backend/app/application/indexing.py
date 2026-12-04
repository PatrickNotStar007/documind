"""Indexing use case: load -> parse -> chunk -> embed -> store -> activate (FR-05)."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID

from app.domain.entities import DocumentChunk, IndexVersion, Source, SourceType
from app.domain.errors import DEFAULT_MESSAGES, AppError, ErrorCode
from app.domain.ingestion import Chunker, EmbeddingProvider, SourceLoader
from app.domain.repositories import IndexingStore

logger = logging.getLogger(__name__)

_EMBEDDING_BATCH_SIZE = 32


class IndexingService:
    """Runs one indexing version at a time and records every failure safely."""

    def __init__(
        self,
        *,
        store: IndexingStore,
        loaders: Mapping[SourceType, SourceLoader],
        embedding_provider: EmbeddingProvider,
        chunker: Chunker,
    ) -> None:
        self._store = store
        self._loaders = loaders
        self._embedding_provider = embedding_provider
        self._chunker = chunker

    async def index_new_source(self, source_id: UUID) -> None:
        """Prepare and run indexing for a freshly added source."""
        source = await self._store.get_source(source_id)
        if source is None:
            return
        try:
            version = await self._store.begin_indexing(
                source_id,
                embedding_model=self._embedding_provider.model_name,
            )
        except AppError as exc:
            logger.info(
                "Indexing was not started: source=%s code=%s",
                source_id,
                exc.code.value,
            )
            return
        if version is None:
            return
        await self.run_prepared(source, version.id)

    async def start_reindex(self, source_id: UUID) -> IndexVersion | None:
        """Create a staging version; the caller schedules ``run_prepared``."""
        return await self._store.begin_indexing(
            source_id,
            embedding_model=self._embedding_provider.model_name,
        )

    async def run_prepared(self, source: Source, version_id: UUID) -> None:
        """Run the pipeline for a version already created as ``staging``."""
        try:
            loader = self._loaders.get(source.source_type)
            if loader is None:
                raise AppError(
                    ErrorCode.INDEXING_FAILED,
                    "No loader is configured for this source type.",
                )
            document = await loader.load(source)
            drafts = self._chunker.chunk(document)
            if not drafts:
                raise AppError(
                    ErrorCode.DOCUMENT_PARSE_FAILED,
                    "The document produced no chunks.",
                )
            embeddings = await self._embed([draft.content for draft in drafts])
            chunks = [
                DocumentChunk.create(
                    source_id=source.id,
                    index_version_id=version_id,
                    technology_id=source.technology_id,
                    chunk_index=draft.chunk_index,
                    content=draft.content,
                    embedding=embedding,
                    metadata={
                        **draft.metadata,
                        "index_version_id": str(version_id),
                    },
                )
                for draft, embedding in zip(drafts, embeddings, strict=True)
            ]
            await self._store.add_chunks(chunks)
            await self._store.activate(
                version_id,
                chunk_count=len(chunks),
                title=document.title,
                indexed_at=datetime.now(UTC),
            )
        except AppError as exc:
            logger.warning(
                "Indexing failed: source=%s code=%s",
                source.id,
                exc.code.value,
            )
            await self._record_failure(version_id, f"{exc.code.value}: {exc.message}")
        except Exception:
            logger.exception("Unexpected indexing failure: source=%s", source.id)
            await self._record_failure(
                version_id,
                f"{ErrorCode.INDEXING_FAILED.value}: "
                f"{DEFAULT_MESSAGES[ErrorCode.INDEXING_FAILED]}",
            )

    async def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _EMBEDDING_BATCH_SIZE):
            batch = texts[start : start + _EMBEDDING_BATCH_SIZE]
            try:
                batch_vectors = await self._embedding_provider.embed_documents(batch)
            except AppError:
                raise
            except Exception as exc:
                raise AppError(
                    ErrorCode.EMBEDDING_PROVIDER_ERROR,
                    "The embedding provider failed.",
                ) from exc
            if len(batch_vectors) != len(batch):
                raise AppError(
                    ErrorCode.EMBEDDING_PROVIDER_ERROR,
                    "The embedding provider returned an unexpected number of vectors.",
                )
            for vector in batch_vectors:
                if len(vector) != self._embedding_provider.dimension:
                    raise AppError(
                        ErrorCode.EMBEDDING_PROVIDER_ERROR,
                        "The embedding provider returned a vector of the wrong dimension.",
                    )
                if not all(math.isfinite(value) for value in vector):
                    raise AppError(
                        ErrorCode.EMBEDDING_PROVIDER_ERROR,
                        "The embedding provider returned a non-finite vector.",
                    )
            vectors.extend(batch_vectors)
        return vectors

    async def _record_failure(self, version_id: UUID, message: str) -> None:
        try:
            await self._store.fail(version_id, error_message=message)
        except Exception:
            logger.exception("Could not record an indexing failure: version=%s", version_id)


async def recover_interrupted_indexing(store: IndexingStore) -> None:
    """Fail versions left in ``staging`` by a crash and restore prior indexes."""
    try:
        report = await store.recover_unfinished()
    except Exception:
        logger.exception("Could not recover interrupted indexing runs")
        return
    if report.versions_failed or report.sources_failed or report.sources_restored_ready:
        logger.info(
            "Recovered indexing state: versions_failed=%s sources_failed=%s restored_ready=%s",
            report.versions_failed,
            report.sources_failed,
            report.sources_restored_ready,
        )
