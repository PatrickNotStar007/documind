"""SQLAlchemy models for technologies, sources, index versions and chunks.

Phase 3 fills the chunk table and adds a partial unique index ensuring at most one
active version per source. Phase 4 pins the vector width to the chosen embedding
model and adds an HNSW index for cosine search.

These models mirror ``app/infrastructure/migrations/versions/0002_catalog_and_sources.py``
and later migrations; the migrations stay the source of truth for the deployed
schema.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum as PyEnum
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.entities import IndexVersionStatus, SourceStatus, SourceType
from app.infrastructure.config import get_settings
from app.infrastructure.database import Base
from app.infrastructure.db_types import Vector

# The pgvector column dimension must match the configured embedding model (SPEC 7.2).
EMBEDDING_DIM = get_settings().embedding_dim


def _enum_values(enum_class: type[PyEnum]) -> list[str]:
    """Persist enum values (``web``) instead of member names (``WEB``)."""
    return [str(member.value) for member in enum_class]


def _enum_column(enum_class: type[PyEnum], name: str) -> sa.Enum:
    return sa.Enum(enum_class, name=name, values_callable=_enum_values)


class TechnologyModel(Base):
    __tablename__ = "technologies"
    __table_args__ = (sa.UniqueConstraint("slug", name="uq_technologies_slug"),)

    id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    slug: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    description: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    )


class SourceModel(Base):
    __tablename__ = "sources"
    __table_args__ = (sa.Index("ix_sources_technology_id", "technology_id"),)

    id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )
    technology_id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(
            "technologies.id",
            name="fk_sources_technology_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    source_type: Mapped[SourceType] = mapped_column(
        _enum_column(SourceType, "source_type"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    source_url: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    file_name: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    status: Mapped[SourceStatus] = mapped_column(
        _enum_column(SourceStatus, "source_status"),
        nullable=False,
        server_default=sa.text("'pending'"),
    )
    last_indexed_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=True,
    )
    active_index_version_id: Mapped[UUID | None] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(
            "index_versions.id",
            name="fk_sources_active_index_version_id",
            ondelete="SET NULL",
            use_alter=True,
        ),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
        onupdate=sa.func.now(),
    )


class IndexVersionModel(Base):
    __tablename__ = "index_versions"
    __table_args__ = (
        sa.Index("ix_index_versions_source_id", "source_id"),
        # At most one active version per source. Activation supersedes the old
        # version in the same transaction, so the constraint never blocks a switch.
        sa.Index(
            "uq_index_versions_one_active_per_source",
            "source_id",
            unique=True,
            postgresql_where=sa.text("status = 'active'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )
    source_id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(
            "sources.id",
            name="fk_index_versions_source_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    status: Mapped[IndexVersionStatus] = mapped_column(
        _enum_column(IndexVersionStatus, "index_version_status"),
        nullable=False,
        server_default=sa.text("'staging'"),
    )
    embedding_model: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    chunk_count: Mapped[int] = mapped_column(
        sa.Integer(),
        nullable=False,
        server_default=sa.text("0"),
    )
    error_message: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.func.now(),
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=True,
    )


class DocumentChunkModel(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        sa.UniqueConstraint(
            "index_version_id",
            "chunk_index",
            name="uq_document_chunks_version_chunk",
        ),
        sa.Index("ix_document_chunks_source_id", "source_id"),
        sa.Index("ix_document_chunks_technology_id", "technology_id"),
        sa.Index("ix_document_chunks_index_version_id", "index_version_id"),
        # Approximate nearest-neighbour index for the cosine-distance retrieval
        # query (migration 0005). Built empty; populated as chunks are inserted.
        sa.Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
    )

    id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )
    source_id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(
            "sources.id",
            name="fk_document_chunks_source_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    index_version_id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(
            "index_versions.id",
            name="fk_document_chunks_index_version_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    technology_id: Mapped[UUID] = mapped_column(
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey(
            "technologies.id",
            name="fk_document_chunks_technology_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    chunk_index: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    content: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        # SQLAlchemy does not annotate dialect type factories such as JSONB.
        postgresql.JSONB(astext_type=sa.Text()),  # type: ignore[no-untyped-call]
        nullable=False,
        server_default=sa.text("'{}'::jsonb"),
    )
