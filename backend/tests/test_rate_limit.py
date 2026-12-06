"""Rate limiting: sliding window semantics and the API-level 429 response."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from uuid import uuid4

from fastapi import FastAPI
from httpx import AsyncClient

from app.api.deps import get_technology_repository
from app.infrastructure.config import Settings
from app.infrastructure.rate_limit import InMemoryRateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_requests_over_the_limit_are_rejected_until_the_window_moves() -> None:
    clock = FakeClock()
    limiter = InMemoryRateLimiter(clock=clock)

    assert limiter.allow(bucket="answers", client="a", limit=2, window_seconds=10)
    assert limiter.allow(bucket="answers", client="a", limit=2, window_seconds=10)
    assert not limiter.allow(bucket="answers", client="a", limit=2, window_seconds=10)

    clock.advance(10.5)
    # The hit at t=0 is outside the window; the hit at t=0 is pruned, so one slot is
    # free again even though the second request still sits inside the window.
    assert limiter.allow(bucket="answers", client="a", limit=2, window_seconds=10)


def test_buckets_and_clients_are_isolated() -> None:
    limiter = InMemoryRateLimiter(clock=FakeClock())

    assert limiter.allow(bucket="answers", client="a", limit=1, window_seconds=10)
    assert not limiter.allow(bucket="answers", client="a", limit=1, window_seconds=10)
    assert limiter.allow(bucket="answers", client="b", limit=1, window_seconds=10)
    assert limiter.allow(bucket="reindex", client="a", limit=1, window_seconds=10)


def test_disabled_or_invalid_limits_reject_every_request() -> None:
    limiter = InMemoryRateLimiter(clock=FakeClock())

    assert not limiter.allow(bucket="answers", client="a", limit=0, window_seconds=10)
    assert not limiter.allow(bucket="answers", client="a", limit=1, window_seconds=0)


async def test_answer_endpoint_returns_429_after_the_configured_limit(
    settings: Settings,
    app_client_factory: Callable[
        [Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]
    ],
) -> None:
    limited = settings.model_copy(
        update={
            "rate_limit_enabled": True,
            "rate_limit_answers": 2,
            "rate_limit_window_seconds": 60.0,
        }
    )
    payload = {"technology_id": str(uuid4()), "question": "How do I install it?"}

    class MissingTechnologyRepository:
        async def get_by_id(self, technology_id: object) -> None:
            del technology_id
            return None

    async with app_client_factory(limited) as (app, client):
        # Keep the test independent of PostgreSQL: the limiter is what is under test.
        app.dependency_overrides[get_technology_repository] = MissingTechnologyRepository
        first = await client.post("/api/v1/answers", json=payload)
        second = await client.post("/api/v1/answers", json=payload)
        third = await client.post("/api/v1/answers", json=payload)

    # The database is not required: the limiter runs before the repository query, and
    # the first two requests fail later with the route's normal error.
    assert first.status_code != 429
    assert second.status_code != 429
    assert third.status_code == 429
    body = third.json()
    assert body["error"]["code"] == "INVALID_INPUT"
    assert body["error"]["message"] == "Too many requests. Wait a moment and try again."
