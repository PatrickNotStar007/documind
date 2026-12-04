"""SQLAlchemy implementations of the catalog and source repositories.

Each write method commits its own transaction: phase 2 creates one row per use
case. Indexing transactions live in ``app.infrastructure.indexing_store``.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import Source, Technology
from app.domain.errors import AppError, ErrorCode
from app.infrastructure.models import SourceModel, TechnologyModel


def _to_technology(model: TechnologyModel) -> Technology:
    return Technology(
        id=model.id,
        name=model.name,
        slug=model.slug,
        description=model.description,
        created_at=model.created_at,
    )


def to_source(model: SourceModel) -> Source:
    return Source(
        id=model.id,
        technology_id=model.technology_id,
        source_type=model.source_type,
        title=model.title,
        source_url=model.source_url,
        file_name=model.file_name,
        status=model.status,
        last_indexed_at=model.last_indexed_at,
        active_index_version_id=model.active_index_version_id,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class SqlAlchemyTechnologyRepository:
    """Repository implementation backed by one request-scoped async session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_all(self) -> list[Technology]:
        statement = select(TechnologyModel).order_by(
            func.lower(TechnologyModel.name),
            TechnologyModel.slug,
        )
        result = await self._session.execute(statement)
        return [_to_technology(model) for model in result.scalars().all()]

    async def get_by_id(self, technology_id: UUID) -> Technology | None:
        model = await self._session.get(TechnologyModel, technology_id)
        return None if model is None else _to_technology(model)

    async def get_by_slug(self, slug: str) -> Technology | None:
        statement = select(TechnologyModel).where(TechnologyModel.slug == slug)
        result = await self._session.execute(statement)
        model = result.scalar_one_or_none()
        return None if model is None else _to_technology(model)

    async def add(self, technology: Technology) -> Technology:
        self._session.add(_to_technology_model(technology))
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "A technology with this slug already exists.",
            ) from exc
        return technology

    async def add_many(self, technologies: Sequence[Technology]) -> None:
        if not technologies:
            return
        self._session.add_all([_to_technology_model(item) for item in technologies])
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "A technology with this slug already exists.",
            ) from exc


class SqlAlchemySourceRepository:
    """Repository implementation for documentation sources."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_by_technology(self, technology_id: UUID) -> list[Source]:
        statement = (
            select(SourceModel)
            .where(SourceModel.technology_id == technology_id)
            .order_by(SourceModel.created_at.desc(), SourceModel.id.desc())
        )
        result = await self._session.execute(statement)
        return [to_source(model) for model in result.scalars().all()]

    async def get_by_id(self, source_id: UUID) -> Source | None:
        model = await self._session.get(SourceModel, source_id)
        return None if model is None else to_source(model)

    async def add(self, source: Source) -> Source:
        self._session.add(_to_source_model(source))
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise AppError(
                ErrorCode.INVALID_INPUT,
                "The source could not be created.",
            ) from exc
        return source


def _to_technology_model(technology: Technology) -> TechnologyModel:
    return TechnologyModel(
        id=technology.id,
        name=technology.name,
        slug=technology.slug,
        description=technology.description,
        created_at=technology.created_at,
    )


def _to_source_model(source: Source) -> SourceModel:
    return SourceModel(
        id=source.id,
        technology_id=source.technology_id,
        source_type=source.source_type,
        title=source.title,
        source_url=source.source_url,
        file_name=source.file_name,
        status=source.status,
        last_indexed_at=source.last_indexed_at,
        active_index_version_id=source.active_index_version_id,
        created_at=source.created_at,
        updated_at=source.updated_at,
    )
