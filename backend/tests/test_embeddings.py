"""Embedding providers: fake determinism and the real E5 adapter contract."""

from __future__ import annotations

import math
import sys
import types
from collections.abc import Sequence
from typing import Any

import pytest

from app.domain.errors import AppError, ErrorCode
from app.infrastructure.config import Settings
from app.infrastructure.embeddings import (
    FakeEmbeddingProvider,
    SentenceTransformerEmbeddingProvider,
    build_embedding_provider,
)

MODEL = "intfloat/multilingual-e5-small"


class RecordingEncoder:
    """Stand-in for ``SentenceTransformer`` that records every call."""

    def __init__(
        self,
        *,
        dimension: int = 384,
        actual_dimension: int | None = None,
        vectors: list[list[float]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._actual_dimension = dimension if actual_dimension is None else actual_dimension
        self._vectors = vectors
        self._error = error
        self.calls: list[dict[str, Any]] = []

    def get_embedding_dimension(self) -> int | None:
        return self._actual_dimension

    def encode(
        self,
        inputs: Sequence[str],
        *,
        batch_size: int,
        normalize_embeddings: bool,
        convert_to_numpy: bool,
    ) -> list[list[float]]:
        self.calls.append(
            {
                "sentences": list(inputs),
                "batch_size": batch_size,
                "normalize_embeddings": normalize_embeddings,
                "convert_to_numpy": convert_to_numpy,
            }
        )
        if self._error is not None:
            raise self._error
        if self._vectors is not None:
            return self._vectors
        return [[3.0, 4.0] + [0.0] * 382 for _ in inputs]


def _provider(
    encoder: RecordingEncoder,
    *,
    dimension: int = 384,
    batch_size: int = 16,
) -> SentenceTransformerEmbeddingProvider:
    return SentenceTransformerEmbeddingProvider(
        model_name=MODEL,
        dimension=dimension,
        batch_size=batch_size,
        encoder=encoder,
    )


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "embedding_provider": "sentence_transformers",
        "embedding_model": MODEL,
        "embedding_dim": 384,
    }
    values.update(overrides)
    return Settings(**values)


def test_fake_embeddings_are_deterministic_and_unit_length() -> None:
    provider = FakeEmbeddingProvider(model_name="fake-v1", dimension=32)

    first = provider._embed("same text")
    second = provider._embed("same text")
    other = provider._embed("different text")

    assert first == second
    assert first != other
    assert len(first) == 32
    assert math.isclose(math.sqrt(sum(value * value for value in first)), 1.0, rel_tol=1e-9)


async def test_fake_batch_order_is_preserved() -> None:
    provider = FakeEmbeddingProvider(model_name="fake-v1", dimension=8)

    vectors = await provider.embed_documents(["one", "two", "three"])

    assert len(vectors) == 3
    assert vectors[0] == await provider.embed_query("one")
    assert vectors[1] == await provider.embed_query("two")
    assert vectors[2] == await provider.embed_query("three")


async def test_fake_empty_text_is_a_provider_error() -> None:
    provider = FakeEmbeddingProvider(model_name="fake-v1", dimension=8)

    with pytest.raises(AppError) as exc_info:
        await provider.embed_query("   ")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


def test_fake_dimension_must_be_positive() -> None:
    with pytest.raises(ValueError):
        FakeEmbeddingProvider(model_name="fake-v1", dimension=0)


async def test_documents_use_the_e5_passage_prefix_and_are_normalized() -> None:
    encoder = RecordingEncoder()
    provider = _provider(encoder)

    vector = (await provider.embed_documents(["Install the package."]))[0]

    assert encoder.calls[0]["sentences"] == ["passage: Install the package."]
    assert math.isclose(vector[0], 0.6, rel_tol=1e-9)
    assert math.isclose(vector[1], 0.8, rel_tol=1e-9)
    assert math.isclose(math.sqrt(sum(value * value for value in vector)), 1.0, rel_tol=1e-9)


async def test_queries_use_the_e5_query_prefix() -> None:
    encoder = RecordingEncoder()
    provider = _provider(encoder)

    await provider.embed_query("How do I install it?")

    assert encoder.calls[0]["sentences"] == ["query: How do I install it?"]


async def test_documents_preserve_order_and_pass_the_batch_size() -> None:
    encoder = RecordingEncoder(
        vectors=[
            [1.0, 1.0] + [0.0] * 382,
            [2.0, 1.0] + [0.0] * 382,
            [3.0, 1.0] + [0.0] * 382,
        ]
    )
    provider = _provider(encoder, batch_size=7)

    vectors = await provider.embed_documents(["one", "two", "three"])

    assert [round(vector[0], 6) for vector in vectors] == [0.707107, 0.894427, 0.948683]
    assert encoder.calls[0]["batch_size"] == 7
    assert encoder.calls[0]["normalize_embeddings"] is True
    assert encoder.calls[0]["convert_to_numpy"] is True


async def test_empty_document_batch_does_not_touch_the_model() -> None:
    encoder = RecordingEncoder()
    provider = _provider(encoder)

    assert await provider.embed_documents([]) == []
    assert encoder.calls == []


async def test_empty_query_is_a_provider_error() -> None:
    provider = _provider(RecordingEncoder())

    with pytest.raises(AppError) as exc_info:
        await provider.embed_query("  ")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


async def test_model_dimension_mismatch_is_a_provider_error() -> None:
    provider = _provider(RecordingEncoder(actual_dimension=512))

    with pytest.raises(AppError) as exc_info:
        await provider.embed_query("question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


async def test_wrong_returned_vector_width_is_a_provider_error() -> None:
    provider = _provider(RecordingEncoder(vectors=[[1.0, 0.0]]))

    with pytest.raises(AppError) as exc_info:
        await provider.embed_query("question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


async def test_zero_vector_is_a_provider_error() -> None:
    provider = _provider(RecordingEncoder(vectors=[[0.0] * 384]))

    with pytest.raises(AppError) as exc_info:
        await provider.embed_query("question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


async def test_non_finite_vector_is_a_provider_error() -> None:
    provider = _provider(RecordingEncoder(vectors=[[math.inf] + [0.0] * 383]))

    with pytest.raises(AppError) as exc_info:
        await provider.embed_query("question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


async def test_inference_failure_is_a_safe_provider_error() -> None:
    provider = _provider(RecordingEncoder(error=RuntimeError("vendor exploded")))

    with pytest.raises(AppError) as exc_info:
        await provider.embed_documents(["text"])

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR
    assert "exploded" not in exc_info.value.message


async def test_model_load_failure_is_a_safe_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_module = types.ModuleType("sentence_transformers")

    class FailingSentenceTransformer:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            raise OSError("could not download weights")

    fake_module.SentenceTransformer = FailingSentenceTransformer  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)

    provider = SentenceTransformerEmbeddingProvider(model_name=MODEL, dimension=384)

    with pytest.raises(AppError) as exc_info:
        await provider.embed_query("question")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR
    assert "download" not in exc_info.value.message


def test_builder_keeps_the_fake_provider_working() -> None:
    provider = build_embedding_provider(
        _settings(
            embedding_provider="fake",
            embedding_model="fake-embedding-v1",
            embedding_dim=384,
        )
    )

    assert isinstance(provider, FakeEmbeddingProvider)
    assert provider.model_name == "fake-embedding-v1"
    assert provider.dimension == 384


def test_builder_builds_the_real_provider_without_loading_weights() -> None:
    provider = build_embedding_provider(_settings())

    assert isinstance(provider, SentenceTransformerEmbeddingProvider)
    assert provider.model_name == MODEL
    assert provider.dimension == 384


def test_fake_provider_never_masquerades_as_a_real_model() -> None:
    provider = build_embedding_provider(_settings(embedding_provider="fake"))

    assert isinstance(provider, FakeEmbeddingProvider)
    assert provider.model_name == f"fake:{MODEL}"


def test_builder_rejects_a_dimension_that_does_not_match_the_model() -> None:
    with pytest.raises(AppError) as exc_info:
        build_embedding_provider(_settings(embedding_dim=1536))

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR
    assert "384" in exc_info.value.message


def test_builder_rejects_fastembed_with_a_clear_reason() -> None:
    with pytest.raises(AppError) as exc_info:
        build_embedding_provider(_settings(embedding_provider="fastembed"))

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR
    assert "sentence_transformers" in exc_info.value.message


def test_builder_rejects_an_unknown_provider() -> None:
    with pytest.raises(AppError) as exc_info:
        build_embedding_provider(_settings(embedding_provider="nope"))

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


def test_provider_rejects_invalid_constructor_values() -> None:
    with pytest.raises(ValueError):
        SentenceTransformerEmbeddingProvider(model_name=MODEL, dimension=0)
    with pytest.raises(ValueError):
        SentenceTransformerEmbeddingProvider(model_name=MODEL, dimension=384, batch_size=0)
