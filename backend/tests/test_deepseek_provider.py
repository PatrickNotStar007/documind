"""DeepSeek adapter: request shape, error mapping and provider selection."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from uuid import uuid4

import httpx
import pytest

from app.application.prompting import build_grounded_prompt
from app.domain.errors import AppError, ErrorCode
from app.domain.llm import LLMRequest
from app.domain.retrieval import RetrievedChunk
from app.infrastructure.config import Settings
from app.infrastructure.llm import DeepSeekLLMProvider, build_llm_provider

_API_KEY = "test-deepseek-key"
_Handler = Callable[[httpx.Request], httpx.Response]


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


def _transport(handler: _Handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


async def test_deepseek_sends_the_expected_chat_completions_request() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer": "ok"}'}}]},
        )

    request = _request()
    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(api_key=_API_KEY, client=client)
        response = await provider.generate(request)

    assert response.content == '{"answer": "ok"}'
    assert provider.model_name == "deepseek:deepseek-flash"
    sent = captured[0]
    assert str(sent.url) == "https://api.deepseek.com/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {_API_KEY}"
    payload = json.loads(sent.content)
    assert payload["model"] == "deepseek-flash"
    assert payload["messages"] == [
        {"role": "system", "content": request.system_prompt},
        {"role": "user", "content": request.user_prompt},
    ]
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["temperature"] == 0.0
    assert payload["max_tokens"] == 800
    assert payload["stream"] is False


async def test_deepseek_uses_the_configured_model_and_base_url() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(
            api_key=_API_KEY,
            base_url="https://api.deepseek.com/v1/",
            model="deepseek-v4-pro",
            client=client,
        )
        await provider.generate(_request())

    assert provider.model_name == "deepseek:deepseek-v4-pro"
    assert str(captured[0].url) == "https://api.deepseek.com/v1/chat/completions"
    assert json.loads(captured[0].content)["model"] == "deepseek-v4-pro"


@pytest.mark.parametrize(
    ("status_code", "expected_message"),
    [
        (400, "The language model provider rejected the request."),
        (401, "The language model provider rejected the API key."),
        (402, "The language model provider account has insufficient balance."),
        (408, "The language model provider did not respond in time."),
        (429, "The language model provider is rate-limited. Try again later."),
        (503, "The language model provider is temporarily unavailable."),
    ],
)
async def test_deepseek_maps_http_errors_to_safe_messages(
    status_code: int,
    expected_message: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": {"message": "vendor-secret"}})

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(api_key=_API_KEY, client=client)
        with pytest.raises(AppError) as exc_info:
            await provider.generate(_request())

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert exc_info.value.message == expected_message
    assert "vendor-secret" not in exc_info.value.message


async def test_deepseek_maps_timeouts_to_a_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(api_key=_API_KEY, client=client)
        with pytest.raises(AppError) as exc_info:
            await provider.generate(_request())

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert exc_info.value.message == "The language model provider did not respond in time."


async def test_deepseek_maps_connection_failures_to_a_provider_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network-secret", request=request)

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(api_key=_API_KEY, client=client)
        with pytest.raises(AppError) as exc_info:
            await provider.generate(_request())

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert exc_info.value.message == "The language model provider is unreachable."
    assert "network-secret" not in exc_info.value.message


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": None}}]}),
        httpx.Response(200, text="not json"),
    ],
)
async def test_deepseek_rejects_malformed_responses(response: httpx.Response) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return response

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(api_key=_API_KEY, client=client)
        with pytest.raises(AppError) as exc_info:
            await provider.generate(_request())

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert exc_info.value.message == "The language model provider returned an invalid response."


async def test_deepseek_returns_blank_content_for_the_service_retry() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]})

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(api_key=_API_KEY, client=client)
        response = await provider.generate(_request())

    assert response.content == "   "


async def test_deepseek_does_not_log_the_api_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": {"message": "vendor-secret"}})

    caplog.set_level(logging.DEBUG)
    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(api_key=_API_KEY, client=client)
        with pytest.raises(AppError):
            await provider.generate(_request())

    assert _API_KEY not in caplog.text
    assert "vendor-secret" not in caplog.text


def test_build_llm_provider_returns_the_deepseek_provider() -> None:
    provider = build_llm_provider(
        Settings(llm_provider="deepseek", deepseek_api_key=_API_KEY),
    )

    assert isinstance(provider, DeepSeekLLMProvider)
    assert provider.model_name == "deepseek:deepseek-flash"


def test_build_llm_provider_requires_a_deepseek_api_key() -> None:
    with pytest.raises(AppError) as exc_info:
        build_llm_provider(
            Settings(llm_provider="deepseek", deepseek_api_key=None),
        )

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert "DEEPSEEK_API_KEY" in exc_info.value.message


def test_build_llm_provider_rejects_an_invalid_deepseek_base_url() -> None:
    with pytest.raises(AppError) as exc_info:
        build_llm_provider(
            Settings(
                llm_provider="deepseek",
                deepseek_api_key=_API_KEY,
                deepseek_base_url="ftp://api.deepseek.com",
            ),
        )

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert "DEEPSEEK_BASE_URL" in exc_info.value.message


def test_deepseek_rejects_a_base_url_with_credentials() -> None:
    with pytest.raises(AppError) as exc_info:
        build_llm_provider(
            Settings(
                llm_provider="deepseek",
                deepseek_api_key=_API_KEY,
                deepseek_base_url="https://user:pass@api.deepseek.com",
            ),
        )

    assert exc_info.value.code is ErrorCode.LLM_PROVIDER_ERROR
    assert "user" not in exc_info.value.message
    assert "pass" not in exc_info.value.message


async def test_transient_provider_failure_is_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        del request
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"error": {"message": "vendor-secret"}})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer": "ok"}'}}]},
        )

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(
            api_key=_API_KEY,
            client=client,
            max_retries=1,
            retry_backoff_seconds=0,
        )
        response = await provider.generate(_request())

    assert response.content == '{"answer": "ok"}'
    assert calls == 2


async def test_authentication_errors_are_not_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        del request
        calls += 1
        return httpx.Response(401, json={"error": {"message": "vendor-secret"}})

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(
            api_key=_API_KEY,
            client=client,
            max_retries=2,
            retry_backoff_seconds=0,
        )
        with pytest.raises(AppError) as exc_info:
            await provider.generate(_request())

    assert calls == 1
    assert exc_info.value.message == "The language model provider rejected the API key."


async def test_retries_are_bounded() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        del request
        calls += 1
        return httpx.Response(503, json={"error": {"message": "vendor-secret"}})

    async with httpx.AsyncClient(transport=_transport(handler)) as client:
        provider = DeepSeekLLMProvider(
            api_key=_API_KEY,
            client=client,
            max_retries=2,
            retry_backoff_seconds=0,
        )
        with pytest.raises(AppError) as exc_info:
            await provider.generate(_request())

    assert calls == 3
    assert exc_info.value.message == "The language model provider is temporarily unavailable."


def test_deepseek_constructor_validates_parameters() -> None:
    with pytest.raises(ValueError):
        DeepSeekLLMProvider(api_key=" ")
    with pytest.raises(ValueError):
        DeepSeekLLMProvider(api_key=_API_KEY, temperature=3.0)
    with pytest.raises(ValueError):
        DeepSeekLLMProvider(api_key=_API_KEY, max_output_tokens=0)
    with pytest.raises(ValueError):
        DeepSeekLLMProvider(api_key=_API_KEY, request_timeout_seconds=0.0)
    with pytest.raises(ValueError):
        DeepSeekLLMProvider(api_key=_API_KEY, max_retries=-1)
    with pytest.raises(ValueError):
        DeepSeekLLMProvider(api_key=_API_KEY, retry_backoff_seconds=-0.1)
