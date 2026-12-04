"""pgvector retrieval queries (SPEC 7.3).

Score conversion is documented here and in ``docs/decisions.md``:

    cosine distance  d = 1 - cos(query, chunk)       (pgvector ``<=>``)
    retrieval score  s = 1 - d = cos(query, chunk)   (range [-1, 1])

Chunks are ordered by ascending distance (descending score). The threshold is
applied in SQL so the database never returns rows phase 5 would discard.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import bindparam, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.entities import IndexVersionStatus
from app.domain.retrieval import RetrievedChunk
from app.infrastructure.models import (
    DocumentChunkModel,
    IndexVersionModel,
    SourceModel,
)


def _to_retrieved_chunk(
    chunk: DocumentChunkModel,
    *,
    source_title: str,
    source_url: str | None,
    score: float,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=chunk.id,
        source_id=chunk.source_id,
        index_version_id=chunk.index_version_id,
        technology_id=chunk.technology_id,
        chunk_index=chunk.chunk_index,
        content=chunk.content,
        score=score,
        source_title=source_title,
        source_url=source_url,
        metadata=dict(chunk.chunk_metadata),
    )


class SqlAlchemyRetrievalStore:
    """Read-only store using short sessions; no transaction spans an embedding call."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def active_embedding_models(self, technology_id: UUID) -> frozenset[str]:
        statement = (
            select(IndexVersionModel.embedding_model)
            .join(SourceModel, SourceModel.id == IndexVersionModel.source_id)
            .where(
                SourceModel.technology_id == technology_id,
                IndexVersionModel.status == IndexVersionStatus.ACTIVE,
            )
            .distinct()
        )
        async with self._session_factory() as session:
            result = await session.execute(statement)
            models = list(result.scalars().all())
        return frozenset(models)

    async def search(
        self,
        *,
        technology_id: UUID,
        query_embedding: Sequence[float],
        embedding_model: str,
        limit: int,
        min_score: float,
    ) -> list[RetrievedChunk]:
        query_vector: Any = bindparam(
            "query_embedding",
            list(query_embedding),
            type_=DocumentChunkModel.embedding.type,
        )
        distance = DocumentChunkModel.embedding.cosine_distance(query_vector)
        statement = (
            select(
                DocumentChunkModel,
                SourceModel.title,
                SourceModel.source_url,
                distance.label("distance"),
            )
            .join(SourceModel, SourceModel.id == DocumentChunkModel.source_id)
            .join(
                IndexVersionModel,
                IndexVersionModel.id == DocumentChunkModel.index_version_id,
            )
            .where(
                # Belt and braces: the chunk column and its source both scope the
                # result, so a data bug cannot leak into another technology.
                DocumentChunkModel.technology_id == technology_id,
                SourceModel.technology_id == technology_id,
                IndexVersionModel.status == IndexVersionStatus.ACTIVE,
                IndexVersionModel.embedding_model == embedding_model,
                distance <= 1.0 - min_score,
            )
            .order_by(distance.asc(), DocumentChunkModel.id.asc())
            .limit(limit)
        )

        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()

        chunks: list[RetrievedChunk] = []
        for chunk, source_title, source_url, row_distance in rows:
            chunks.append(
                _to_retrieved_chunk(
                    chunk,
                    source_title=source_title,
                    source_url=source_url,
                    score=1.0 - float(row_distance),
                )
            )
        return chunks
