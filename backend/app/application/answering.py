"""Grounded answering use case (SPEC FR-06..FR-09, sections 7.4/7.5).

Pipeline: validate the question -> retrieval (technology-scoped) -> sufficiency gate ->
grounded prompt -> one model call (plus one retry on invalid JSON) -> citation
validation -> response.

The service never writes to the database: questions and answers live only in this
request (FR-11). Logs carry counts, duration and error codes, never prompt texts.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping
from uuid import UUID

from app.application.citations import build_sources, resolve_citations
from app.application.prompting import (
    ModelAnswer,
    build_grounded_prompt,
    leaks_system_prompt,
    parse_model_answer,
)
from app.domain.answering import (
    PARTIAL_ANSWER_LIMITATION,
    QUESTION_MAX_LENGTH,
    AnswerResult,
)
from app.domain.entities import Technology
from app.domain.errors import AppError, ErrorCode
from app.domain.llm import LLMProvider, LLMRequest, LLMResponse
from app.domain.retrieval import RetrievalSearcher, RetrievedChunk

logger = logging.getLogger(__name__)

# One retry is allowed when the model returns text that is not valid JSON for the
# schema; provider failures are not retried (phase 5, step 4).
_MAX_ATTEMPTS = 2

_PROVIDER_FAILURE_MESSAGE = "The language model provider failed."
_PROVIDER_TIMEOUT_MESSAGE = "The language model provider did not respond in time."
_INVALID_OUTPUT_MESSAGE = "The language model returned an invalid response."


class AnswerService:
    """Turn a question into a grounded answer with verified citations."""

    def __init__(
        self,
        *,
        retrieval: RetrievalSearcher,
        llm_provider: LLMProvider,
        request_timeout_seconds: float,
    ) -> None:
        if request_timeout_seconds <= 0:
            raise ValueError("request_timeout_seconds must be positive")
        self._retrieval = retrieval
        self._llm_provider = llm_provider
        self._request_timeout_seconds = request_timeout_seconds

    async def answer(self, *, technology: Technology, question: str) -> AnswerResult:
        """Answer one independent question about ``technology``."""
        started = time.perf_counter()
        cleaned = self._validate_question(question)

        retrieval_result = await self._retrieval.search(technology.id, cleaned)
        if retrieval_result.is_empty:
            # No chunk passed the configured threshold: refuse before the model is
            # called, so it cannot answer from general knowledge (FR-08).
            logger.info(
                "Answer skipped: technology=%s reason=no_context duration_ms=%s",
                technology.id,
                self._elapsed_ms(started),
            )
            return AnswerResult.insufficient()

        prompt = build_grounded_prompt(
            technology_name=technology.name,
            question=cleaned,
            chunks=retrieval_result.chunks,
        )
        draft = await self._generate(technology_id=technology.id, request=prompt.request)
        result = self._assemble(
            draft=draft,
            aliases=prompt.aliases,
            technology_id=technology.id,
        )
        logger.info(
            "Answer completed: technology=%s chunks=%s citations=%s insufficient=%s "
            "duration_ms=%s",
            technology.id,
            len(retrieval_result),
            len(result.sources),
            result.insufficient_context,
            self._elapsed_ms(started),
        )
        return result

    async def _generate(self, *, technology_id: UUID, request: LLMRequest) -> ModelAnswer:
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            response = await self._call_provider(technology_id=technology_id, request=request)
            try:
                return parse_model_answer(response.content)
            except ValueError:
                # Never log the raw model output: it may contain prompt text.
                logger.warning(
                    "LLM returned invalid structured output: technology=%s provider=%s "
                    "attempt=%s",
                    technology_id,
                    self._llm_provider.model_name,
                    attempt,
                )
        raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _INVALID_OUTPUT_MESSAGE)

    async def _call_provider(
        self,
        *,
        technology_id: UUID,
        request: LLMRequest,
    ) -> LLMResponse:
        try:
            async with asyncio.timeout(self._request_timeout_seconds):
                return await self._llm_provider.generate(request)
        except AppError as exc:
            # Adapters construct safe, user-facing LLM messages (for example a
            # rejected key or rate limit). Other provider AppErrors are remapped so the
            # client only sees the stable LLM_PROVIDER_ERROR category.
            if exc.code is ErrorCode.LLM_PROVIDER_ERROR:
                raise
            logger.error(
                "LLM provider raised %s: technology=%s provider=%s",
                exc.code.value,
                technology_id,
                self._llm_provider.model_name,
            )
            raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _PROVIDER_FAILURE_MESSAGE) from exc
        except TimeoutError as exc:
            logger.error(
                "LLM provider timed out: technology=%s provider=%s",
                technology_id,
                self._llm_provider.model_name,
            )
            raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _PROVIDER_TIMEOUT_MESSAGE) from exc
        except Exception as exc:
            # Provider payloads may contain prompts or secrets; log only the type.
            logger.error(
                "LLM provider call failed: technology=%s provider=%s error=%s",
                technology_id,
                self._llm_provider.model_name,
                type(exc).__name__,
            )
            raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _PROVIDER_FAILURE_MESSAGE) from exc

    def _assemble(
        self,
        *,
        draft: ModelAnswer,
        aliases: Mapping[str, RetrievedChunk],
        technology_id: UUID,
    ) -> AnswerResult:
        answer = draft.answer.strip()
        if not answer:
            # The score gate passed, but the model found nothing it could confirm.
            logger.info(
                "Answer is insufficient: technology=%s reason=model_no_answer",
                technology_id,
            )
            return AnswerResult.insufficient()
        if leaks_system_prompt(answer):
            # A document or a vulnerable model tried to echo system-only text.
            logger.warning(
                "Answer rejected: possible system prompt disclosure: technology=%s",
                technology_id,
            )
            return AnswerResult.insufficient()

        # The model may only cite aliases that belong to this retrieval result.
        # Anything else (including chunk ids and URLs) is dropped.
        cited = resolve_citations(aliases=aliases, citations=draft.citations)
        if not cited:
            logger.warning(
                "Answer rejected: no valid citations: technology=%s provider=%s reported=%s",
                technology_id,
                self._llm_provider.model_name,
                len(draft.citations),
            )
            return AnswerResult.insufficient()

        sources = build_sources(cited)
        if draft.sufficient:
            return AnswerResult(
                answer=answer,
                insufficient_context=False,
                limitations=(),
                sources=sources,
            )

        limitations = tuple(part.strip() for part in draft.unsupported_parts if part.strip())
        if not limitations:
            limitations = (PARTIAL_ANSWER_LIMITATION,)
        return AnswerResult(
            answer=answer,
            insufficient_context=False,
            limitations=limitations,
            sources=sources,
        )

    @staticmethod
    def _validate_question(question: str) -> str:
        cleaned = question.strip()
        if not cleaned:
            raise AppError(ErrorCode.INVALID_INPUT, "The question must not be empty.")
        if len(cleaned) > QUESTION_MAX_LENGTH:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                f"The question must be at most {QUESTION_MAX_LENGTH} characters long.",
            )
        return cleaned

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return int((time.perf_counter() - started) * 1000)
