"""Request body cap rejects oversized bodies before route parsing (phase 7)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from uuid import uuid4

from fastapi import FastAPI
from httpx import AsyncClient

from app.infrastructure.config import Settings


async def test_declared_oversized_body_is_rejected_with_file_too_large(
    settings: Settings,
    app_client_factory: Callable[
        [Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]
    ],
) -> None:
    limited = settings.model_copy(update={"max_request_body_bytes": 100})

    async with app_client_factory(limited) as (_app, client):
        response = await client.post(
            "/api/v1/answers",
            content=b"x" * 200,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 413
    body = response.json()
    assert body["error"]["code"] == "FILE_TOO_LARGE"
    assert body["error"]["message"] == "The request body is too large."


async def test_body_below_the_cap_reaches_the_route(
    settings: Settings,
    app_client_factory: Callable[
        [Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]
    ],
) -> None:
    limited = settings.model_copy(update={"max_request_body_bytes": 4096})
    payload = {"technology_id": str(uuid4()), "question": "question"}

    async with app_client_factory(limited) as (_app, client):
        response = await client.post("/api/v1/does-not-exist", json=payload)

    # No database is involved: the route is absent, so 404 proves the middleware let
    # the request through without a 413.
    assert response.status_code == 404
