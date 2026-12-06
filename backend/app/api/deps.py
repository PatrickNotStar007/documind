"""FastAPI dependencies: request-scoped database sessions, repositories and storage."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.answering import AnswerService
from app.application.indexing import IndexingService
from app.application.retrieval import RetrievalService
from app.domain.repositories import SourceRepository, TechnologyRepository
from app.domain.storage import FileStore
from app.infrastructure.config import Settings
from app.infrastructure.rate_limit import InMemoryRateLimiter
from app.infrastructure.repositories import (
    SqlAlchemySourceRepository,
    SqlAlchemyTechnologyRepository,
)


def get_app_settings(request: Request) -> Settings:
    """Return the settings instance bound to the running application."""
    settings: Settings = request.app.state.settings
    return settings


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield a database session scoped to a single request."""
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with factory() as session:
        yield session


def get_technology_repository(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> TechnologyRepository:
    """Provide the catalog repository for one request."""
    return SqlAlchemyTechnologyRepository(session)


def get_source_repository(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> SourceRepository:
    """Provide the source repository for one request."""
    return SqlAlchemySourceRepository(session)


def get_file_store(request: Request) -> FileStore:
    """Provide the upload storage bound to the running application."""
    store: FileStore = request.app.state.file_store
    return store


def get_indexing_service(request: Request) -> IndexingService:
    """Provide the indexing service created during application startup."""
    service: IndexingService = request.app.state.indexing_service
    return service


def get_retrieval_service(request: Request) -> RetrievalService:
    """Provide the retrieval service created during application startup."""
    service: RetrievalService = request.app.state.retrieval_service
    return service


def get_answer_service(request: Request) -> AnswerService:
    """Provide the answering service created during application startup."""
    service: AnswerService = request.app.state.answer_service
    return service


def get_rate_limiter(request: Request) -> InMemoryRateLimiter:
    """Provide the process-local limiter created during application startup."""
    limiter: InMemoryRateLimiter = request.app.state.rate_limiter
    return limiter


def _check_rate_limit(
    *,
    request: Request,
    settings: Settings,
    limiter: InMemoryRateLimiter,
    bucket: str,
    limit: int,
) -> None:
    if not settings.rate_limit_enabled:
        return
    client = request.client.host if request.client is not None else "unknown"
    allowed = limiter.allow(
        bucket=bucket,
        client=client,
        limit=limit,
        window_seconds=settings.rate_limit_window_seconds,
    )
    if not allowed:
        # The SPEC error catalogue has no RATE_LIMITED code; 429 maps to
        # INVALID_INPUT with a dedicated safe message (see app/api/errors.py).
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests.",
        )


async def rate_limit_answers(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_rate_limiter)],
) -> None:
    """Limit ``POST /answers`` per client."""
    _check_rate_limit(
        request=request,
        settings=settings,
        limiter=limiter,
        bucket="answers",
        limit=settings.rate_limit_answers,
    )


async def rate_limit_source_writes(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_rate_limiter)],
) -> None:
    """Limit URL additions and uploads per client."""
    _check_rate_limit(
        request=request,
        settings=settings,
        limiter=limiter,
        bucket="source-writes",
        limit=settings.rate_limit_source_writes,
    )


async def rate_limit_reindex(
    request: Request,
    settings: Annotated[Settings, Depends(get_app_settings)],
    limiter: Annotated[InMemoryRateLimiter, Depends(get_rate_limiter)],
) -> None:
    """Limit manual re-index requests per client."""
    _check_rate_limit(
        request=request,
        settings=settings,
        limiter=limiter,
        bucket="reindex",
        limit=settings.rate_limit_reindex,
    )
