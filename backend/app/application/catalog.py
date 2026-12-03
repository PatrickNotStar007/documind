"""Use cases for the technology catalog (FR-01)."""

from __future__ import annotations

from app.domain.entities import Technology
from app.domain.errors import AppError, ErrorCode
from app.domain.repositories import TechnologyRepository
from app.domain.values import Slug


async def list_technologies(repository: TechnologyRepository) -> list[Technology]:
    """Return the catalog; an empty catalog is a valid, non-error result."""
    return await repository.list_all()


async def create_technology(
    repository: TechnologyRepository,
    *,
    name: str,
    slug: str,
    description: str | None,
) -> Technology:
    """Validate and persist a user-defined technology."""
    slug_value = Slug.parse(slug)
    if await repository.get_by_slug(slug_value.value) is not None:
        raise AppError(ErrorCode.INVALID_INPUT, "A technology with this slug already exists.")
    technology = Technology.create(name=name, slug=slug_value, description=description)
    return await repository.add(technology)
