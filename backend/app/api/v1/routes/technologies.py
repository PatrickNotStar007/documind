"""Technology catalog endpoints (FR-01)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import get_technology_repository
from app.api.schemas import ErrorResponse, TechnologyCreate, TechnologyResponse
from app.application.catalog import create_technology, list_technologies
from app.domain.repositories import TechnologyRepository

router = APIRouter(prefix="/technologies", tags=["technologies"])


@router.get(
    "",
    response_model=list[TechnologyResponse],
    summary="List technologies",
    responses={503: {"model": ErrorResponse, "description": "The database is unavailable"}},
)
async def list_technologies_endpoint(
    repository: Annotated[TechnologyRepository, Depends(get_technology_repository)],
) -> list[TechnologyResponse]:
    """Return the catalog ordered by name; an empty catalog is returned as ``[]``."""
    technologies = await list_technologies(repository)
    return [TechnologyResponse.model_validate(technology) for technology in technologies]


@router.post(
    "",
    response_model=TechnologyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a technology",
    responses={400: {"model": ErrorResponse, "description": "Invalid or duplicate slug"}},
)
async def create_technology_endpoint(
    payload: TechnologyCreate,
    repository: Annotated[TechnologyRepository, Depends(get_technology_repository)],
) -> TechnologyResponse:
    """Create a user-defined technology with a unique slug."""
    technology = await create_technology(
        repository,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
    )
    return TechnologyResponse.model_validate(technology)
