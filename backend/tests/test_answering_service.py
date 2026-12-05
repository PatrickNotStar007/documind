"""Answer use case: sufficiency gate, retries, citation validation and logging."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest

from app.application.answering import AnswerService
from app.domain.answering import (
    INSUFFICIENT_CONTEXT_ANSWER,
    PARTIAL_ANSWER_LIMITATION,
    QUESTION_MAX_LENGTH,
    AnswerResult,
)
from app.domain.entities import Technology
from app.domain.errors import AppError, ErrorCode
from app.domain.llm import LLMRequest, LLMResponse
from app.domain.retrieval import RetrievalResult, RetrievedChunk
from app.domain.values import Slug


def _technology() -> Technology:
    return Technology.create(name="FastAPI", slug=Slug.parse("fastapi"), description=None)


def _chunk(
    *,
    content: str = "Run pip install example.",
    title: str = "Install",
    url: str | None = "https://docs.example/install",
    page: int | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid4(),
        source_id=uuid4(),
        index_version_id=uuid4(),
        technology_id=uuid4(),
        chunk_index=0,
        content=content,
        score=0.9,
        source_title="guide.md",
        source_url="https://docs.example/guide",
        metadata={"title": title, "url": url, "page": page, "heading": "Install"},
    )


def _answer_json(
    *,
    answer: str = "Run pip install example.",
    citations: Sequence[str] = ("C1",),
    sufficient: bool = True,
    unsupported_parts: Sequence[str] = (),
    extra: dict[str, object] | None = None,
) -> str:
    payload: dict[str, object] = {
        "answer": answer,
        "citations": list(citations),
        "sufficient": sufficient,
        "unsupported_parts": list(unsupported_parts),
    }
    if extra is not None:
        payload.update(extra)
    return json.dumps(payload)


class StubRetrieval:
    """Retrieval stub; records calls and returns a canned result or raises."""

    def __init__(self, result: RetrievalResult | Exception) -> None:
        self.result = result
        self.calls: list[tuple[UUID, str]] = []

    async def search(self, technology_id: UUID, question: str) -> RetrievalResult:
        self.calls.append((technology_id, question))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class ScriptedProvider:
    """LLM stub returning canned text or raising a canned exception."""

    model_name = "test-llm"

    def __init__(self, *responses: str | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if not self.responses:
            raise AssertionError("unexpected LLM call")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return LLMResponse(content=response)


class SlowProvider:
    """LLM stub that never answers before the configured timeout."""

    model_name = "slow-llm"

    async def generate(self, request: LLMRequest) -> LLMResponse:
        await asyncio.sleep(0.2)
        return LLMResponse(content="{}")


def _service(
    retrieval: StubRetrieval,
    provider: ScriptedProvider | SlowProvider,
    *,
    timeout: float = 1.0,
) -> AnswerService:
    return AnswerService(
        retrieval=retrieval,
        llm_provider=provider,
        request_timeout_seconds=timeout,
    )


async def test_empty_retrieval_returns_insufficient_without_calling_the_llm() -> None:
    retrieval = StubRetrieval(RetrievalResult())
    provider = ScriptedProvider()
    service = _service(retrieval, provider)

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is True
    assert result.answer == INSUFFICIENT_CONTEXT_ANSWER
    assert result.sources == ()
    assert provider.requests == []


async def test_sufficient_answer_uses_verified_sources_from_retrieved_chunks() -> None:
    chunk = _chunk(page=7)
    provider = ScriptedProvider(_answer_json())
    service = _service(StubRetrieval(RetrievalResult(chunks=(chunk,))), provider)

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is False
    assert result.answer == "Run pip install example."
    assert result.limitations == ()
    assert len(result.sources) == 1
    source = result.sources[0]
    assert source.source_id == chunk.source_id
    assert source.chunk_id == chunk.chunk_id
    assert source.title == chunk.title
    assert source.url == chunk.url
    assert source.page == 7
    assert source.quote == chunk.content
    assert len(provider.requests) == 1


async def test_partial_answer_is_flagged_with_the_model_limitations() -> None:
    provider = ScriptedProvider(
        _answer_json(
            answer="Run pip install example.",
            sufficient=False,
            unsupported_parts=["Deployment steps"],
        )
    )
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is False
    assert result.answer == "Run pip install example."
    assert result.limitations == ("Deployment steps",)


async def test_partial_answer_without_explicit_parts_gets_a_generic_limitation() -> None:
    provider = ScriptedProvider(_answer_json(sufficient=False))
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is False
    assert result.limitations == (PARTIAL_ANSWER_LIMITATION,)


async def test_model_with_an_empty_answer_is_treated_as_insufficient() -> None:
    provider = ScriptedProvider(_answer_json(answer="", sufficient=False))
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is True
    assert result.answer == INSUFFICIENT_CONTEXT_ANSWER
    assert result.sources == ()


async def test_fabricated_alias_is_dropped_and_the_answer_is_refused() -> None:
    provider = ScriptedProvider(_answer_json(citations=["C99"]))
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is True
    assert result.answer == INSUFFICIENT_CONTEXT_ANSWER
    assert result.sources == ()


async def test_answer_without_any_citation_is_refused() -> None:
    provider = ScriptedProvider(_answer_json(citations=[]))
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is True
    assert result.sources == ()


async def test_only_valid_citations_are_kept() -> None:
    kept = _chunk(content="kept")
    second = _chunk(content="second")
    provider = ScriptedProvider(_answer_json(citations=["C1", "C99", "C2"]))
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(kept, second))),
        provider,
    )

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is False
    assert [source.chunk_id for source in result.sources] == [kept.chunk_id, second.chunk_id]


async def test_aliases_are_normalized_before_validation() -> None:
    chunk = _chunk()
    provider = ScriptedProvider(_answer_json(citations=[" c1 "]))
    service = _service(StubRetrieval(RetrievalResult(chunks=(chunk,))), provider)

    result = await service.answer(technology=_technology(), question="question")

    assert [source.chunk_id for source in result.sources] == [chunk.chunk_id]


async def test_invalid_json_is_retried_once_then_succeeds() -> None:
    provider = ScriptedProvider("not json", _answer_json())
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    result = await service.answer(technology=_technology(), question="question")

    assert result.insufficient_context is False
    assert len(provider.requests) == 2


async def test_invalid_json_twice_raises_llm_provider_error() -> None:
    provider = ScriptedProvider("not json", "{}")
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    with pytest.raises(AppError) as exc_info:
        await service.answer(technology=_technology(), question="question")

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert len(provider.requests) == 2


async def test_provider_exception_is_mapped_without_retry() -> None:
    provider = ScriptedProvider(RuntimeError("vendor exploded"))
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    with pytest.raises(AppError) as exc_info:
        await service.answer(technology=_technology(), question="question")

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert "exploded" not in exc_info.value.message
    assert len(provider.requests) == 1


async def test_provider_app_error_is_normalized_to_llm_provider_error() -> None:
    provider = ScriptedProvider(AppError(ErrorCode.INVALID_INPUT, "provider detail"))
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    with pytest.raises(AppError) as exc_info:
        await service.answer(technology=_technology(), question="question")

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert "provider detail" not in exc_info.value.message


async def test_provider_llm_error_message_is_preserved() -> None:
    message = "The language model provider rejected the API key."
    provider = ScriptedProvider(AppError(ErrorCode.LLM_PROVIDER_ERROR, message))
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        provider,
    )

    with pytest.raises(AppError) as exc_info:
        await service.answer(technology=_technology(), question="question")

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert exc_info.value.message == message


async def test_provider_timeout_is_mapped_to_a_provider_error() -> None:
    service = _service(
        StubRetrieval(RetrievalResult(chunks=(_chunk(),))),
        SlowProvider(),
        timeout=0.01,
    )

    with pytest.raises(AppError) as exc_info:
        await service.answer(technology=_technology(), question="question")

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR


async def test_empty_question_is_invalid_input_before_retrieval() -> None:
    retrieval = StubRetrieval(RetrievalResult(chunks=(_chunk(),)))
    provider = ScriptedProvider()
    service = _service(retrieval, provider)

    with pytest.raises(AppError) as exc_info:
        await service.answer(technology=_technology(), question="   ")

    assert exc_info.value.code is ErrorCode.INVALID_INPUT
    assert retrieval.calls == []


async def test_too_long_question_is_invalid_input() -> None:
    retrieval = StubRetrieval(RetrievalResult(chunks=(_chunk(),)))
    provider = ScriptedProvider()
    service = _service(retrieval, provider)

    with pytest.raises(AppError) as exc_info:
        await service.answer(
            technology=_technology(),
            question="x" * (QUESTION_MAX_LENGTH + 1),
        )

    assert exc_info.value.code is ErrorCode.INVALID_INPUT
    assert retrieval.calls == []


async def test_retrieval_is_scoped_to_the_selected_technology() -> None:
    technology = _technology()
    retrieval = StubRetrieval(RetrievalResult(chunks=(_chunk(),)))
    provider = ScriptedProvider(_answer_json())
    service = _service(retrieval, provider)

    await service.answer(technology=technology, question="  How do I install it?  ")

    assert retrieval.calls == [(technology.id, "How do I install it?")]


async def test_model_cannot_create_sources() -> None:
    chunk = _chunk(title="Real title", url="https://docs.example/real")
    provider = ScriptedProvider(
        _answer_json(
            extra={
                "sources": [
                    {
                        "source_id": str(uuid4()),
                        "chunk_id": str(uuid4()),
                        "title": "Fabricated title",
                        "url": "https://evil.example",
                        "page": 99,
                        "quote": "fabricated",
                    }
                ]
            }
        )
    )
    service = _service(StubRetrieval(RetrievalResult(chunks=(chunk,))), provider)

    result = await service.answer(technology=_technology(), question="question")

    assert len(result.sources) == 1
    source = result.sources[0]
    assert source.title == "Real title"
    assert source.url == "https://docs.example/real"
    assert source.page is None
    assert source.quote == chunk.content


async def test_logs_do_not_contain_the_question_or_the_answer(
    caplog: pytest.LogCaptureFixture,
) -> None:
    question = "UNIQUE-QUESTION-9f1c"
    answer_text = "UNIQUE-ANSWER-7b2d"
    chunk = _chunk(content="Documented fact used for the answer.")
    provider = ScriptedProvider(_answer_json(answer=answer_text))
    service = _service(StubRetrieval(RetrievalResult(chunks=(chunk,))), provider)
    caplog.set_level(logging.INFO)

    result = await service.answer(technology=_technology(), question=question)

    assert result.answer == answer_text
    assert question not in caplog.text
    assert answer_text not in caplog.text


def test_constructor_rejects_a_non_positive_timeout() -> None:
    with pytest.raises(ValueError):
        AnswerService(
            retrieval=StubRetrieval(RetrievalResult()),
            llm_provider=ScriptedProvider(),
            request_timeout_seconds=0.0,
        )


def test_answer_result_insufficient_has_no_sources() -> None:
    result = AnswerResult.insufficient()

    assert result.insufficient_context is True
    assert result.sources == ()
