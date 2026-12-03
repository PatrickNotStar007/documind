"""Domain value objects validate technology slugs and documentation URLs."""

from __future__ import annotations

import pytest

from app.domain.errors import AppError, ErrorCode
from app.domain.values import DocumentationUrl, Slug


def test_slug_is_normalized() -> None:
    assert Slug.parse("  Fast-API ").value == "fast-api"


@pytest.mark.parametrize(
    "raw",
    ["", "  ", "-api", "api-", "api--docs", "API docs", "api_docs", "a" * 65],
)
def test_invalid_slug_is_rejected(raw: str) -> None:
    with pytest.raises(AppError) as exc_info:
        Slug.parse(raw)

    assert exc_info.value.code is ErrorCode.INVALID_INPUT


@pytest.mark.parametrize("raw", ["https://docs.example.org/guide", "http://example.org"])
def test_http_urls_are_accepted(raw: str) -> None:
    assert DocumentationUrl.parse(raw).value == raw


@pytest.mark.parametrize(
    "raw",
    ["ftp://example.org", "file:///etc/passwd", "example.org", "", "https://", "https:///path"],
)
def test_unsafe_or_malformed_urls_are_rejected(raw: str) -> None:
    with pytest.raises(AppError) as exc_info:
        DocumentationUrl.parse(raw)

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED
