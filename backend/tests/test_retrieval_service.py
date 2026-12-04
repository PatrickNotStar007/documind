"""Retrieval use case: technology scoping, active-model checks and thresholds."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.application.retrieval import RetrievalService
from app.domain.errors import AppError, ErrorCode
from app.domain.retrieval import RetrievedChunk

TECHNOLOGY_ID = uuid4()
MODEL = "fake-embedding-v1"


def _chunk(*, score: float = 0.9, content: str = "chunk text") -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid4(),
        source_id=uuid4(),
        index_version_id=uuid4(),
        technology_id=TECHNOLOGY_ID,
        chunk_index=0,
        content=content,
        score=score,
        source_title="Guide",
        source_url="https://docs.example/guide",
        metadata={"heading": "Guide > Install", "page": None},
    )


class StubProvider:
    model_name = MODEL
    dimension = 384

    def __init__(
        self,
        *,
        vector: list[float] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._vector = vector if vector is not None else [1.0] + [0.0] * 383
        self._error = error
        self.queries: list[str] = []

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        if self._error is not None:
            raise self._error
        return self._vector


class StubStore:
    def __init__(
        self,
        *,
        models: set[str] | None = None,
        chunks: list[RetrievedChunk] | None = None,
    ) -> None:
        self._models = frozenset(models if models is not None else {MODEL})
        self._chunks = chunks if chunks is not None else []
        self.technology_ids: list[UUID] = []
        self.search_calls: list[dict[str, Any]] = []

    async def active_embedding_models(self, technology_id: UUID) -> frozenset[str]:
        self.technology_ids.append(technology_id)
        return self._models

    async def search(
        self,
        *,
        technology_id: UUID,
        query_embedding: Sequence[float],
        embedding_model: str,
        limit: int,
        min_score: float,
    ) -> list[RetrievedChunk]:
        self.search_calls.append(
            {
                "technology_id": technology_id,
                "query_embedding": list(query_embedding),
                "embedding_model": embedding_model,
                "limit": limit,
                "min_score": min_score,
            }
        )
        return self._chunks


def _service(
    store: StubStore,
    provider: StubProvider,
    *,
    top_k: int = 6,
    min_score: float = 0.0,
) -> RetrievalService:
    return RetrievalService(
        store=store,
        embedding_provider=provider,
        top_k=top_k,
        min_score=min_score,
    )


async def test_search_is_scoped_to_the_technology_and_forwards_parameters() -> None:
    chunks = [_chunk(score=0.9), _chunk(score=0.8)]
    store = StubStore(chunks=chunks)
    provider = StubProvider()

    result = await _service(store, provider, top_k=3, min_score=0.4).search(
        TECHNOLOGY_ID,
        "How do I install it?",
    )

    assert result.chunks == tuple(chunks)
    assert store.technology_ids == [TECHNOLOGY_ID]
    call = store.search_calls[0]
    assert call["technology_id"] == TECHNOLOGY_ID
    assert call["embedding_model"] == MODEL
    assert call["limit"] == 3
    assert call["min_score"] == 0.4
    assert provider.queries == ["How do I install it?"]


async def test_no_active_index_raises_no_indexed_documents() -> None:
    store = StubStore(models=set())

    with pytest.raises(AppError) as exc_info:
        await _service(store, StubProvider()).search(TECHNOLOGY_ID, "question")

    assert exc_info.value.code is ErrorCode.NO_INDEXED_DOCUMENTS
    assert store.search_calls == []


async def test_active_index_with_a_different_model_is_rejected() -> None:
    store = StubStore(models={MODEL, "other-model"})

    with pytest.raises(AppError) as exc_info:
        await _service(store, StubProvider()).search(TECHNOLOGY_ID, "question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR
    assert store.search_calls == []


async def test_model_mismatch_does_not_leak_provider_details() -> None:
    store = StubStore(models={"other-model"})

    with pytest.raises(AppError) as exc_info:
        await _service(store, StubProvider()).search(TECHNOLOGY_ID, "question")

    assert "other-model" not in exc_info.value.message


async def test_empty_result_is_not_an_error() -> None:
    store = StubStore(chunks=[])
    provider = StubProvider()

    result = await _service(store, provider, min_score=0.99).search(TECHNOLOGY_ID, "question")

    assert result.is_empty
    assert len(result) == 0
    assert store.search_calls[0]["min_score"] == 0.99


async def test_empty_question_is_invalid_input() -> None:
    store = StubStore()

    with pytest.raises(AppError) as exc_info:
        await _service(store, StubProvider()).search(TECHNOLOGY_ID, "   ")

    assert exc_info.value.code is ErrorCode.INVALID_INPUT
    assert store.technology_ids == []


async def test_provider_failure_maps_to_embedding_provider_error() -> None:
    store = StubStore()
    provider = StubProvider(error=RuntimeError("vendor exploded"))

    with pytest.raises(AppError) as exc_info:
        await _service(store, provider).search(TECHNOLOGY_ID, "question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR
    assert "exploded" not in exc_info.value.message


async def test_wrong_query_dimension_is_rejected() -> None:
    store = StubStore()
    provider = StubProvider(vector=[1.0, 0.0])

    with pytest.raises(AppError) as exc_info:
        await _service(store, provider).search(TECHNOLOGY_ID, "question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR
    assert store.search_calls == []


async def test_non_finite_query_vector_is_rejected() -> None:
    store = StubStore()
    provider = StubProvider(vector=[math.nan] + [0.0] * 383)

    with pytest.raises(AppError) as exc_info:
        await _service(store, provider).search(TECHNOLOGY_ID, "question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


def test_constructor_validates_parameters() -> None:
    store = StubStore()
    provider = StubProvider()
    with pytest.raises(ValueError):
        _service(store, provider, top_k=0)
    with pytest.raises(ValueError):
        _service(store, provider, min_score=1.5)
