"""Deterministic fake embedding provider used until a real model is chosen."""

from __future__ import annotations

import math

import pytest

from app.domain.errors import AppError, ErrorCode
from app.infrastructure.embeddings import FakeEmbeddingProvider


async def test_embeddings_are_deterministic_and_unit_length() -> None:
    provider = FakeEmbeddingProvider(model_name="fake-v1", dimension=32)

    first = await provider.embed_query("same text")
    second = await provider.embed_query("same text")
    other = await provider.embed_query("different text")

    assert first == second
    assert first != other
    assert len(first) == 32
    assert math.isclose(math.sqrt(sum(value * value for value in first)), 1.0, rel_tol=1e-9)


async def test_batch_order_is_preserved() -> None:
    provider = FakeEmbeddingProvider(model_name="fake-v1", dimension=8)

    vectors = await provider.embed_documents(["one", "two", "three"])

    assert len(vectors) == 3
    assert vectors[0] == await provider.embed_query("one")
    assert vectors[1] == await provider.embed_query("two")
    assert vectors[2] == await provider.embed_query("three")


async def test_empty_text_is_a_provider_error() -> None:
    provider = FakeEmbeddingProvider(model_name="fake-v1", dimension=8)

    with pytest.raises(AppError) as exc_info:
        await provider.embed_query("   ")

    assert exc_info.value.code is ErrorCode.EMBEDDING_PROVIDER_ERROR


def test_dimension_must_be_positive() -> None:
    with pytest.raises(ValueError):
        FakeEmbeddingProvider(model_name="fake-v1", dimension=0)
