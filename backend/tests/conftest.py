"""Shared fixtures.

The client fixture enters the real application lifespan (the same path uvicorn uses),
so ``app.state`` wiring is exercised instead of duplicated here.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Any, cast

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.infrastructure.config import Settings
from app.main import create_app

DEFAULT_TEST_DATABASE_URL = "postgresql+asyncpg://documind:documind@localhost:5432/documind_test"


@pytest.fixture
def settings() -> Settings:
    """Settings bound to the test database; explicit values win over environment."""
    return Settings(
        app_version="0.1.0",
        database_url=os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL),
        database_healthcheck_timeout_seconds=5.0,
    )


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    """HTTP client talking to the real ASGI app."""
    application: FastAPI = create_app(settings)

    # ASGITransport does not run lifespan events, so enter the lifespan context
    # explicitly; `lifespan_context` is not part of FastAPI's public type hints.
    router = cast(Any, application.router)
    async with router.lifespan_context(application):
        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
            yield http_client
