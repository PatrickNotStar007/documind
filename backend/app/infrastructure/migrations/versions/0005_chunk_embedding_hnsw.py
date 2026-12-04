"""HNSW index for cosine-distance retrieval.

Revision ID: 0005_chunk_embedding_hnsw
Revises: 0004_embedding_dimension
Create Date: 2026-12-04

Retrieval orders chunks by ``embedding <=> query`` (cosine distance). The HNSW index
with ``vector_cosine_ops`` serves that ordering; phase 4 tests verify that the
planner can use it. Parameters are the pgvector defaults for a small local corpus
(``m = 16``, ``ef_construction = 64``) and can be tuned later.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_chunk_embedding_hnsw"
down_revision: str | None = "0004_embedding_dimension"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX_NAME = "ix_document_chunks_embedding_hnsw"


def upgrade() -> None:
    op.execute(
        f"CREATE INDEX {_INDEX_NAME} ON document_chunks "
        "USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {_INDEX_NAME}")
