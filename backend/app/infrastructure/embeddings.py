"""Embedding providers.

``SentenceTransformerEmbeddingProvider`` is the real adapter for
``intfloat/multilingual-e5-small``. E5 models require asymmetric prefixes
(``passage:`` for documents, ``query:`` for questions), which are added here so
application code never knows about model-specific prompting. The library does not
add these prefixes itself, so they are not duplicated.

``FakeEmbeddingProvider`` remains for offline unit/integration tests and is selected
with ``EMBEDDING_PROVIDER=fake``.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import EmbeddingProvider
from app.infrastructure.config import Settings

logger = logging.getLogger(__name__)

_FAKE_PROVIDER = "fake"
_SENTENCE_TRANSFORMERS_PROVIDER = "sentence_transformers"
_FASTEMBED_PROVIDER = "fastembed"

# E5 input prompts (model card). Prefixes are intentionally part of the adapter.
_DOCUMENT_PREFIX = "passage: "
_QUERY_PREFIX = "query: "

# Dimensions of models the builder can validate without loading weights. Adding a
# model here keeps the EMBEDDING_DIM check synchronous at startup.
_KNOWN_MODEL_DIMENSIONS: dict[str, int] = {
    "intfloat/multilingual-e5-small": 384,
}


class SentenceEncoder(Protocol):
    """The subset of ``sentence_transformers.SentenceTransformer`` we rely on."""

    def get_embedding_dimension(self) -> int | None:
        """Return the model output width, or ``None`` when unknown."""
        ...

    def encode(
        self,
        inputs: Sequence[str],
        *,
        batch_size: int,
        normalize_embeddings: bool,
        convert_to_numpy: bool,
    ) -> Any:
        """Encode texts synchronously; the adapter runs this in a worker thread."""
        ...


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


class SentenceTransformerEmbeddingProvider:
    """Real E5 adapter built on ``sentence-transformers``.

    The model is loaded lazily on the first embedding call, so application startup
    and unit tests do not download weights. Loading, encoding and dimension checks
    happen in a worker thread via ``asyncio.to_thread`` so the event loop stays
    responsive.
    """

    def __init__(
        self,
        *,
        model_name: str,
        dimension: int,
        cache_dir: Path | None = None,
        batch_size: int = 32,
        encoder: SentenceEncoder | None = None,
    ) -> None:
        if dimension <= 0:
            raise ValueError("embedding dimension must be positive")
        if batch_size <= 0:
            raise ValueError("embedding batch size must be positive")
        self._model_name = model_name
        self._dimension = dimension
        self._cache_dir = None if cache_dir is None else str(cache_dir)
        self._batch_size = batch_size
        # Injectable for unit tests; production loads SentenceTransformer lazily.
        self._encoder = encoder
        self._load_lock = asyncio.Lock()

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._dimension

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if len(texts) == 0:
            return []
        prepared = [self._with_prefix(_DOCUMENT_PREFIX, text) for text in texts]
        return await self._encode(prepared, expected_count=len(texts))

    async def embed_query(self, text: str) -> list[float]:
        prepared = self._with_prefix(_QUERY_PREFIX, text)
        vectors = await self._encode([prepared], expected_count=1)
        return vectors[0]

    @staticmethod
    def _with_prefix(prefix: str, text: str) -> str:
        if not text.strip():
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding provider received empty text.",
            )
        return f"{prefix}{text}"

    async def _encode(self, texts: list[str], *, expected_count: int) -> list[list[float]]:
        encoder = await self._get_encoder()
        try:
            matrix = await asyncio.to_thread(
                encoder.encode,
                texts,
                batch_size=self._batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
            )
        except AppError:
            raise
        except Exception as exc:
            logger.exception("Embedding inference failed: model=%s", self._model_name)
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding model could not process the text.",
            ) from exc
        vectors = self._to_vectors(matrix)
        if len(vectors) != expected_count:
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding model returned an unexpected number of vectors.",
            )
        return vectors

    async def _get_encoder(self) -> SentenceEncoder:
        if self._encoder is not None:
            return self._checked_encoder(self._encoder)
        async with self._load_lock:
            if self._encoder is None:
                self._encoder = await asyncio.to_thread(self._load_encoder)
            return self._checked_encoder(self._encoder)

    def _checked_encoder(self, encoder: SentenceEncoder) -> SentenceEncoder:
        # ``sentence-transformers`` 6.x renamed the getter; keep the old name as a
        # fallback so a future minor upgrade cannot break startup silently.
        getter = getattr(encoder, "get_embedding_dimension", None)
        if getter is None:
            getter = getattr(encoder, "get_sentence_embedding_dimension", None)
        actual_dimension = int(getter()) if getter is not None else None
        if actual_dimension is not None and actual_dimension != self._dimension:
            logger.error(
                "Embedding dimension mismatch: model=%s expected=%s actual=%s",
                self._model_name,
                self._dimension,
                actual_dimension,
            )
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding model dimension does not match EMBEDDING_DIM.",
            )
        return encoder

    def _load_encoder(self) -> SentenceEncoder:
        try:
            from sentence_transformers import SentenceTransformer
        except Exception as exc:
            logger.exception("The sentence-transformers runtime is not importable")
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding model runtime is not installed.",
            ) from exc

        try:
            return SentenceTransformer(
                self._model_name,
                cache_folder=self._cache_dir,
            )
        except Exception as exc:
            logger.exception("Could not load the embedding model: model=%s", self._model_name)
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding model could not be loaded.",
            ) from exc

    def _to_vectors(self, matrix: Any) -> list[list[float]]:
        rows = matrix.tolist() if hasattr(matrix, "tolist") else matrix
        if not isinstance(rows, list):
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                "The embedding model returned an unsupported result.",
            )
        if not rows:
            return []
        if not isinstance(rows[0], list | tuple):
            # A single vector was returned where a batch was expected.
            rows = [rows]

        vectors: list[list[float]] = []
        for row in rows:
            values = [float(item) for item in row]
            if len(values) != self._dimension:
                raise AppError(
                    ErrorCode.EMBEDDING_PROVIDER_ERROR,
                    "The embedding model returned a vector of the wrong dimension.",
                )
            if not all(math.isfinite(value) for value in values):
                raise AppError(
                    ErrorCode.EMBEDDING_PROVIDER_ERROR,
                    "The embedding model returned a non-finite vector.",
                )
            norm = math.sqrt(sum(value * value for value in values))
            if norm == 0.0:
                raise AppError(
                    ErrorCode.EMBEDDING_PROVIDER_ERROR,
                    "The embedding model returned a zero vector.",
                )
            vectors.append([value / norm for value in values])
        return vectors


def build_embedding_provider(settings: Settings) -> EmbeddingProvider:
    """Build the configured embedding provider or fail with a stable error code."""
    provider = settings.embedding_provider.strip().casefold()
    if provider == _FAKE_PROVIDER:
        # Never let fake vectors masquerade as a real model in ``index_versions``:
        # switching to the real provider would otherwise match the model name while
        # querying incompatible vectors.
        model_name = settings.embedding_model
        if not model_name.casefold().startswith(_FAKE_PROVIDER):
            model_name = f"{_FAKE_PROVIDER}:{model_name}"
        return FakeEmbeddingProvider(
            model_name=model_name,
            dimension=settings.embedding_dim,
        )
    if provider == _SENTENCE_TRANSFORMERS_PROVIDER:
        expected_dimension = _KNOWN_MODEL_DIMENSIONS.get(settings.embedding_model)
        if expected_dimension is not None and expected_dimension != settings.embedding_dim:
            raise AppError(
                ErrorCode.EMBEDDING_PROVIDER_ERROR,
                f"The embedding model requires EMBEDDING_DIM={expected_dimension}.",
            )
        return SentenceTransformerEmbeddingProvider(
            model_name=settings.embedding_model,
            dimension=settings.embedding_dim,
            cache_dir=settings.embedding_cache_dir,
            batch_size=settings.embedding_batch_size,
        )
    if provider == _FASTEMBED_PROVIDER:
        raise AppError(
            ErrorCode.EMBEDDING_PROVIDER_ERROR,
            "The pinned fastembed version does not ship this model; "
            "use EMBEDDING_PROVIDER=sentence_transformers.",
        )
    raise AppError(
        ErrorCode.EMBEDDING_PROVIDER_ERROR,
        "The configured embedding provider is not available.",
    )
