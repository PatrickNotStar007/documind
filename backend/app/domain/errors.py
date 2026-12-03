"""Error vocabulary shared by all layers.

Codes mirror SPEC section 11. The domain never decides HTTP status codes: the API
layer owns that mapping (see ``app.api.errors``).
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class ErrorCode(StrEnum):
    """Stable machine-readable error codes (SPEC section 11)."""

    INVALID_INPUT = "INVALID_INPUT"
    UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    URL_NOT_ALLOWED = "URL_NOT_ALLOWED"
    SOURCE_FETCH_FAILED = "SOURCE_FETCH_FAILED"
    DOCUMENT_PARSE_FAILED = "DOCUMENT_PARSE_FAILED"
    INDEXING_FAILED = "INDEXING_FAILED"
    NO_INDEXED_DOCUMENTS = "NO_INDEXED_DOCUMENTS"
    INSUFFICIENT_CONTEXT = "INSUFFICIENT_CONTEXT"
    LLM_PROVIDER_ERROR = "LLM_PROVIDER_ERROR"
    EMBEDDING_PROVIDER_ERROR = "EMBEDDING_PROVIDER_ERROR"
    DATABASE_ERROR = "DATABASE_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


_DEFAULT_MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.INVALID_INPUT: "The request is invalid.",
    ErrorCode.UNSUPPORTED_FILE_TYPE: "The file type is not supported.",
    ErrorCode.FILE_TOO_LARGE: "The uploaded file is too large.",
    ErrorCode.URL_NOT_ALLOWED: "This URL is not allowed.",
    ErrorCode.SOURCE_FETCH_FAILED: "The source could not be downloaded.",
    ErrorCode.DOCUMENT_PARSE_FAILED: "The document could not be parsed.",
    ErrorCode.INDEXING_FAILED: "Indexing failed.",
    ErrorCode.NO_INDEXED_DOCUMENTS: "No indexed documentation for this technology.",
    ErrorCode.INSUFFICIENT_CONTEXT: "Not enough information in the selected documentation.",
    ErrorCode.LLM_PROVIDER_ERROR: "The language model provider failed.",
    ErrorCode.EMBEDDING_PROVIDER_ERROR: "The embedding provider failed.",
    ErrorCode.DATABASE_ERROR: "The database is unavailable.",
    ErrorCode.INTERNAL_ERROR: "An unexpected error occurred.",
}

DEFAULT_MESSAGES: Final[Mapping[ErrorCode, str]] = MappingProxyType(_DEFAULT_MESSAGES)


class AppError(Exception):
    """Expected, user-safe application error.

    ``message`` is shown to the client, so it must never contain stack traces,
    secrets or raw provider payloads.
    """

    def __init__(self, code: ErrorCode, message: str | None = None) -> None:
        self.code = code
        self.message = DEFAULT_MESSAGES[code] if message is None else message
        super().__init__(self.message)


class DatabaseUnavailableError(AppError):
    """The database did not answer a probe query."""

    def __init__(self) -> None:
        super().__init__(ErrorCode.DATABASE_ERROR)
