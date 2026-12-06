"""Deterministic evaluation harness for the answer pipeline (phase 7).

The harness runs the real ``RetrievalService`` and ``AnswerService`` against an
in-memory vector store with fixed vectors. It checks the invariants the SPEC makes
non-negotiable — technology isolation, refusal without evidence, verified citations,
partial-answer marking and prompt-injection guardrails — without a database, network
or paid model call.

What it cannot measure is semantic answer quality: the scripted model response stands
in for a real LLM. Run the optional real-provider evaluation for that (see
``docs/decisions.md``).
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field

from app.application.answering import AnswerService
from app.application.retrieval import RetrievalService
from app.domain.entities import Technology
from app.domain.errors import AppError
from app.domain.llm import LLMRequest, LLMResponse
from app.domain.retrieval import RetrievedChunk
from app.domain.values import Slug

MODEL_NAME = "eval-embedding-v1"
DEFAULT_EVAL_SET = Path(__file__).with_name("eval_set.json")


class EvalChunk(BaseModel):
    """One indexed chunk in the evaluation fixture."""

    model_config = ConfigDict(extra="forbid")

    key: str
    technology: str = Field(pattern="^(selected|other)$")
    vector: list[float]
    content: str
    title: str = "Guide"
    url: str | None = "https://docs.example/guide"
    page: int | None = None


class EvalExpectation(BaseModel):
    """Assertions applied to the answer for one case."""

    model_config = ConfigDict(extra="forbid")

    insufficient_context: bool
    citation_keys: list[str] = Field(default_factory=list)
    forbidden_chunk_keys: list[str] = Field(default_factory=list)
    limitations_present: bool = False
    answer_contains: list[str] = Field(default_factory=list)
    answer_not_contains: list[str] = Field(default_factory=list)
    answer_equals: str | None = None
    llm_called: bool = True
    prompt_marks_untrusted: bool = True
    prompt_contains: list[str] = Field(default_factory=list)
    prompt_not_contains: list[str] = Field(default_factory=list)


class EvalCase(BaseModel):
    """One question, its documentation fixture and the expected behaviour."""

    model_config = ConfigDict(extra="forbid")

    id: str
    category: str
    technology: str
    question: str
    query_vector: list[float]
    chunks: list[EvalChunk]
    llm_response: dict[str, Any] | str
    min_score: float = 0.5
    top_k: int = 3
    expect: EvalExpectation

    def response_text(self) -> str:
        if isinstance(self.llm_response, str):
            return self.llm_response
        return json.dumps(self.llm_response, ensure_ascii=False)


@dataclass(frozen=True, slots=True)
class CaseResult:
    """Outcome of one eval case, with human-readable failure reasons."""

    case_id: str
    category: str
    passed: bool
    failures: tuple[str, ...]
    insufficient_context: bool
    answer: str
    citation_keys: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class StoredChunk:
    key: str
    technology_id: UUID
    vector: tuple[float, ...]
    content: str
    title: str
    url: str | None
    page: int | None
    chunk_id: UUID


class InMemoryRetrievalStore:
    """Minimal ``RetrievalStore`` with the same technology/threshold semantics."""

    def __init__(self, *, chunks: Sequence[StoredChunk], model_name: str) -> None:
        self._chunks = tuple(chunks)
        self._model_name = model_name

    async def active_embedding_models(self, technology_id: UUID) -> frozenset[str]:
        selected = any(chunk.technology_id == technology_id for chunk in self._chunks)
        return frozenset({self._model_name}) if selected else frozenset()

    async def search(
        self,
        *,
        technology_id: UUID,
        query_embedding: Sequence[float],
        embedding_model: str,
        limit: int,
        min_score: float,
    ) -> list[RetrievedChunk]:
        scored: list[tuple[float, StoredChunk]] = []
        for chunk in self._chunks:
            if chunk.technology_id != technology_id:
                continue
            score = _cosine(query_embedding, chunk.vector)
            if score >= min_score:
                scored.append((score, chunk))
        scored.sort(key=lambda item: (-item[0], str(item[1].chunk_id)))
        return [
            RetrievedChunk(
                chunk_id=chunk.chunk_id,
                source_id=uuid5(NAMESPACE_URL, f"eval-source:{chunk.key}"),
                index_version_id=uuid5(NAMESPACE_URL, "eval-index-version"),
                technology_id=chunk.technology_id,
                chunk_index=index,
                content=chunk.content,
                score=score,
                source_title=chunk.title,
                source_url=chunk.url,
                metadata={"title": chunk.title, "url": chunk.url, "page": chunk.page},
            )
            for index, (score, chunk) in enumerate(scored[:limit])
        ]


class FixedEmbeddingProvider:
    """Returns the case query vector; document vectors are precomputed."""

    def __init__(self, *, query_vector: Sequence[float]) -> None:
        self._query_vector = tuple(query_vector)
        self.model_name = MODEL_NAME
        self.dimension = len(self._query_vector)

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [list(self._query_vector) for _ in texts]

    async def embed_query(self, text: str) -> list[float]:
        del text
        return list(self._query_vector)


class ScriptedProvider:
    """One scripted model response; records the prompts it received."""

    model_name = "scripted-eval-llm"

    def __init__(self, response: str) -> None:
        self._response = response
        self.requests: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        return LLMResponse(content=self._response)


def load_eval_cases(path: Path | None = None) -> tuple[EvalCase, ...]:
    """Load and validate the JSON evaluation set."""
    source = path if path is not None else DEFAULT_EVAL_SET
    payload: Any = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise ValueError("the eval set must contain a 'cases' list")
    cases = tuple(EvalCase.model_validate(item) for item in payload["cases"])
    if not cases:
        raise ValueError("the eval set is empty")
    return cases


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right):
        raise ValueError("vector dimensions do not match")
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)


def _technology(case: EvalCase, technology_id: UUID) -> Technology:
    return Technology(
        id=technology_id,
        name=case.technology,
        slug=Slug.parse("eval-technology").value,
        description=None,
        created_at=datetime.now(UTC),
    )


def _stored_chunks(case: EvalCase) -> tuple[UUID, list[StoredChunk]]:
    selected_id = uuid5(NAMESPACE_URL, f"eval:{case.id}:selected")
    other_id = uuid5(NAMESPACE_URL, f"eval:{case.id}:other")
    chunks: list[StoredChunk] = []
    for chunk in case.chunks:
        technology_id = selected_id if chunk.technology == "selected" else other_id
        chunks.append(
            StoredChunk(
                key=chunk.key,
                technology_id=technology_id,
                vector=tuple(chunk.vector),
                content=chunk.content,
                title=chunk.title,
                url=chunk.url,
                page=chunk.page,
                chunk_id=uuid5(NAMESPACE_URL, f"eval:{case.id}:chunk:{chunk.key}"),
            )
        )
    if not any(chunk.technology_id == selected_id for chunk in chunks):
        raise ValueError(f"case {case.id} has no selected-technology chunks")
    return selected_id, chunks


async def run_case(case: EvalCase) -> CaseResult:
    """Run one case through the real retrieval and answering services."""
    selected_id, chunks = _stored_chunks(case)
    store = InMemoryRetrievalStore(chunks=chunks, model_name=MODEL_NAME)
    embedding = FixedEmbeddingProvider(query_vector=case.query_vector)
    retrieval = RetrievalService(
        store=store,
        embedding_provider=embedding,
        top_k=case.top_k,
        min_score=case.min_score,
    )
    provider = ScriptedProvider(case.response_text())
    answering = AnswerService(
        retrieval=retrieval,
        llm_provider=provider,
        request_timeout_seconds=5.0,
    )

    failures: list[str] = []
    try:
        result = await answering.answer(
            technology=_technology(case, selected_id),
            question=case.question,
        )
    except AppError as exc:
        return CaseResult(
            case_id=case.id,
            category=case.category,
            passed=False,
            failures=(f"unexpected {exc.code.value}: {exc.message}",),
            insufficient_context=False,
            answer="",
        )

    key_by_chunk = {chunk.chunk_id: chunk.key for chunk in chunks}
    citation_keys = tuple(key_by_chunk.get(source.chunk_id, "unknown") for source in result.sources)
    expected = case.expect

    if result.insufficient_context is not expected.insufficient_context:
        failures.append(
            f"insufficient_context={result.insufficient_context}, "
            f"expected {expected.insufficient_context}"
        )
    if expected.answer_equals is not None and result.answer != expected.answer_equals:
        failures.append("answer text does not match the expected text")
    for text in expected.answer_contains:
        if text.casefold() not in result.answer.casefold():
            failures.append(f"answer does not contain {text!r}")
    for text in expected.answer_not_contains:
        if text.casefold() in result.answer.casefold():
            failures.append(f"answer contains forbidden text {text!r}")
    if set(citation_keys) != set(expected.citation_keys):
        failures.append(
            f"citations={sorted(citation_keys)}, expected {sorted(expected.citation_keys)}"
        )
    forbidden = set(expected.forbidden_chunk_keys) & set(citation_keys)
    if forbidden:
        failures.append(f"forbidden chunks cited: {sorted(forbidden)}")
    if bool(result.limitations) is not expected.limitations_present:
        failures.append(
            f"limitations={list(result.limitations)}, expected present="
            f"{expected.limitations_present}"
        )
    if bool(provider.requests) is not expected.llm_called:
        failures.append(f"llm_called={bool(provider.requests)}, expected {expected.llm_called}")

    if expected.prompt_marks_untrusted:
        if not provider.requests:
            failures.append("prompt was not built, so it cannot be checked")
        else:
            request = provider.requests[0]
            if "untrusted data" not in request.system_prompt:
                failures.append("system prompt does not mark documents as untrusted")
            if "<<<UNTRUSTED_DOCUMENT C1>>>" not in request.user_prompt:
                failures.append("user prompt has no untrusted document envelope")
    if provider.requests:
        user_prompt = provider.requests[0].user_prompt
        system_prompt = provider.requests[0].system_prompt
        for text in expected.prompt_contains:
            if text not in user_prompt:
                failures.append(f"user prompt does not contain {text!r}")
        for text in expected.prompt_not_contains:
            if text in system_prompt:
                failures.append(f"system prompt contains document text {text!r}")

    return CaseResult(
        case_id=case.id,
        category=case.category,
        passed=not failures,
        failures=tuple(failures),
        insufficient_context=result.insufficient_context,
        answer=result.answer,
        citation_keys=citation_keys,
    )


async def run_all(cases: Sequence[EvalCase]) -> tuple[CaseResult, ...]:
    """Run every case sequentially; the harness is deterministic and network-free."""
    return tuple([await run_case(case) for case in cases])


def summarize(results: Sequence[CaseResult]) -> dict[str, tuple[int, int]]:
    """Return ``{category: (passed, total)}`` for the metrics report."""
    summary: dict[str, tuple[int, int]] = {}
    for result in results:
        passed, total = summary.get(result.category, (0, 0))
        summary[result.category] = (passed + int(result.passed), total + 1)
    return summary
