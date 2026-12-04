"""End-to-end answers endpoint: citations, refusal, no history (phase 5)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.application.answering import AnswerService
from app.domain.llm import LLMProvider, LLMRequest, LLMResponse
from app.infrastructure.config import Settings
from app.infrastructure.llm import FakeLLMProvider

pytestmark = pytest.mark.integration

MARKDOWN = b"""# Install

Run `pip install example` to install the package.
"""

BETA_MARKDOWN = b"""# Beta

BETA-ONLY-MARKER deployment notes.
"""

_TABLE_COUNTS = text(
    "SELECT 'technologies', count(*) FROM technologies "
    "UNION ALL SELECT 'sources', count(*) FROM sources "
    "UNION ALL SELECT 'index_versions', count(*) FROM index_versions "
    "UNION ALL SELECT 'document_chunks', count(*) FROM document_chunks"
)


class ExplodingProvider:
    """Fails the test if the answering service ever calls the model."""

    model_name = "exploding-llm"

    async def generate(self, request: LLMRequest) -> LLMResponse:
        raise AssertionError("the LLM must not be called without retrieval results")


class FailingProvider:
    """Simulates a provider failure with a secret-like message."""

    model_name = "failing-llm"

    async def generate(self, request: LLMRequest) -> LLMResponse:
        raise RuntimeError("vendor secret details")


def _enabled(settings: Settings, **updates: object) -> Settings:
    return settings.model_copy(update={"indexing_enabled": True, **updates})


async def _create_technology(client: AsyncClient, *, slug: str) -> str:
    response = await client.post(
        "/api/v1/technologies",
        json={"name": slug.title(), "slug": slug},
    )
    assert response.status_code == 201
    return str(response.json()["id"])


async def _upload_markdown(
    client: AsyncClient,
    technology_id: str,
    *,
    content: bytes = MARKDOWN,
) -> str:
    response = await client.post(
        f"/api/v1/technologies/{technology_id}/sources/upload",
        files={"file": ("guide.md", content, "text/markdown")},
    )
    assert response.status_code == 201
    return str(response.json()["id"])


async def _first_chunk_content(database_url: str, source_id: str) -> str:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            content = (
                await connection.execute(
                    text(
                        "SELECT content FROM document_chunks "
                        "WHERE source_id = :source_id "
                        "ORDER BY chunk_index LIMIT 1"
                    ),
                    {"source_id": UUID(source_id)},
                )
            ).scalar_one()
    finally:
        await engine.dispose()
    return str(content)


async def _table_counts(database_url: str) -> dict[str, int]:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            rows = (await connection.execute(_TABLE_COUNTS)).all()
    finally:
        await engine.dispose()
    return {str(row[0]): int(row[1]) for row in rows}


def _answer_service(app: FastAPI, provider: LLMProvider) -> AnswerService:
    return AnswerService(
        retrieval=app.state.retrieval_service,
        llm_provider=provider,
        request_timeout_seconds=5.0,
    )


async def test_answer_returns_verified_sources_from_the_selected_technology(
    settings: Settings,
    client_factory: Callable[[Settings], AbstractAsyncContextManager[AsyncClient]],
    clean_database: str,
) -> None:
    async with client_factory(_enabled(settings)) as client:
        technology_id = await _create_technology(client, slug="fastapi")
        source_id = await _upload_markdown(client, technology_id)
        question = await _first_chunk_content(clean_database, source_id)

        response = await client.post(
            "/api/v1/answers",
            json={"technology_id": technology_id, "question": question},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["insufficient_context"] is False
    assert body["limitations"] == []
    assert body["answer"]
    assert len(body["sources"]) == 1
    source = body["sources"][0]
    assert source["source_id"] == source_id
    assert source["chunk_id"]
    assert source["title"]
    assert source["quote"]


async def test_threshold_miss_returns_insufficient_context_without_calling_the_llm(
    settings: Settings,
    app_client_factory: Callable[
        [Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]
    ],
    clean_database: str,
) -> None:
    async with app_client_factory(_enabled(settings, retrieval_min_score=0.99)) as (app, client):
        technology_id = await _create_technology(client, slug="threshold")
        await _upload_markdown(client, technology_id)
        app.state.answer_service = _answer_service(app, ExplodingProvider())

        response = await client.post(
            "/api/v1/answers",
            json={"technology_id": technology_id, "question": "unrelated question"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["insufficient_context"] is True
    assert body["sources"] == []
    assert body["answer"] == "Not enough information was found in the selected documentation."


async def test_answer_without_indexed_documents_returns_no_indexed_documents(
    client: AsyncClient,
    clean_database: str,
) -> None:
    technology_id = await _create_technology(client, slug="no-index")

    response = await client.post(
        "/api/v1/answers",
        json={"technology_id": technology_id, "question": "question"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "NO_INDEXED_DOCUMENTS"


async def test_answer_for_unknown_technology_returns_not_found(
    client: AsyncClient,
    clean_database: str,
) -> None:
    response = await client.post(
        "/api/v1/answers",
        json={"technology_id": str(uuid4()), "question": "question"},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INVALID_INPUT"


async def test_blank_question_is_rejected(
    client: AsyncClient,
    clean_database: str,
) -> None:
    technology_id = await _create_technology(client, slug="blank")

    response = await client.post(
        "/api/v1/answers",
        json={"technology_id": technology_id, "question": "   "},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_INPUT"


async def test_too_long_question_is_rejected(
    client: AsyncClient,
    clean_database: str,
) -> None:
    technology_id = await _create_technology(client, slug="long")

    response = await client.post(
        "/api/v1/answers",
        json={"technology_id": technology_id, "question": "x" * 2001},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_INPUT"


async def test_answering_does_not_persist_history(
    settings: Settings,
    client_factory: Callable[[Settings], AbstractAsyncContextManager[AsyncClient]],
    clean_database: str,
) -> None:
    async with client_factory(_enabled(settings)) as client:
        technology_id = await _create_technology(client, slug="history")
        source_id = await _upload_markdown(client, technology_id)
        question = await _first_chunk_content(clean_database, source_id)
        before = await _table_counts(clean_database)

        response = await client.post(
            "/api/v1/answers",
            json={"technology_id": technology_id, "question": question},
        )

        after = await _table_counts(clean_database)

    assert response.status_code == 200
    assert after == before


async def test_answer_logs_do_not_contain_the_question_or_the_answer(
    settings: Settings,
    app_client_factory: Callable[
        [Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]
    ],
    clean_database: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    answer_text = "UNIQUE-ANSWER-1c7a"
    async with app_client_factory(_enabled(settings)) as (app, client):
        technology_id = await _create_technology(client, slug="logs")
        source_id = await _upload_markdown(client, technology_id)
        question = await _first_chunk_content(clean_database, source_id)
        provider = FakeLLMProvider(
            responses=[
                json.dumps(
                    {
                        "answer": answer_text,
                        "citations": ["C1"],
                        "sufficient": True,
                        "unsupported_parts": [],
                    }
                )
            ]
        )
        app.state.answer_service = _answer_service(app, provider)
        caplog.set_level(logging.INFO)

        response = await client.post(
            "/api/v1/answers",
            json={"technology_id": technology_id, "question": question},
        )

    assert response.status_code == 200
    assert response.json()["answer"] == answer_text
    assert question not in caplog.text
    assert answer_text not in caplog.text


async def test_partial_answer_is_returned_with_limitations(
    settings: Settings,
    app_client_factory: Callable[
        [Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]
    ],
    clean_database: str,
) -> None:
    async with app_client_factory(_enabled(settings)) as (app, client):
        technology_id = await _create_technology(client, slug="partial")
        source_id = await _upload_markdown(client, technology_id)
        question = await _first_chunk_content(clean_database, source_id)
        provider = FakeLLMProvider(
            responses=[
                json.dumps(
                    {
                        "answer": "Install with pip.",
                        "citations": ["C1"],
                        "sufficient": False,
                        "unsupported_parts": ["Deployment steps"],
                    }
                )
            ]
        )
        app.state.answer_service = _answer_service(app, provider)

        response = await client.post(
            "/api/v1/answers",
            json={"technology_id": technology_id, "question": question},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["insufficient_context"] is False
    assert body["answer"] == "Install with pip."
    assert body["limitations"] == ["Deployment steps"]
    assert len(body["sources"]) == 1


async def test_fabricated_citation_is_refused(
    settings: Settings,
    app_client_factory: Callable[
        [Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]
    ],
    clean_database: str,
) -> None:
    async with app_client_factory(_enabled(settings)) as (app, client):
        technology_id = await _create_technology(client, slug="fabricated")
        source_id = await _upload_markdown(client, technology_id)
        question = await _first_chunk_content(clean_database, source_id)
        provider = FakeLLMProvider(
            responses=[
                json.dumps(
                    {
                        "answer": "Fabricated answer.",
                        "citations": ["C99"],
                        "sufficient": True,
                        "unsupported_parts": [],
                    }
                )
            ]
        )
        app.state.answer_service = _answer_service(app, provider)

        response = await client.post(
            "/api/v1/answers",
            json={"technology_id": technology_id, "question": question},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["insufficient_context"] is True
    assert body["sources"] == []


async def test_answer_never_returns_sources_from_another_technology(
    settings: Settings,
    client_factory: Callable[[Settings], AbstractAsyncContextManager[AsyncClient]],
    clean_database: str,
) -> None:
    async with client_factory(_enabled(settings)) as client:
        alpha_id = await _create_technology(client, slug="alpha-answers")
        beta_id = await _create_technology(client, slug="beta-answers")
        alpha_source = await _upload_markdown(client, alpha_id)
        await _upload_markdown(client, beta_id, content=BETA_MARKDOWN)
        question = await _first_chunk_content(clean_database, alpha_source)

        response = await client.post(
            "/api/v1/answers",
            json={"technology_id": alpha_id, "question": question},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["sources"]
    assert all(source["source_id"] == alpha_source for source in body["sources"])
    assert "BETA-ONLY-MARKER" not in body["answer"]


async def test_provider_failure_returns_llm_provider_error(
    settings: Settings,
    app_client_factory: Callable[
        [Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]
    ],
    clean_database: str,
) -> None:
    async with app_client_factory(_enabled(settings)) as (app, client):
        technology_id = await _create_technology(client, slug="provider-error")
        source_id = await _upload_markdown(client, technology_id)
        question = await _first_chunk_content(clean_database, source_id)
        app.state.answer_service = _answer_service(app, FailingProvider())

        response = await client.post(
            "/api/v1/answers",
            json={"technology_id": technology_id, "question": question},
        )

    assert response.status_code == 502
    body = response.json()
    assert body["error"]["code"] == "LLM_PROVIDER_ERROR"
    assert "secret" not in body["error"]["message"]
