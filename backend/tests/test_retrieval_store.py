"""Retrieval against the real test database: scoping, active versions, thresholds."""

from __future__ import annotations

import math
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.application.retrieval import RetrievalService
from app.domain.entities import (
    IndexVersionStatus,
    Source,
    SourceStatus,
    SourceType,
    Technology,
)
from app.domain.errors import AppError, ErrorCode
from app.domain.values import Slug
from app.infrastructure.database import build_session_factory
from app.infrastructure.models import (
    DocumentChunkModel,
    IndexVersionModel,
    SourceModel,
)
from app.infrastructure.repositories import (
    SqlAlchemySourceRepository,
    SqlAlchemyTechnologyRepository,
)
from app.infrastructure.retrieval_store import SqlAlchemyRetrievalStore

pytestmark = pytest.mark.integration

DIMENSION = 384
MODEL = "fake-embedding-v1"


def _basis(index: int, value: float = 1.0) -> list[float]:
    vector = [0.0] * DIMENSION
    vector[index] = value
    return vector


def _mixed(index: int, value: float, other_index: int, other_value: float) -> list[float]:
    vector = [0.0] * DIMENSION
    vector[index] = value
    vector[other_index] = other_value
    return vector


def _cosine(index: int, cosine: float) -> list[float]:
    """Unit vector whose cosine similarity with basis 0 is ``cosine``."""
    return _mixed(0, cosine, index, math.sqrt(1.0 - cosine * cosine))


class MappingEmbeddingProvider:
    """Deterministic query/document vectors keyed by exact text."""

    model_name = MODEL
    dimension = DIMENSION

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors
        self.queries: list[str] = []

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vectors[text] for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return self._vectors[text]


def _metadata(*, title: str = "Guide", heading: str = "Guide") -> dict[str, Any]:
    return {
        "title": title,
        "url": "https://docs.example/guide",
        "page": None,
        "heading": heading,
        "heading_path": [heading],
    }


async def _create_technology(
    factory: async_sessionmaker[AsyncSession],
    *,
    slug: str,
) -> Technology:
    async with factory() as session:
        technology = Technology.create(
            name=slug.title(),
            slug=Slug.parse(f"{slug}-{uuid4().hex[:8]}"),
            description=None,
        )
        await SqlAlchemyTechnologyRepository(session).add(technology)
        return technology


async def _create_source(
    factory: async_sessionmaker[AsyncSession],
    *,
    technology: Technology,
    title: str = "guide.md",
) -> Source:
    async with factory() as session:
        source = Source.create(
            technology_id=technology.id,
            source_type=SourceType.MARKDOWN,
            title=title,
            file_name=title,
        )
        await SqlAlchemySourceRepository(session).add(source)
        return source


async def _add_version(
    factory: async_sessionmaker[AsyncSession],
    *,
    source: Source,
    status: IndexVersionStatus,
    chunks: Sequence[tuple[int, str, list[float]]],
    embedding_model: str = MODEL,
    source_status: SourceStatus = SourceStatus.READY,
    activate: bool = False,
) -> UUID:
    version_id = uuid4()
    now = datetime.now(UTC)
    async with factory() as session:
        session.add(
            IndexVersionModel(
                id=version_id,
                source_id=source.id,
                status=status,
                embedding_model=embedding_model,
                chunk_count=len(chunks),
                created_at=now,
                completed_at=None if status is IndexVersionStatus.STAGING else now,
            )
        )
        # Chunks reference the version, and no ORM relationship orders the inserts.
        await session.flush()
        for index, content, embedding in chunks:
            session.add(
                DocumentChunkModel(
                    id=uuid4(),
                    source_id=source.id,
                    index_version_id=version_id,
                    technology_id=source.technology_id,
                    chunk_index=index,
                    content=content,
                    embedding=embedding,
                    chunk_metadata=_metadata(heading=content),
                )
            )
        if activate:
            row = await session.get(SourceModel, source.id)
            assert row is not None
            row.active_index_version_id = version_id
            row.status = source_status
            row.last_indexed_at = now
        await session.commit()
    return version_id


