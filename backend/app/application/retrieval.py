"""Retrieval use case (SPEC FR-06, section 7.3).

The service enforces the product invariants before touching pgvector:

* search is always scoped to one ``technology_id``;
* only ``active`` index versions are searched, never ``sources.status`` alone, so a
  re-index in progress keeps serving the previous active version;
* the query is embedded with the same model that built the active index; mixing
  embeddings of different models is a configuration error, not silent garbage;
* a threshold miss returns an empty result, which phase 5 turns into an
  insufficient-context answer (FR-08).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from uuid import UUID

from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import EmbeddingProvider
from app.domain.repositories import RetrievalStore
from app.domain.retrieval import RetrievalResult

logger = logging.getLogger(__name__)

_MODEL_MISMATCH_MESSAGE = (
    "The active index was built with a different embedding model. Re-index the sources."
)


class RetrievalService:
    """Vector search restricted to a technology and its active index versions."""

    def __init__(
        self,
        *,
        store: RetrievalStore,
        embedding_provider: EmbeddingProvider,
        top_k: int,
        min_score: float,
    ) -> None:
        if top_k < 1:
            raise ValueError("retrieval top_k must be positive")
        if not 0.0 <= min_score <= 1.0:
            raise ValueError("retrieval min_score must be between 0 and 1")
        self._store = store
        self._embedding_provider = embedding_provider
        self._top_k = top_k
        self._min_score = min_score

    async def search(self, technology_id: UUID, question: str) -> RetrievalResult:
        """Retrieve chunks for ``question`` from one technology only."""
        cleaned = question.strip()
        if not cleaned:
            raise AppError(ErrorCode.INVALID_INPUT, "The question must not be empty.")

        active_models = await self._store.active_embedding_models(technology_id)
        if not active_models:
            raise AppError(ErrorCode.NO_INDEXED_DOCUMENTS)

        # A single technology must never mix vectors from different models; even a
        # partial mismatch is a configuration error that requires a full re-index.
        expected_model = self._embedding_provider.model_name
        if active_models != {expected_model}:
            logger.warning(
                "Retrieval model mismatch: technology=%s active=%s configured=%s",
                technology_id,
                sorted(active_models),
                expected_model,
            )
            raise AppError(ErrorCode.EMBEDDING_PROVIDER_ERROR, _MODEL_MISMATCH_MESSAGE)

        query_embedding = await self._embed_query(cleaned)
        chunks = await self._store.search(
            technology_id=technology_id,
            query_embedding=query_embedding,
            embedding_model=expected_model,
            limit=self._top_k,
            min_score=self._min_score,
        )
        return RetrievalResult(chunks=tuple(chunks))

    async def _embed_query(self, question: str) -> list[float]:
        try:
            vector = await self._embedding_provider.embed_query(question)
        except AppError:
            raise
        except Exception as exc:
            logger.exception("Query embedding failed")
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding provider failed.",
            ) from exc
        self._validate_vector(vector)
        return vector

    def _validate_vector(self, vector: Sequence[float]) -> None:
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
