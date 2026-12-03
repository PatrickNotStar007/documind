"""Health endpoint: application liveness together with database connectivity."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_session
from app.api.schemas import ErrorResponse, HealthResponse
from app.application.health import check_database
from app.infrastructure.config import Settings

router = APIRouter()


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Application and database health",
    responses={503: {"model": ErrorResponse, "description": "The database is unavailable"}},
)
async def read_health(
    session: Annotated[AsyncSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> HealthResponse:
    """Report ``ok`` only when the database answers a probe query."""
    await check_database(
        session,
        timeout_seconds=settings.database_healthcheck_timeout_seconds,
    )
    return HealthResponse(status="ok", database="ok", version=settings.app_version)
