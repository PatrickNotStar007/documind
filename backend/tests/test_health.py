"""Health endpoint behaviour: success path, database failure, error envelope."""

from __future__ import annotations

import os
from typing import Any, cast

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.health import check_database
from app.domain.errors import DatabaseUnavailableError
from app.infrastructure.database import verify_vector_dimension


@pytest.mark.integration
async def test_health_confirms_database_connectivity(client: AsyncClient) -> None:
    """Acceptance criterion: health reports OK and confirms the DB connection."""
    response = await client.get("/api/v1/health")

    if response.status_code == 503:
        message = "PostgreSQL is not reachable; set TEST_DATABASE_URL or start the db service."
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "version": "0.1.0"}


async def test_health_returns_database_error_envelope(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing database probe becomes a 503 with the shared error envelope."""

    async def fail_probe(*_args: object, **_kwargs: object) -> None:
        raise DatabaseUnavailableError

    monkeypatch.setattr("app.api.v1.routes.health.check_database", fail_probe)

    response = await client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "DATABASE_ERROR", "message": "The database is unavailable."}
    }


async def test_check_database_maps_driver_errors() -> None:
    """Driver failures are normalised into the domain error, not leaked."""

    class FailingSession:
        async def execute(self, *_args: object, **_kwargs: object) -> None:
            raise OperationalError("SELECT 1", {}, RuntimeError("connection refused"))

    with pytest.raises(DatabaseUnavailableError):
        await check_database(cast(AsyncSession, FailingSession()), timeout_seconds=1.0)


async def test_vector_dimension_check_degrades_when_database_is_unreachable() -> None:
    """CI unit tests run without PostgreSQL; startup must not fail on connect errors."""

    class FailingFactory:
        def __call__(self) -> None:
            raise ConnectionRefusedError("database is not running")

    await verify_vector_dimension(cast(Any, FailingFactory()), 384)
