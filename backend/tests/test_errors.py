"""Error handling: every failure uses the shared envelope."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.exceptions import RequestValidationError
from httpx import AsyncClient
from sqlalchemy.exc import OperationalError
from starlette.requests import Request

from app.api.errors import handle_database_error, handle_request_validation_error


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


def test_database_errors_become_database_error_envelope() -> None:
    failure = OperationalError("SELECT 1", {}, RuntimeError("connection refused"))

    response = handle_database_error(_request(), failure)

    assert response.status_code == 503
    body: dict[str, Any] = json.loads(response.body)
    assert body["error"]["code"] == "DATABASE_ERROR"
    assert body["error"]["message"] == "The database is unavailable."


async def test_catalog_reports_database_failure_as_database_error(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail(*_args: object, **_kwargs: object) -> None:
        raise OperationalError("SELECT 1", {}, RuntimeError("connection refused"))

    monkeypatch.setattr("app.api.v1.routes.technologies.list_technologies", fail)

    response = await client.get("/api/v1/technologies")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "DATABASE_ERROR"
