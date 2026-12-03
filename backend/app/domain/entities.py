"""Catalog and source entities shared by the application layer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from app.domain.errors import AppError, ErrorCode
from app.domain.values import DESCRIPTION_MAX_LENGTH, NAME_MAX_LENGTH, Slug

SOURCE_TITLE_MAX_LENGTH = 300
FILE_NAME_MAX_LENGTH = 255


class SourceType(StrEnum):
    """Supported documentation source formats (SPEC section 8)."""

    WEB = "web"
    PDF = "pdf"
    MARKDOWN = "markdown"


class SourceStatus(StrEnum):
    """Source indexing lifecycle; phase 3 moves sources past ``pending``."""

    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class IndexVersionStatus(StrEnum):
    """Index version lifecycle stored in the ``index_versions`` table."""

    STAGING = "staging"
    ACTIVE = "active"
    FAILED = "failed"
    SUPERSEDED = "superseded"


def _required_text(value: str, *, field: str, max_length: int) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise AppError(ErrorCode.INVALID_INPUT, f"{field} must not be empty.")
    if len(cleaned) > max_length:
        raise AppError(
            ErrorCode.INVALID_INPUT,
            f"{field} must be at most {max_length} characters long.",
        )
    return cleaned


def _optional_text(value: str | None, *, field: str, max_length: int) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise AppError(
            ErrorCode.INVALID_INPUT,
            f"{field} must be at most {max_length} characters long.",
        )
    return cleaned


@dataclass(frozen=True, slots=True)
class Technology:
    """A technology whose documentation scopes retrieval (FR-01)."""

    id: UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime

    @classmethod
    def create(cls, *, name: str, slug: Slug, description: str | None) -> Technology:
        return cls(
            id=uuid4(),
            name=_required_text(name, field="name", max_length=NAME_MAX_LENGTH),
            slug=slug.value,
            description=_optional_text(
                description,
                field="description",
                max_length=DESCRIPTION_MAX_LENGTH,
            ),
            created_at=datetime.now(UTC),
        )


@dataclass(frozen=True, slots=True)
class Source:
    """A documentation source linked to one technology (FR-02)."""

    id: UUID
    technology_id: UUID
    source_type: SourceType
    title: str
    source_url: str | None
    file_name: str | None
    status: SourceStatus
    last_indexed_at: datetime | None
    active_index_version_id: UUID | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def create(
        cls,
        *,
        technology_id: UUID,
        source_type: SourceType,
        title: str,
        source_url: str | None = None,
        file_name: str | None = None,
    ) -> Source:
        clean_file_name: str | None
        if source_type is SourceType.WEB:
            if source_url is None:
                raise AppError(ErrorCode.INVALID_INPUT, "A web source requires a source URL.")
            if file_name is not None:
                raise AppError(ErrorCode.INVALID_INPUT, "A web source cannot have a file name.")
            clean_file_name = None
        else:
            if file_name is None:
                raise AppError(ErrorCode.INVALID_INPUT, "A file source requires a file name.")
            if source_url is not None:
                raise AppError(ErrorCode.INVALID_INPUT, "A file source cannot have a source URL.")
            clean_file_name = _required_text(
                file_name,
                field="file name",
                max_length=FILE_NAME_MAX_LENGTH,
            )

        now = datetime.now(UTC)
        return cls(
            id=uuid4(),
            technology_id=technology_id,
            source_type=source_type,
            title=_required_text(title, field="title", max_length=SOURCE_TITLE_MAX_LENGTH),
            source_url=source_url,
            file_name=clean_file_name,
            status=SourceStatus.PENDING,
            last_indexed_at=None,
            active_index_version_id=None,
            created_at=now,
            updated_at=now,
        )
