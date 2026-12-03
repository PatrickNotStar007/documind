"""Idempotent catalog seeding from ``seed/technologies.json`` (phase 2, step 3).

The seed file lives outside the package so the catalog can be extended without
touching chat or retrieval logic (FR-01).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.entities import Technology
from app.domain.errors import AppError
from app.domain.values import (
    DESCRIPTION_MAX_LENGTH,
    NAME_MAX_LENGTH,
    SLUG_MAX_LENGTH,
    SLUG_PATTERN,
    Slug,
)
from app.infrastructure.repositories import SqlAlchemyTechnologyRepository

logger = logging.getLogger(__name__)


class SeedTechnologyEntry(BaseModel):
    """One catalog entry; validated before it reaches the database."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slug: str = Field(min_length=1, max_length=SLUG_MAX_LENGTH, pattern=SLUG_PATTERN)
    name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)


def load_seed_technologies(path: Path) -> list[SeedTechnologyEntry]:
    """Parse the seed file, rejecting malformed and duplicated entries."""
    raw = path.read_text(encoding="utf-8")
    entries = TypeAdapter(list[SeedTechnologyEntry]).validate_json(raw)
    seen: set[str] = set()
    for entry in entries:
        if entry.slug in seen:
            raise ValueError(f"duplicate technology slug in seed file: {entry.slug}")
        seen.add(entry.slug)
    return entries


async def seed_catalog(
    session_factory: async_sessionmaker[AsyncSession],
    entries: Sequence[SeedTechnologyEntry],
) -> int:
    """Insert only technologies whose slug is missing; returns how many were added."""
    async with session_factory() as session:
        repository = SqlAlchemyTechnologyRepository(session)
        existing = {technology.slug for technology in await repository.list_all()}
        missing = [entry for entry in entries if entry.slug not in existing]
        if not missing:
            return 0
        technologies = [
            Technology.create(
                name=entry.name,
                slug=Slug.parse(entry.slug),
                description=entry.description,
            )
            for entry in missing
        ]
        await repository.add_many(technologies)
        return len(technologies)


async def seed_catalog_at_startup(
    session_factory: async_sessionmaker[AsyncSession],
    seed_path: Path,
) -> int:
    """Seed the catalog, logging instead of failing the whole application.

    A missing or invalid seed file, or a database that is not ready yet, leaves the
    API running with an empty catalog: ``GET /api/v1/technologies`` then returns an
    empty list and ``GET /api/v1/health`` reports the database problem.
    """
    try:
        entries = load_seed_technologies(seed_path)
    except (OSError, ValueError) as exc:
        logger.warning("Catalog seed file %s was not applied: %s", seed_path, exc)
        return 0
    try:
        seeded = await seed_catalog(session_factory, entries)
    except (AppError, OSError, SQLAlchemyError) as exc:
        logger.warning("Catalog seed was skipped: %s", exc)
        return 0
    if seeded:
        logger.info("Catalog seed added %d technologies", seeded)
    return seeded
