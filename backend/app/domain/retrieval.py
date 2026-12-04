"""Retrieval value objects (SPEC 7.3).

``RetrievedChunk`` carries everything phase 5 needs for grounded citation without
leaking SQLAlchemy models into the application layer. Metadata is copied from the
stored JSONB chunk metadata; title/url/page/heading have fallbacks so a citation is
still useful when a parser stored fewer fields.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    """One chunk returned by vector search, with its similarity score."""

    chunk_id: UUID
    source_id: UUID
    index_version_id: UUID
    technology_id: UUID
    chunk_index: int
    content: str
    score: float
    source_title: str
    source_url: str | None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def title(self) -> str:
        """Page title when the parser stored one, otherwise the source title."""
        value = self.metadata.get("title")
        if isinstance(value, str) and value.strip():
            return value
        return self.source_title

    @property
    def url(self) -> str | None:
        """Page URL from chunk metadata, falling back to the source URL."""
        value = self.metadata.get("url")
        if isinstance(value, str) and value.strip():
            return value
        return self.source_url

    @property
    def page(self) -> int | None:
        """1-based PDF page number when available."""
        value = self.metadata.get("page")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    @property
    def heading(self) -> str | None:
        """Section heading path stored by the chunker."""
        value = self.metadata.get("heading")
        if isinstance(value, str) and value.strip():
            return value
        parts = self.metadata.get("heading_path")
        if isinstance(parts, list | tuple):
            text = " > ".join(str(part) for part in parts if str(part).strip())
            return text or None
        return None


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    """Chunks relevant to one question inside one technology.

    An empty result is a normal outcome: no chunk passed the configured score
    threshold. Deciding how to answer that is a phase 5 concern (FR-08).
    """

    chunks: tuple[RetrievedChunk, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not self.chunks

    def __len__(self) -> int:
        return len(self.chunks)


class RetrievalSearcher(Protocol):
    """The subset of retrieval the answering use case needs.

    ``RetrievalService`` satisfies it structurally, so tests can supply a stub and
    the answering layer never depends on pgvector or embedding details.
    """

    async def search(self, technology_id: UUID, question: str) -> RetrievalResult:
        """Return chunks for one question inside one technology."""
        ...