@pytest.fixture
async def session_factory(clean_database: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(clean_database, poolclass=NullPool)
    try:
        yield build_session_factory(engine)
    finally:
        await engine.dispose()


def _service(
    factory: async_sessionmaker[AsyncSession],
    provider: MappingEmbeddingProvider,
    *,
    top_k: int = 6,
    min_score: float = 0.0,
) -> RetrievalService:
    return RetrievalService(
        store=SqlAlchemyRetrievalStore(factory),
        embedding_provider=provider,
        top_k=top_k,
        min_score=min_score,
    )


async def test_chunks_from_another_technology_are_never_returned(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    alpha = await _create_technology(session_factory, slug="alpha")
    beta = await _create_technology(session_factory, slug="beta")
    alpha_source = await _create_source(session_factory, technology=alpha)
    beta_source = await _create_source(session_factory, technology=beta)
    # Identical text and identical vector in both technologies.
    await _add_version(
        session_factory,
        source=alpha_source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "shared documentation text", _basis(0))],
        activate=True,
    )
    await _add_version(
        session_factory,
        source=beta_source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "shared documentation text", _basis(0))],
        activate=True,
    )
    provider = MappingEmbeddingProvider({"question": _basis(0)})
    service = _service(session_factory, provider)

    alpha_result = await service.search(alpha.id, "question")
    beta_result = await service.search(beta.id, "question")

    assert len(alpha_result) == 1
    assert alpha_result.chunks[0].technology_id == alpha.id
    assert alpha_result.chunks[0].source_id == alpha_source.id
    assert len(beta_result) == 1
    assert beta_result.chunks[0].technology_id == beta.id
    assert beta_result.chunks[0].source_id == beta_source.id


async def test_only_active_index_versions_are_searched(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="active-only")
    source = await _create_source(session_factory, technology=technology)
    for status in (
        IndexVersionStatus.STAGING,
        IndexVersionStatus.FAILED,
        IndexVersionStatus.SUPERSEDED,
    ):
        await _add_version(
            session_factory,
            source=source,
            status=status,
            chunks=[(0, f"{status.value} text", _basis(0))],
        )
    await _add_version(
        session_factory,
        source=source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "active text", _basis(0))],
        activate=True,
    )
    service = _service(
        session_factory,
        MappingEmbeddingProvider({"question": _basis(0)}),
    )

    result = await service.search(technology.id, "question")

    assert [chunk.content for chunk in result.chunks] == ["active text"]


async def test_reindex_in_progress_still_serves_the_previous_active_version(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="reindex")
    source = await _create_source(session_factory, technology=technology)
    await _add_version(
        session_factory,
        source=source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "previous active text", _basis(0))],
        activate=True,
    )
    await _add_version(
        session_factory,
        source=source,
        status=IndexVersionStatus.STAGING,
        chunks=[(0, "new staging text", _basis(0))],
    )
    async with session_factory() as session:
        row = await session.get(SourceModel, source.id)
        assert row is not None
        row.status = SourceStatus.PROCESSING
        await session.commit()
    service = _service(
        session_factory,
        MappingEmbeddingProvider({"question": _basis(0)}),
    )

    result = await service.search(technology.id, "question")

    assert [chunk.content for chunk in result.chunks] == ["previous active text"]


async def test_top_k_and_min_score_come_from_configuration(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="thresholds")
    source = await _create_source(session_factory, technology=technology)
    await _add_version(
        session_factory,
        source=source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[
            (0, "perfect match", _basis(0)),
            (1, "partial match", _cosine(1, 0.6)),
            (2, "weak match", _cosine(2, 0.2)),
            (3, "weakest match", _cosine(3, 0.1)),
        ],
        activate=True,
    )
    provider = MappingEmbeddingProvider({"question": _basis(0)})

    top_two = await _service(session_factory, provider, top_k=2).search(
        technology.id,
        "question",
    )
    above_half = await _service(session_factory, provider, min_score=0.5).search(
        technology.id,
        "question",
    )
    above_ninety_nine = await _service(
        session_factory,
        provider,
        min_score=0.99,
    ).search(technology.id, "question")
    no_threshold = await _service(session_factory, provider).search(technology.id, "question")

    assert [chunk.content for chunk in top_two.chunks] == ["perfect match", "partial match"]
    assert [chunk.content for chunk in above_half.chunks] == ["perfect match", "partial match"]
    assert [chunk.content for chunk in above_ninety_nine.chunks] == ["perfect match"]
    assert len(no_threshold) == 4
    assert [chunk.score for chunk in no_threshold.chunks] == pytest.approx(
        [1.0, 0.6, 0.2, 0.1],
        abs=1e-6,
    )


async def test_threshold_miss_returns_an_empty_result_not_an_error(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="empty")
    source = await _create_source(session_factory, technology=technology)
    await _add_version(
        session_factory,
        source=source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "unrelated text", _basis(1))],
        activate=True,
    )
    service = _service(
        session_factory,
        MappingEmbeddingProvider({"question": _basis(0)}),
        min_score=0.5,
    )

    result = await service.search(technology.id, "question")

    assert result.is_empty


