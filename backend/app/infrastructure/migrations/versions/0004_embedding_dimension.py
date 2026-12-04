"""Switch the chunk vector column to the phase 4 embedding model.

Revision ID: 0004_embedding_dimension
Revises: 0003_single_active_index
Create Date: 2026-12-04

Phase 3 stored vectors from ``FakeEmbeddingProvider`` at dimension 1536. The chosen
model, ``intfloat/multilingual-e5-small``, produces 384-dimensional vectors, so the
old vectors cannot be reused. This migration is intentionally destructive for index
data only:

* ``document_chunks`` and ``index_versions`` are deleted;
* every source is reset to ``pending`` without ``active_index_version_id`` or
  ``last_indexed_at``;
* ``technologies``, ``sources`` and uploaded files are kept;
* all sources therefore need a full re-index after the migration.

No active version is left pointing at vectors from another model, so a mixed index
cannot be queried. Downgrade restores the column width but cannot restore vectors.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004_embedding_dimension"
down_revision: str | None = "0003_single_active_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TARGET_DIMENSION = 384
_PREVIOUS_DIMENSION = 1536


def _reset_sources() -> None:
    op.execute(
        "UPDATE sources SET "
        "active_index_version_id = NULL, "
        "last_indexed_at = NULL, "
        "status = 'pending'::source_status, "
        "updated_at = now()"
    )


def _clear_index_data() -> None:
    # Chunks reference versions; delete both explicitly so the intent is readable
    # and no cascade ordering assumption is needed.
    op.execute("DELETE FROM document_chunks")
    op.execute("DELETE FROM index_versions")


def _resize_embedding_column(dimension: int) -> None:
    # The table is empty at this point, so recreating the column is deterministic
    # and avoids relying on a dimension-changing cast between pgvector types.
    op.execute("ALTER TABLE document_chunks DROP COLUMN embedding")
    op.execute(f"ALTER TABLE document_chunks ADD COLUMN embedding vector({dimension}) NOT NULL")


def upgrade() -> None:
    _reset_sources()
    _clear_index_data()
    _resize_embedding_column(_TARGET_DIMENSION)


def downgrade() -> None:
    _reset_sources()
    _clear_index_data()
    _resize_embedding_column(_PREVIOUS_DIMENSION)
