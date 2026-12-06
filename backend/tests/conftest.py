"""Shared fixtures.

The client fixture enters the real application lifespan (the same path uvicorn uses),
so ``app.state`` wiring is exercised instead of duplicated here.

Integration tests apply the Alembic migrations to the real test database once per
session, so the deployed schema — not ``Base.metadata`` — is what they run against.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any, cast

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.config import Settings
from app.main import create_app
from tests.local_server import LocalServer

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_TEST_DATABASE_URL = "postgresql+asyncpg://documind:documind@localhost:5432/documind_test"
_TRUNCATE_STATEMENT = text(
    "TRUNCATE TABLE document_chunks, index_versions, sources, technologies "
    "RESTART IDENTITY CASCADE"
)


class TestEnvironment(BaseSettings):
    """Resolve the test database URL from the environment or the repository ``.env``."""

    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    test_database_url: str = DEFAULT_TEST_DATABASE_URL


def _test_database_url() -> str:
    return TestEnvironment().test_database_url


def _run_migrations(database_url: str) -> None:
    """Apply every migration to the test database."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option(
        "script_location",
        str(BACKEND_DIR / "app" / "infrastructure" / "migrations"),
    )
    config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(config, "head")


async def _probe(database_url: str) -> None:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    finally:
        await engine.dispose()


def _database_is_reachable(database_url: str) -> bool:
    try:
        asyncio.run(_probe(database_url))
    except (SQLAlchemyError, OSError):
        return False
    return True


async def _truncate(database_url: str) -> None:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(_TRUNCATE_STATEMENT)
    finally:
        await engine.dispose()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings bound to the test database; explicit values win over environment.

    The seed file points to a missing path so tests start from an empty catalog;
    seeding is covered by its own test.
    """
    return Settings(
        app_version="0.1.0",
        database_url=_test_database_url(),
        database_healthcheck_timeout_seconds=5.0,
        upload_dir=tmp_path / "uploads",
        seed_technologies_path=tmp_path / "missing-seed.json",
        # Tests must never download or load a real model. The fake provider keeps
        # vectors deterministic and the phase 4 column width (384) is exercised.
        embedding_provider="fake",
        embedding_model="fake-embedding-v1",
        embedding_dim=384,
        # Only the phase 5 fake LLM adapter exists; keep tests independent of .env.
        llm_provider="fake",
        # Fake embeddings are deterministic random vectors with near-zero cosine
        # similarity; the production threshold calibrated for the real e5 model
        # would empty every retrieval test. Integration tests that exercise the
        # threshold set it explicitly.
        retrieval_min_score=0.0,
        # Catalog and upload tests assert the state right after the request; running
        # a real crawler there would make them network-dependent. Indexing tests
        # opt in with their own settings copy.
        indexing_enabled=False,
    )


@asynccontextmanager
async def _open_app_client(app_settings: Settings) -> AsyncIterator[tuple[FastAPI, AsyncClient]]:
    """Run the ASGI app with its lifespan and yield the app and an HTTP client."""
    application: FastAPI = create_app(app_settings)

    # ASGITransport does not run lifespan events, so enter the lifespan context
    # explicitly; `lifespan_context` is not part of FastAPI's public type hints.
    router = cast(Any, application.router)
    async with router.lifespan_context(application):
        transport = ASGITransport(app=application)
        async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
            yield application, http_client


@asynccontextmanager
async def _open_client(app_settings: Settings) -> AsyncIterator[AsyncClient]:
    """Run the ASGI app with its lifespan and yield an HTTP client."""
    async with _open_app_client(app_settings) as (_, http_client):
        yield http_client


@pytest.fixture
async def client(settings: Settings) -> AsyncIterator[AsyncClient]:
    """HTTP client talking to the real ASGI app."""
    async with _open_client(settings) as http_client:
        yield http_client


@pytest.fixture
def client_factory() -> Callable[[Settings], AbstractAsyncContextManager[AsyncClient]]:
    """Build a client bound to custom settings (for example tighter upload limits)."""
    return _open_client


@pytest.fixture
def app_client_factory() -> (
    Callable[[Settings], AbstractAsyncContextManager[tuple[FastAPI, AsyncClient]]]
):
    """Build a client and expose the app so tests can replace app.state services."""
    return _open_app_client


@pytest.fixture
def local_server() -> Iterator[LocalServer]:
    """A local HTTP server for crawler tests; no external network is used."""
    server = LocalServer()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return _test_database_url()


@pytest.fixture(scope="session")
def migrated_database(test_database_url: str) -> str:
    """Migrate the test database once; skip only when PostgreSQL is unreachable.

    A reachable database with a failing migration is a test failure, not a skip.
    """
    message = "PostgreSQL is not reachable; set TEST_DATABASE_URL or start the db service."
    if not _database_is_reachable(test_database_url):
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(message)
    _run_migrations(test_database_url)
    return test_database_url


@pytest.fixture
async def clean_database(migrated_database: str) -> str:
    """Empty the catalog tables so a test starts from a known state."""
    await _truncate(migrated_database)
    return migrated_database
