"""Domain value objects for technologies and documentation URLs.

The limits below are implementation choices, not agreed product requirements: they
are documented in ``docs/decisions.md`` and can be changed without touching the
persistence layer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.domain.errors import AppError, ErrorCode

SLUG_MAX_LENGTH = 64
NAME_MAX_LENGTH = 200
DESCRIPTION_MAX_LENGTH = 2000
URL_MAX_LENGTH = 2048

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
_SLUG_RE = re.compile(SLUG_PATTERN)
_ALLOWED_URL_SCHEMES = frozenset({"http", "https"})


@dataclass(frozen=True, slots=True)
class Slug:
    """URL-safe technology identifier: latin letters, digits and single hyphens."""

    value: str

    @classmethod
    def parse(cls, raw: str) -> Slug:
        normalized = raw.strip().lower()
        if not normalized:
            raise AppError(ErrorCode.INVALID_INPUT, "slug must not be empty.")
        if len(normalized) > SLUG_MAX_LENGTH:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                f"slug must be at most {SLUG_MAX_LENGTH} characters long.",
            )
        if _SLUG_RE.fullmatch(normalized) is None:
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "slug may contain only lowercase latin letters, digits and single hyphens.",
            )
        return cls(normalized)


@dataclass(frozen=True, slots=True)
class DocumentationUrl:
    """Absolute http(s) URL of a documentation page.

    The full SSRF guard (DNS and redirect checks) is enforced by the crawler in
    phase 3; phase 2 only rejects malformed and non-http(s) input.
    """

    value: str

    @classmethod
    def parse(cls, raw: str) -> DocumentationUrl:
        stripped = raw.strip()
        if not stripped:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL must not be empty.")
        if len(stripped) > URL_MAX_LENGTH:
            raise AppError(
                ErrorCode.URL_NOT_ALLOWED,
                f"The URL must be at most {URL_MAX_LENGTH} characters long.",
            )
        try:
            parts = urlsplit(stripped)
        except ValueError as exc:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL is malformed.") from exc
        if parts.scheme.lower() not in _ALLOWED_URL_SCHEMES:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "Only http and https URLs are allowed.")
        if not parts.hostname:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL must contain a host name.")
        return cls(stripped)
