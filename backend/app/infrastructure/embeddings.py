"""Embedding providers.

The concrete vendor is not chosen yet (SPEC section 15), so the only provider is a
deterministic offline fake. A real adapter is added later behind the same
``EmbeddingProvider`` port and needs no indexing changes.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Sequence

from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import EmbeddingProvider
from app.infrastructure.config import Settings

_FAKE_PROVIDER = "fake"


class FakeEmbeddingProvider:
    """Deterministic vectors derived from ``sha256(text)``.

    The vectors are unit length, so cosine similarity is a plain dot product. The
    same text always produces the same vector, which keeps integration tests
    reproducible.
    """

    def __init__(self, *, model_name: str, dimension: int) -> None:
        if dimension <= 0:
            raise ValueError("embedding dimension must be positive")
        self._model_name = model_name
        self._dimension = dimension

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if len(texts) == 0:
            return []
        return [self._embed(text) for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        if not text.strip():
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding provider received empty text.",
            )
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        seed = int.from_bytes(digest[:16], "big")
        # Deterministic pseudo-random vectors are intentional here: the fake
        # provider is for offline tests, never for security decisions.
        generator = random.Random(seed)  # noqa: S311
        values = [generator.uniform(-1.0, 1.0) for _ in range(self._dimension)]
        norm = math.sqrt(sum(value * value for value in values))
        if norm == 0.0:  # pragma: no cover - practically impossible for a random vector
            return [1.0] + [0.0] * (self._dimension - 1)
        return [value / norm for value in values]


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Build the configured embedding provider or fail with a stable error code."""
    if settings.embedding_provider.casefold() == _FAKE_PROVIDER:
        return FakeEmbeddingProvider(
            model_name=settings.embedding_model,
            dimension=settings.embedding_dim,
        )
    raise AppError(
        ErrorCode.EMBEDDING_PROVIDER_ERROR,
        "The configured embedding provider is not available.",
    )