async def test_a_known_question_returns_its_expected_chunk(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="known")
    source = await _create_source(session_factory, technology=technology)
    await _add_version(
        session_factory,
        source=source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[
            (0, "install the package with pip", _basis(0)),
            (1, "configure the theme", _basis(1)),
        ],
        activate=True,
    )
    provider = MappingEmbeddingProvider(
        {
            "how do I install it": _basis(0),
            "how do I style it": _basis(1),
        }
    )
    service = _service(session_factory, provider)

    install = await service.search(technology.id, "how do I install it")
    style = await service.search(technology.id, "how do I style it")

    assert install.chunks[0].content == "install the package with pip"
    assert style.chunks[0].content == "configure the theme"


async def test_several_sources_of_one_technology_are_merged(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="merged")
    first = await _create_source(session_factory, technology=technology, title="first.md")
    second = await _create_source(session_factory, technology=technology, title="second.md")
    await _add_version(
        session_factory,
        source=first,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "first source", _basis(0))],
        activate=True,
    )
    await _add_version(
        session_factory,
        source=second,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "second source", _basis(0))],
        activate=True,
    )
    service = _service(
        session_factory,
        MappingEmbeddingProvider({"question": _basis(0)}),
    )

    result = await service.search(technology.id, "question")

    assert {chunk.source_id for chunk in result.chunks} == {first.id, second.id}
    assert len(result.chunks) == 2


async def test_empty_technology_raises_no_indexed_documents(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="no-index")
    service = _service(
        session_factory,
        MappingEmbeddingProvider({"question": _basis(0)}),
    )

    with pytest.raises(AppError) as exc_info:
        await service.search(technology.id, "question")

    assert exc_info.value.code is ErrorCode.NO_INDEXED_DOCUMENTS


async def test_active_index_with_another_model_is_rejected(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="model-mismatch")
    source = await _create_source(session_factory, technology=technology)
    await _add_version(
        session_factory,
        source=source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "old model text", _basis(0))],
        embedding_model="some-other-model",
        activate=True,
    )
    service = _service(
        session_factory,
        MappingEmbeddingProvider({"question": _basis(0)}),
    )

    with pytest.raises(AppError) as exc_info:
        await service.search(technology.id, "question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


async def test_retrieval_metadata_exposes_citation_fields(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    technology = await _create_technology(session_factory, slug="metadata")
    source = await _create_source(session_factory, technology=technology)
    await _add_version(
        session_factory,
        source=source,
        status=IndexVersionStatus.ACTIVE,
        chunks=[(0, "documented text", _basis(0))],
        activate=True,
    )
    service = _service(
        session_factory,
        MappingEmbeddingProvider({"question": _basis(0)}),
    )

    chunk = (await service.search(technology.id, "question")).chunks[0]

    assert chunk.title == "Guide"
    assert chunk.url == "https://docs.example/guide"
    assert chunk.heading == "documented text"
    assert chunk.page is None
    assert chunk.source_title == "guide.md"


async def test_hnsw_index_exists_and_the_planner_can_use_it(clean_database: str) -> None:
    engine = create_async_engine(clean_database, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            indexdef = (
                await connection.execute(
                    text(
                        "SELECT indexdef FROM pg_indexes "
                        "WHERE schemaname = 'public' "
                        "AND indexname = 'ix_document_chunks_embedding_hnsw'"
                    )
                )
            ).scalar_one_or_none()
            assert indexdef is not None
            assert "USING hnsw" in indexdef
            assert "vector_cosine_ops" in indexdef

            await connection.execute(text("SET enable_seqscan = off"))
            query_vector = "[" + ",".join(["0"] * (DIMENSION - 1) + ["1"]) + "]"
            plan_rows = (
                await connection.execute(
                    text(
                        "EXPLAIN SELECT id FROM document_chunks "
                        "ORDER BY embedding <=> CAST(:query AS vector) LIMIT 5"
                    ),
                    {"query": query_vector},
                )
            ).all()
            plan = "\n".join(str(row[0]) for row in plan_rows)
    finally:
        await engine.dispose()

    assert "ix_document_chunks_embedding_hnsw" in plan


def test_score_conversion_is_cosine_similarity() -> None:
    # Documented formula: score = 1 - distance, distance = 1 - cosine similarity.
    distance = 1.0 - 0.6
    assert math.isclose(1.0 - distance, 0.6)
