"""Catalog, sources, index versions and document chunks.

Revision ID: 0002_catalog_and_sources
Revises: 0001_enable_pgvector
Create Date: 2026-12-04

Phase 2 creates the schema for FR-01/FR-02 and prepares chunk storage for phase 3.
No chat history table is created (FR-11).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.infrastructure.db_types import Vector

revision: str = "0002_catalog_and_sources"
down_revision: str | None = "0001_enable_pgvector"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SOURCE_TYPE_VALUES = ("web", "pdf", "markdown")
_SOURCE_STATUS_VALUES = ("pending", "processing", "ready", "failed")
_INDEX_VERSION_STATUS_VALUES = ("staging", "active", "failed", "superseded")


def _enum(name: str, values: Sequence[str]) -> postgresql.ENUM:
    """Reference an enum type created explicitly by ``upgrade``.

    ``create_type=False`` keeps ``CREATE TYPE`` out of ``CREATE TABLE`` so the type
    is created and dropped in a controlled order.
    """
    return postgresql.ENUM(*values, name=name, create_type=False)


def upgrade() -> None:
    dimension = int(op.get_context().config.attributes["embedding_dim"])

    op.execute("CREATE TYPE source_type AS ENUM ('web', 'pdf', 'markdown')")
    op.execute("CREATE TYPE source_status AS ENUM ('pending', 'processing', 'ready', 'failed')")
    op.execute(
        "CREATE TYPE index_version_status AS ENUM ('staging','active','failed','superseded')"
    )

    op.create_table(
        "technologies",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("slug", name="uq_technologies_slug"),
    )

    op.create_table(
        "sources",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("technology_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_type", _enum("source_type", _SOURCE_TYPE_VALUES), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("file_name", sa.Text(), nullable=True),
        sa.Column(
            "status",
            _enum("source_status", _SOURCE_STATUS_VALUES),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column("last_indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("active_index_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name="fk_sources_technology_id",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_sources_technology_id", "sources", ["technology_id"])

    op.create_table(
        "index_versions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            _enum("index_version_status", _INDEX_VERSION_STATUS_VALUES),
            nullable=False,
            server_default=sa.text("'staging'"),
        ),
        sa.Column("embedding_model", sa.Text(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name="fk_index_versions_source_id",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_index_versions_source_id", "index_versions", ["source_id"])

    # Circular dependency: sources.active_index_version_id -> index_versions.id.
    op.create_foreign_key(
        "fk_sources_active_index_version_id",
        "sources",
        "index_versions",
        ["active_index_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "document_chunks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("index_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("technology_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(dimension), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name="fk_document_chunks_source_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["index_version_id"],
            ["index_versions.id"],
            name="fk_document_chunks_index_version_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["technology_id"],
            ["technologies.id"],
            name="fk_document_chunks_technology_id",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "index_version_id",
            "chunk_index",
            name="uq_document_chunks_version_chunk",
        ),
    )
    op.create_index("ix_document_chunks_source_id", "document_chunks", ["source_id"])
    op.create_index("ix_document_chunks_technology_id", "document_chunks", ["technology_id"])
    op.create_index(
        "ix_document_chunks_index_version_id",
        "document_chunks",
        ["index_version_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_document_chunks_index_version_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_technology_id", table_name="document_chunks")
    op.drop_index("ix_document_chunks_source_id", table_name="document_chunks")
    op.drop_table("document_chunks")

    op.drop_index("ix_index_versions_source_id", table_name="index_versions")
    op.drop_constraint("fk_sources_active_index_version_id", "sources", type_="foreignkey")
    op.drop_table("index_versions")

    op.drop_index("ix_sources_technology_id", table_name="sources")
    op.drop_table("sources")

    op.drop_table("technologies")

    op.execute("DROP TYPE IF EXISTS index_version_status")
    op.execute("DROP TYPE IF EXISTS source_status")
    op.execute("DROP TYPE IF EXISTS source_type")
