"""One active index version per source.

Revision ID: 0003_single_active_index
Revises: 0002_catalog_and_sources
Create Date: 2026-12-04

Phase 3 activates index versions. The partial unique index makes the invariant
explicit in PostgreSQL; activation supersedes the previous version in the same
transaction before committing.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_single_active_index"
down_revision: str | None = "0002_catalog_and_sources"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_index_versions_one_active_per_source",
        "index_versions",
        ["source_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_index_versions_one_active_per_source",
        table_name="index_versions",
    )
