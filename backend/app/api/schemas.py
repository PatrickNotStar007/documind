"""Pydantic schemas describing HTTP requests and responses."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.answering import QUESTION_MAX_LENGTH
from app.domain.entities import IndexVersionStatus, SourceStatus, SourceType
from app.domain.values import (
    DESCRIPTION_MAX_LENGTH,
    NAME_MAX_LENGTH,
    SLUG_MAX_LENGTH,
    URL_MAX_LENGTH,
)


class ErrorBody(BaseModel):
    """Machine-readable error payload (SPEC section 11)."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Envelope used by every API error response."""

    model_config = ConfigDict(frozen=True)

    error: ErrorBody


class HealthResponse(BaseModel):
    """Health payload returned when both the app and the database answer."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok"]
    database: Literal["ok"]
    version: str


class TechnologyCreate(BaseModel):
    """Request body of ``POST /api/v1/technologies``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH)
    slug: str = Field(min_length=1, max_length=SLUG_MAX_LENGTH)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX_LENGTH)


class TechnologyResponse(BaseModel):
    """Technology as returned by the catalog endpoints."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: UUID
    name: str
    slug: str
    description: str | None
    created_at: datetime


class SourceResponse(BaseModel):
    """Source metadata and indexing status (FR-02)."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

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


class SourceUrlCreate(BaseModel):
    """Request body of ``POST /api/v1/technologies/{id}/sources/url``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str = Field(min_length=1, max_length=URL_MAX_LENGTH)


class ReindexResponse(BaseModel):
    """Result of scheduling a manual re-index (FR-05)."""

    model_config = ConfigDict(frozen=True)

    source_id: UUID
    index_version_id: UUID
    version_status: IndexVersionStatus
    source_status: SourceStatus


class AnswerCreate(BaseModel):
    """Request body of ``POST /api/v1/answers`` (SPEC section 9)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    technology_id: UUID
    question: str = Field(min_length=1, max_length=QUESTION_MAX_LENGTH)


class AnswerSourceResponse(BaseModel):
    """One verified citation; fields are copied from the retrieved chunk."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    source_id: UUID
    chunk_id: UUID
    title: str
    url: str | None
    page: int | None
    quote: str


class AnswerResponse(BaseModel):
    """Grounded answer or an explicit insufficient-context result (FR-06..FR-09)."""

    model_config = ConfigDict(frozen=True, from_attributes=True)

    answer: str
    insufficient_context: bool
    limitations: list[str]
    sources: list[AnswerSourceResponse]
