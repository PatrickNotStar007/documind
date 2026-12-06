"""ASGI middleware for request-level hardening (phase 7).

The upload endpoint already stops reading a stream when ``UPLOAD_*`` is exceeded, but
Starlette's multipart parser spools the whole request body before route dependencies
run. A declared ``Content-Length`` over the configured cap is therefore rejected before
the application sees it. Transfer-Encoding: chunked requests have no declared length;
their upload limit is still enforced by ``read_limited``.
"""

from __future__ import annotations

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.errors import build_error_response
from app.domain.errors import ErrorCode


class BodySizeLimitMiddleware:
    """Reject requests whose declared body exceeds ``max_bytes``."""

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        self._app = app
        self._max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        raw_length = Headers(scope=scope).get("content-length")
        if raw_length is None:
            await self._app(scope, receive, send)
            return

        try:
            content_length = int(raw_length)
        except ValueError:
            response = build_error_response(
                code=ErrorCode.INVALID_INPUT,
                message="The Content-Length header is invalid.",
                status_code=400,
            )
            await response(scope, receive, send)
            return

        if content_length < 0:
            response = build_error_response(
                code=ErrorCode.INVALID_INPUT,
                message="The Content-Length header is invalid.",
                status_code=400,
            )
            await response(scope, receive, send)
            return

        if content_length > self._max_bytes:
            response = build_error_response(
                code=ErrorCode.FILE_TOO_LARGE,
                message="The request body is too large.",
                status_code=413,
            )
            await response(scope, receive, send)
            return

        await self._app(scope, receive, send)
