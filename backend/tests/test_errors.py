"""Error handling: every failure uses the shared envelope."""

from __future__ import annotations

import json
from typing import Any

from fastapi.exceptions import RequestValidationError
from httpx import AsyncClient
from starlette.requests import Request

from app.api.errors import handle_request_validation_error


def _request() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/", "headers": []})


async def test_unknown_route_uses_error_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    body: dict[str, Any] = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == "INVALID_INPUT"
    assert isinstance(body["error"]["message"], str)


async def test_validation_errors_use_error_envelope() -> None:
    error = {"type": "missing", "loc": ("body", "question"), "msg": "Field required"}
    exc = RequestValidationError([error])

    response = handle_request_validation_error(_request(), exc)

    assert response.status_code == 400
    body: dict[str, Any] = json.loads(response.body)
    assert body["error"]["code"] == "INVALID_INPUT"
    assert "body.question" in body["error"]["message"]
    assert "Field required" in body["error"]["message"]
