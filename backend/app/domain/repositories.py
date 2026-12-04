"""Repository ports for catalog and source persistence.

Implementations live in ``app.infrastructure.repositories``; the application layer
depends only on these protocols.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.domain.entities import DocumentChunk, IndexVersion, Source, Technology
from app.domain.ingestion import RecoveryReport
from app.domain.retrieval import RetrievedChunk


class TechnologyRepository(Protocol):
    """Persistence operations required by the technology catalog."""

    async def list_all(self) -> list[Technology]:
        """Return every technology, ordered by name."""
        ...

    async def get_by_id(self, technology_id: UUID) -> Technology | None:
        """Return the technology with this id, or ``None``."""
        ...

    async def get_by_slug(self, slug: str) -> Technology | None:
        """Return the technology with this slug, or ``None``."""
        ...

    async def add(self, technology: Technology) -> Technology:
        """Persist a new technology."""
        ...

    async def add_many(self, technologies: Sequence[Technology]) -> None:
        """Persist several new technologies in one transaction."""
        ...


class SourceRepository(Protocol):
    """Persistence operations required by documentation sources."""

    async def list_by_technology(self, technology_id: UUID) -> list[Source]:
        """Return sources of one technology, newest first."""
        ...

    async def get_by_id(self, source_id: UUID) -> Source | None:
        """Return the source with this id, or ``None``."""
        ...

    async def add(self, source: Source) -> Source:
        """Persist a new source."""
        ...


class IndexingStore(Protocol):
    """Persistence operations for one indexing run.

    The implementation owns its transactions: preparing a run, writing chunks,
    activating a version and recording a failure are separate short transactions so
    no database transaction is held while the network or an embedding provider runs.
    """

    async def get_source(self, source_id: UUID) -> Source | None:
        """Return the source being indexed, or ``None``."""
        ...

    async def begin_indexing(self, source_id: UUID, *, embedding_model: str) -> IndexVersion | None:
        """Create a ``staging`` version and mark the source ``processing``.

        Returns ``None`` for an unknown source and raises ``INVALID_INPUT`` when the
        source is already being indexed, so parallel runs cannot overlap.
        """
        ...

    async def add_chunks(self, chunks: Sequence[DocumentChunk]) -> None:
        """Persist chunks in batches; a failure leaves the version ``staging``."""
        ...

    async def activate(
        self,
        version_id: UUID,
        *,
        chunk_count: int,
        title: str | None,
        indexed_at: datetime,
    ) -> None:
        """Atomically switch the active version and clean superseded versions."""
        ...

    async def fail(self, version_id: UUID, *, error_message: str) -> None:
        """Mark a staging version ``failed`` and preserve the previous active one."""
        ...

    async def recover_unfinished(self) -> RecoveryReport:
        """Fail interrupted runs at startup, restoring usable previous indexes."""
        ...


class RetrievalStore(Protocol):
    """Read-only vector search restricted to one technology and active indexes.

    The implementation must join ``sources``/``index_versions`` and filter by
    ``index_versions.status = 'active'``. It must **not** filter by
    ``sources.status = 'ready'``: during a re-index the source is ``processing``
    while its previous active version is still the one retrieval should use.
    """

    async def active_embedding_models(self, technology_id: UUID) -> frozenset[str]:
        """Return distinct embedding models of active versions for a technology."""
        ...

    async def search(
        self,
        *,
        technology_id: UUID,
        query_embedding: Sequence[float],
        embedding_model: str,
        limit: int,
        min_score: float,
    ) -> list[RetrievedChunk]:
        """Return at most ``limit`` chunks with ``score >= min_score``, best first."""
        ...
