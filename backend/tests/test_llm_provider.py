"""Fake LLM provider and provider selection (phase 5, step 1)."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest

from app.application.prompting import build_grounded_prompt
from app.domain.errors import AppError, ErrorCode
from app.domain.llm import LLMRequest
from app.domain.retrieval import RetrievedChunk
from app.infrastructure.config import Settings
from app.infrastructure.llm import FakeLLMProvider, build_llm_provider


def _request() -> LLMRequest:
    chunk = RetrievedChunk(
        chunk_id=uuid4(),
        source_id=uuid4(),
        index_version_id=uuid4(),
        technology_id=uuid4(),
        chunk_index=0,
        content="Run pip install example.",
        score=0.9,
        source_title="guide.md",
        source_url="https://docs.example/guide",
        metadata={"title": "Install", "url": "https://docs.example/install", "page": None},
    )
    return build_grounded_prompt(
        technology_name="FastAPI",
        question="How do I install it?",
        chunks=[chunk],
    ).request


def test_build_llm_provider_returns_the_fake_provider() -> None:
    provider = build_llm_provider(Settings(llm_provider="fake"))

    assert isinstance(provider, FakeLLMProvider)
    assert provider.model_name == "fake-llm"


def test_an_unavailable_provider_raises_llm_provider_error() -> None:
    with pytest.raises(AppError) as exc_info:
        build_llm_provider(Settings(llm_provider="openai"))

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR


async def test_fake_provider_answers_from_the_first_fragment_and_cites_it() -> None:
    provider = FakeLLMProvider()
    request = _request()

    response = await provider.generate(request)

    payload = json.loads(response.content)
    assert payload["answer"] == "Run pip install example."
    assert payload["citations"] == ["C1"]
    assert payload["sufficient"] is True
    assert payload["unsupported_parts"] == []
    assert provider.requests == [request]


async def test_fake_provider_without_fragments_refuses_to_answer() -> None:
    provider = FakeLLMProvider()
    request = LLMRequest(
        system_prompt="system",
        user_prompt="Selected technology: FastAPI\n\nQuestion:\nquestion",
        response_schema={"type": "object"},
    )

    response = await provider.generate(request)

    payload = json.loads(response.content)
    assert payload["answer"] == ""
    assert payload["citations"] == []
    assert payload["sufficient"] is False


async def test_fake_provider_consumes_a_script_in_order() -> None:
    provider = FakeLLMProvider(responses=["first", "second"])

    first = await provider.generate(_request())
    second = await provider.generate(_request())

    assert first.content == "first"
    assert second.content == "second"
    with pytest.raises(AppError) as exc_info:
        await provider.generate(_request())
    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR


def test_llm_request_rejects_empty_prompts() -> None:
    with pytest.raises(ValueError):
        LLMRequest(system_prompt=" ", user_prompt="question", response_schema={})
    with pytest.raises(ValueError):
        LLMRequest(system_prompt="system", user_prompt="", response_schema={})
