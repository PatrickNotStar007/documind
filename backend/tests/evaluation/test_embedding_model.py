"""Real-model evaluation for the phase 4 embedding adapter.

This module is excluded from the normal unit run (``-m "not slow"``). It needs the
pinned runtime and a downloaded model, so it is opt-in:

    RUN_MODEL_TESTS=1 pytest -m model

Set ``EMBEDDING_MODEL_PATH`` to a local directory with the model files to run fully
offline (useful when the Hugging Face CDN is unavailable). Weights are cached under
``HF_HOME``/``EMBEDDING_CACHE_DIR``; CI never runs this module, so CI does not need
network access for model downloads.
"""

from __future__ import annotations

import math
import os

import pytest

pytestmark = [pytest.mark.slow, pytest.mark.model]

if os.environ.get("RUN_MODEL_TESTS") != "1":
    pytest.skip(
        "Real embedding model test; set RUN_MODEL_TESTS=1 to enable.",
        allow_module_level=True,
    )

pytest.importorskip("sentence_transformers")

from app.infrastructure.embeddings import SentenceTransformerEmbeddingProvider  # noqa: E402

MODEL = os.environ.get("EMBEDDING_MODEL_PATH", "intfloat/multilingual-e5-small")


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


async def test_real_model_returns_normalized_384_dimensional_vectors() -> None:
    provider = SentenceTransformerEmbeddingProvider(model_name=MODEL, dimension=384)

    vectors = await provider.embed_documents(["Install the package.", "Configure the theme."])

    assert len(vectors) == 2
    for vector in vectors:
        assert len(vector) == 384
        assert math.isclose(
            math.sqrt(sum(value * value for value in vector)),
            1.0,
            rel_tol=1e-5,
        )


async def test_real_model_ranks_a_russian_query_above_an_unrelated_passage() -> None:
    provider = SentenceTransformerEmbeddingProvider(model_name=MODEL, dimension=384)
    documents = [
        "Чтобы установить библиотеку, выполните команду pip install example.",
        "Цветовую тему интерфейса можно изменить в настройках профиля.",
        "Миграции базы данных применяются командой alembic upgrade head.",
    ]

    document_vectors = await provider.embed_documents(documents)
    query_vector = await provider.embed_query("Как установить библиотеку через pip?")
    scores = [_cosine(query_vector, vector) for vector in document_vectors]

    assert scores[0] == max(scores)
    assert scores[0] > scores[1]
    assert scores[0] > scores[2]
