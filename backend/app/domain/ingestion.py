"""Ingestion ports and intermediate document types.

The application layer depends on these protocols instead of httpx, trafilatura,
pypdf or any embedding SDK, so parser and provider implementations stay
replaceable (SPEC FR-10, section 15).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from app.domain.entities import Source


class ContentType(StrEnum):
    """Kind of a parsed block; code blocks must not be cut like prose."""

    TEXT = "text"
    CODE = "code"


@dataclass(frozen=True, slots=True)
class ParsedBlock:
    """One heading, paragraph, list item or code block of a document."""

    text: str
    heading_path: tuple[str, ...] = ()
    url: str | None = None
    title: str | None = None
    page: int | None = None
    content_type: ContentType = ContentType.TEXT


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    """A normalized document ready for chunking.

    For web sources ``blocks`` may come from several crawled pages, each carrying
    its own URL and title.
    """

    title: str | None
    blocks: tuple[ParsedBlock, ...]
    page_count: int | None = None


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    """A chunk before identifiers and an index version are attached."""

    chunk_index: int
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    """Outcome of the startup cleanup of interrupted indexing runs."""

    sources_failed: int = 0
    sources_restored_ready: int = 0
    versions_failed: int = 0


class SourceLoader(Protocol):
    """Turns a stored source into a parsed document."""

    async def load(self, source: Source) -> ParsedDocument:
        """Fetch/read and parse the source; expected failures are ``AppError``."""
        ...


class DocumentParser(Protocol):
    """Parses one document payload into structured blocks."""

    def parse(
        self,
        content: bytes,
        *,
        source: Source,
        page_url: str | None = None,
        page_title: str | None = None,
    ) -> ParsedDocument:
        """Parse ``content``; failures are ``DOCUMENT_PARSE_FAILED``."""
        ...


class Chunker(Protocol):
    """Splits a parsed document into ordered chunks."""

    def chunk(self, document: ParsedDocument) -> list[ChunkDraft]:
        """Return non-empty chunks with metadata but without persistence ids."""
        ...


class EmbeddingProvider(Protocol):
    """Provider-independent vectorizer (SPEC FR-10, section 7.2)."""

    @property
    def model_name(self) -> str:
        """Identifier stored on each index version."""
        ...

    @property
    def dimension(self) -> int:
        """Vector width; must match the active pgvector column."""
        ...

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of chunks; the result order matches ``texts``."""
        ...

    async def embed_query(self, text: str) -> list[float]:
        """Embed a search query using the same model as documents."""
        ...
