"""LLM provider adapters.

DeepSeek is the selected MVP provider. Its API is OpenAI-compatible, so the adapter
speaks plain HTTP through ``httpx`` and no vendor SDK is imported into the application
layer. The response is requested as a JSON object; the application still validates the
returned text and retries once on invalid output.

``FakeLLMProvider`` stays available for offline tests and local wiring.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.domain.errors import AppError, ErrorCode
from app.domain.llm import LLMProvider, LLMRequest, LLMResponse
from app.infrastructure.config import Settings

logger = logging.getLogger(__name__)

_FAKE_PROVIDER = "fake"
_DEEPSEEK_PROVIDER = "deepseek"

_DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
_DEFAULT_DEEPSEEK_MODEL = "deepseek-flash"
_DEFAULT_MAX_OUTPUT_TOKENS = 800
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

_DEEPSEEK_TIMEOUT_MESSAGE = "The language model provider did not respond in time."
_DEEPSEEK_UNREACHABLE_MESSAGE = "The language model provider is unreachable."
_DEEPSEEK_INVALID_RESPONSE_MESSAGE = "The language model provider returned an invalid response."
_DEEPSEEK_BAD_REQUEST_MESSAGE = "The language model provider rejected the request."
_DEEPSEEK_AUTH_MESSAGE = "The language model provider rejected the API key."
_DEEPSEEK_BALANCE_MESSAGE = "The language model provider account has insufficient balance."
_DEEPSEEK_RATE_LIMIT_MESSAGE = "The language model provider is rate-limited. Try again later."
_DEEPSEEK_UNAVAILABLE_MESSAGE = "The language model provider is temporarily unavailable."
_DEEPSEEK_GENERIC_MESSAGE = "The language model provider returned an error."
_DEEPSEEK_MISSING_KEY_MESSAGE = "DEEPSEEK_API_KEY is not configured."
_DEEPSEEK_INVALID_BASE_URL_MESSAGE = "DEEPSEEK_BASE_URL must be an absolute http(s) URL."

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


class DeepSeekLLMProvider:
    """DeepSeek chat-completions adapter over the OpenAI-compatible API.

    ``response_format`` is set to JSON object mode as DeepSeek documents. The model is
    asked for a JSON shape in the prompt, but the backend never trusts that: the service
    validates the object and checks every citation alias.
    """

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = _DEFAULT_DEEPSEEK_BASE_URL,
        model: str = _DEFAULT_DEEPSEEK_MODEL,
        temperature: float = 0.0,
        max_output_tokens: int = _DEFAULT_MAX_OUTPUT_TOKENS,
        request_timeout_seconds: float = 60.0,
        max_retries: int = 0,
        retry_backoff_seconds: float = 0.5,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("api_key must not be empty")
        if not 0.0 <= temperature <= 2.0:
            raise ValueError("temperature must be between 0 and 2")
        if max_output_tokens < 1:
            raise ValueError("max_output_tokens must be positive")
        if request_timeout_seconds <= 0:
            raise ValueError("request_timeout_seconds must be positive")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        if retry_backoff_seconds < 0:
            raise ValueError("retry_backoff_seconds must not be negative")

        self._api_key = api_key.strip()
        self._endpoint = _deepseek_chat_endpoint(base_url)
        self._model = model.strip() or _DEFAULT_DEEPSEEK_MODEL
        self._temperature = temperature
        self._max_output_tokens = max_output_tokens
        self._request_timeout_seconds = request_timeout_seconds
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds
        # Injectable for tests; production creates a short-lived client per request so
        # the provider has no lifecycle to manage in the application lifespan.
        self._client = client

    @property
    def model_name(self) -> str:
        return f"deepseek:{self._model}"

    async def generate(self, request: LLMRequest) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "temperature": self._temperature,
            "max_tokens": self._max_output_tokens,
            "response_format": {"type": "json_object"},
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        attempts = self._max_retries + 1
        for attempt in range(1, attempts + 1):
            try:
                response = await self._post(payload=payload, headers=headers)
            except httpx.TimeoutException as exc:
                if attempt < attempts:
                    await self._wait_before_retry(attempt)
                    continue
                logger.warning("DeepSeek request timed out: model=%s", self._model)
                raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _DEEPSEEK_TIMEOUT_MESSAGE) from exc
            except httpx.HTTPError as exc:
                if attempt < attempts:
                    await self._wait_before_retry(attempt)
                    continue
                logger.warning(
                    "DeepSeek request failed: model=%s error=%s",
                    self._model,
                    type(exc).__name__,
                )
                raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _DEEPSEEK_UNREACHABLE_MESSAGE) from exc

            if response.status_code >= 400:
                # Never log or return the response body: it may echo the prompt.
                if response.status_code in _RETRYABLE_STATUS_CODES and attempt < attempts:
                    logger.warning(
                        "DeepSeek API error, retrying: model=%s status=%s attempt=%s/%s",
                        self._model,
                        response.status_code,
                        attempt,
                        attempts,
                    )
                    await self._wait_before_retry(attempt)
                    continue
                logger.warning(
                    "DeepSeek API error: model=%s status=%s",
                    self._model,
                    response.status_code,
                )
                raise AppError(
                    ErrorCode.LLM_PROVIDER_ERROR,
                    _deepseek_message_for_status(response.status_code),
                )

            return LLMResponse(content=self._parse_content(response))

        # The loop always returns or raises; this keeps type checkers satisfied.
        raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _DEEPSEEK_GENERIC_MESSAGE)

    async def _wait_before_retry(self, attempt: int) -> None:
        if self._retry_backoff_seconds <= 0:
            return
        delay = self._retry_backoff_seconds * (2 ** (attempt - 1))
        await asyncio.sleep(delay)

    async def _post(
        self,
        *,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> httpx.Response:
        if self._client is not None:
            return await self._client.post(self._endpoint, headers=headers, json=payload)
        async with httpx.AsyncClient(timeout=self._request_timeout_seconds) as client:
            return await client.post(self._endpoint, headers=headers, json=payload)

    def _parse_content(self, response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError as exc:
            logger.warning("DeepSeek returned non-JSON content: model=%s", self._model)
            raise AppError(
                ErrorCode.LLM_PROVIDER_ERROR,
                _DEEPSEEK_INVALID_RESPONSE_MESSAGE,
            ) from exc

        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            logger.warning("DeepSeek returned an unexpected payload: model=%s", self._model)
            raise AppError(
                ErrorCode.LLM_PROVIDER_ERROR,
                _DEEPSEEK_INVALID_RESPONSE_MESSAGE,
            ) from exc

        if not isinstance(content, str):
            logger.warning("DeepSeek returned no text content: model=%s", self._model)
            raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _DEEPSEEK_INVALID_RESPONSE_MESSAGE)
        # Empty or whitespace-only content is possible in JSON mode (DeepSeek may
        # replace unrecognised output with spaces). The service retries once; do not
        # raise here so that retry policy stays in one place.
        return content


def _deepseek_chat_endpoint(base_url: str) -> str:
    """Validate the configured base URL and append the chat completions path."""
    cleaned = base_url.strip()
    try:
        parts = urlsplit(cleaned)
        hostname = parts.hostname
        username = parts.username
        password = parts.password
    except ValueError as exc:
        raise AppError(
            ErrorCode.LLM_PROVIDER_ERROR,
            _DEEPSEEK_INVALID_BASE_URL_MESSAGE,
        ) from exc

    if parts.scheme.lower() not in {"http", "https"} or not hostname:
        raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _DEEPSEEK_INVALID_BASE_URL_MESSAGE)
    if username is not None or password is not None:
        raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _DEEPSEEK_INVALID_BASE_URL_MESSAGE)

    path = parts.path.rstrip("/") + "/chat/completions"
    return urlunsplit((parts.scheme.lower(), parts.netloc, path, "", ""))


def _deepseek_message_for_status(status_code: int) -> str:
    if status_code == 401:
        return _DEEPSEEK_AUTH_MESSAGE
    if status_code == 402:
        return _DEEPSEEK_BALANCE_MESSAGE
    if status_code == 408:
        return _DEEPSEEK_TIMEOUT_MESSAGE
    if status_code == 429:
        return _DEEPSEEK_RATE_LIMIT_MESSAGE
    if status_code in {500, 502, 503, 504}:
        return _DEEPSEEK_UNAVAILABLE_MESSAGE
    if status_code in {400, 413, 422}:
        return _DEEPSEEK_BAD_REQUEST_MESSAGE
    return _DEEPSEEK_GENERIC_MESSAGE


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

    ``fake`` remains available for tests and offline development. ``deepseek`` is the
    real MVP provider and requires ``DEEPSEEK_API_KEY``. No application, retrieval or UI
    code changes when the provider changes (FR-10).
    """
    provider = settings.llm_provider.strip().casefold()
    if provider == _FAKE_PROVIDER:
        return FakeLLMProvider()

    if provider == _DEEPSEEK_PROVIDER:
        api_key = (
            settings.deepseek_api_key.get_secret_value()
            if settings.deepseek_api_key is not None
            else ""
        ).strip()
        if not api_key:
            raise AppError(ErrorCode.LLM_PROVIDER_ERROR, _DEEPSEEK_MISSING_KEY_MESSAGE)
        return DeepSeekLLMProvider(
            api_key=api_key,
            base_url=settings.deepseek_base_url,
            model=settings.deepseek_model,
            temperature=settings.llm_temperature,
            max_output_tokens=settings.llm_max_output_tokens,
            request_timeout_seconds=settings.llm_request_timeout_seconds,
            max_retries=settings.llm_max_retries,
            retry_backoff_seconds=settings.llm_retry_backoff_seconds,
        )

    raise AppError(
        ErrorCode.LLM_PROVIDER_ERROR,
        "The configured LLM provider is not available.",
    )
