"""Unified API error handling.

Every failure leaves the API as ``{"error": {"code": ..., "message": ...}}``.
Stack traces, driver payloads and provider details stay in server logs.

Handlers are synchronous on purpose: they only log and build a JSON response, and
Starlette accepts sync handlers without wrapping them in the event loop.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Final

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from app.api.schemas import ErrorBody, ErrorResponse
from app.domain.errors import DEFAULT_MESSAGES, AppError, ErrorCode

logger = logging.getLogger(__name__)

HTTP_STATUS_BY_CODE: Final[Mapping[ErrorCode, int]] = {
    ErrorCode.INVALID_INPUT: 400,
    ErrorCode.UNSUPPORTED_FILE_TYPE: 415,
    ErrorCode.FILE_TOO_LARGE: 413,
    ErrorCode.URL_NOT_ALLOWED: 400,
    ErrorCode.SOURCE_FETCH_FAILED: 502,
    ErrorCode.DOCUMENT_PARSE_FAILED: 422,
    ErrorCode.INDEXING_FAILED: 500,
    ErrorCode.NO_INDEXED_DOCUMENTS: 409,
    # Insufficient context is normally a regular 200 response carrying
    # ``insufficient_context: true``; this status only covers a request that cannot be
    # processed at all (see docs/decisions.md).
    ErrorCode.INSUFFICIENT_CONTEXT: 422,
    ErrorCode.LLM_PROVIDER_ERROR: 502,
    ErrorCode.EMBEDDING_PROVIDER_ERROR: 502,
    ErrorCode.DATABASE_ERROR: 503,
    ErrorCode.INTERNAL_ERROR: 500,
}

# The SPEC error catalogue has no NOT_FOUND / METHOD_NOT_ALLOWED codes, so generic
# client errors map onto INVALID_INPUT instead of inventing new codes.
_CODE_BY_HTTP_STATUS: Final[Mapping[int, ErrorCode]] = {
    400: ErrorCode.INVALID_INPUT,
    401: ErrorCode.INVALID_INPUT,
    403: ErrorCode.INVALID_INPUT,
    404: ErrorCode.INVALID_INPUT,
    405: ErrorCode.INVALID_INPUT,
    409: ErrorCode.INVALID_INPUT,
    413: ErrorCode.FILE_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_FILE_TYPE,
    422: ErrorCode.INVALID_INPUT,
    # The SPEC catalogue has no RATE_LIMITED code; keep the catalogue stable and use
    # a dedicated safe message for 429 (see phase 7 rate limits).
    429: ErrorCode.INVALID_INPUT,
}

_MESSAGE_BY_HTTP_STATUS: Final[Mapping[int, str]] = {
    400: "The request is invalid.",
    401: "Authentication is required.",
    403: "The action is not allowed.",
    404: "The requested resource was not found.",
    405: "The HTTP method is not allowed for this route.",
    409: "The request conflicts with the current state.",
    413: "The uploaded file is too large.",
    415: "The file type is not supported.",
    422: "The request could not be processed.",
    429: "Too many requests. Wait a moment and try again.",
}


def build_error_response(*, code: ErrorCode, message: str, status_code: int) -> JSONResponse:
    """Build a JSON error response in the shared envelope."""
    payload = ErrorResponse(error=ErrorBody(code=code.value, message=message))
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


def _internal_error_response() -> JSONResponse:
    return build_error_response(
        code=ErrorCode.INTERNAL_ERROR,
        message=DEFAULT_MESSAGES[ErrorCode.INTERNAL_ERROR],
        status_code=500,
    )


def describe_validation_errors(errors: Sequence[object], *, limit: int = 5) -> list[str]:
    """Summarise validation errors without echoing user input values back."""
    described: list[str] = []
    for error in errors[:limit]:
        if not isinstance(error, Mapping):
            continue
        location = error.get("loc")
        path = ""
        if isinstance(location, list | tuple):
            path = ".".join(str(part) for part in location)
        detail = str(error.get("msg", "invalid value"))
        described.append(f"{path}: {detail}" if path else detail)
    return described


def handle_app_error(_request: Request, exc: Exception) -> JSONResponse:
    """Render an expected application error."""
    if not isinstance(exc, AppError):
        return _internal_error_response()

    status_code = HTTP_STATUS_BY_CODE[exc.code]
    if status_code >= 500:
        logger.error("Application error: code=%s status=%s", exc.code.value, status_code)
    else:
        logger.info("Application error: code=%s status=%s", exc.code.value, status_code)
    return build_error_response(code=exc.code, message=exc.message, status_code=status_code)


def handle_request_validation_error(_request: Request, exc: Exception) -> JSONResponse:
    """Render request validation failures as INVALID_INPUT."""
    errors: Sequence[object] = exc.errors() if isinstance(exc, RequestValidationError) else []
    described = describe_validation_errors(errors)
    message = _MESSAGE_BY_HTTP_STATUS[400]
    if described:
        message = f"{message} {'; '.join(described)}"
    return build_error_response(code=ErrorCode.INVALID_INPUT, message=message, status_code=400)


def handle_http_exception(_request: Request, exc: Exception) -> JSONResponse:
    """Render framework HTTP errors (404, 405, ...) in the shared envelope."""
    status_code = exc.status_code if isinstance(exc, StarletteHTTPException) else 500
    if status_code >= 500:
        logger.error("HTTP error while handling request: status=%s", status_code)
        return _internal_error_response()

    code = _CODE_BY_HTTP_STATUS.get(status_code, ErrorCode.INVALID_INPUT)
    message = _MESSAGE_BY_HTTP_STATUS.get(status_code, "The request failed.")
    return build_error_response(code=code, message=message, status_code=status_code)


def handle_database_error(_request: Request, exc: Exception) -> JSONResponse:
    """Render any uncaught database failure as DATABASE_ERROR / 503.

    Driver payloads may contain connection strings, so only the exception type is
    logged and the client receives the shared safe message.
    """
    logger.error("Database error: %s", type(exc).__name__)
    return build_error_response(
        code=ErrorCode.DATABASE_ERROR,
        message=DEFAULT_MESSAGES[ErrorCode.DATABASE_ERROR],
        status_code=HTTP_STATUS_BY_CODE[ErrorCode.DATABASE_ERROR],
    )


def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    """Log the failure server-side and return a safe INTERNAL_ERROR response."""
    logger.exception("Unhandled error", exc_info=exc)
    return _internal_error_response()


def register_exception_handlers(app: FastAPI) -> None:
    """Attach every handler so no route can leak a non-standard error body."""
    app.add_exception_handler(AppError, handle_app_error)
    app.add_exception_handler(RequestValidationError, handle_request_validation_error)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(SQLAlchemyError, handle_database_error)
    # asyncpg can raise a bare ConnectionRefusedError before SQLAlchemy wraps it
    # (the same case database.verify_vector_dimension already handles).
    app.add_exception_handler(ConnectionError, handle_database_error)
    app.add_exception_handler(Exception, handle_unexpected_error)
