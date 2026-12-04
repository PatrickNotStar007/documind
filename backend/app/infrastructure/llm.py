"""LLM provider adapters.

The concrete MVP vendor is not chosen yet (SPEC section 15), so only
``FakeLLMProvider`` is implemented. A real SDK adapter must be added in this module
after the user selects a provider; the application layer then works unchanged because
it depends on the ``LLMProvider`` protocol (FR-10).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any

from app.domain.errors import AppError, ErrorCode
from app.domain.llm import LLMProvider, LLMRequest, LLMResponse
from app.infrastructure.config import Settings

_FAKE_PROVIDER = "fake"

_DOCUMENT_BLOCK_RE = re.compile(
    r"<<<UNTRUSTED_DOCUMENT (?P<alias>C\d+)>>>\n"
    r"(?P<body>.*?)"
    r"\n<<<END UNTRUSTED_DOCUMENT (?P=alias)>>>",
    re.DOTALL,
)
_CONTENT_MARKER = "\ncontent:\n"


class FakeLLMProvider:
    """Deterministic provider for local runs and tests.

    Without a script the provider answers with the first supplied fragment and cites
    ``C1``. That keeps ``POST /api/v1/answers`` demonstrable offline without pretending
    that a fake model understands the question. Tests pass explicit ``responses`` to
    exercise invalid JSON, retries, partial answers and provider failures.
    """

    def __init__(
        self,
        *,
        responses: Sequence[str] | None = None,
        model_name: str = "fake-llm",
    ) -> None:
        self._model_name = model_name
        self._responses = None if responses is None else list(responses)
        self._next_response = 0
        self.requests: list[LLMRequest] = []

    @property
    def model_name(self) -> str:
        return self._model_name

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._responses is None:
            return LLMResponse(content=self._answer_from_prompt(request.user_prompt))

        if self._next_response >= len(self._responses):
            raise AppError(
                ErrorCode.LLM_PROVIDER_ERROR,
                "The fake provider has no scripted response left.",
            )
        content = self._responses[self._next_response]
        self._next_response += 1
        return LLMResponse(content=content)

    def _answer_from_prompt(self, prompt: str) -> str:
        match = _DOCUMENT_BLOCK_RE.search(prompt)
        if match is None:
            return _json_answer(answer="", citations=[], sufficient=False)
        body = match.group("body")
        content = body.split(_CONTENT_MARKER, 1)[1].strip() if _CONTENT_MARKER in body else ""
        if not content:
            return _json_answer(answer="", citations=[], sufficient=False)
        return _json_answer(
            answer=content,
            citations=[match.group("alias")],
            sufficient=True,
        )


def _json_answer(*, answer: str, citations: list[str], sufficient: bool) -> str:
    payload: dict[str, Any] = {
        "answer": answer,
        "citations": citations,
        "sufficient": sufficient,
        "unsupported_parts": [],
    }
    return json.dumps(payload, ensure_ascii=False)


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Build the configured LLM provider or fail with a stable error code.

    Only ``fake`` exists in phase 5. Adding a real adapter means adding a branch here
    plus an SDK dependency; no application, retrieval or UI code changes (FR-10).
    """
    provider = settings.llm_provider.strip().casefold()
    if provider == _FAKE_PROVIDER:
        return FakeLLMProvider()
    raise AppError(
        ErrorCode.LLM_PROVIDER_ERROR,
        "The configured LLM provider is not available.",
    )
