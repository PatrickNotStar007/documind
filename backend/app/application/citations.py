"""Citation validation and database-backed source assembly (SPEC 7.5, FR-07/FR-09).

The model may only name aliases that were present in its prompt. Anything else is
dropped. All displayed source fields are copied from the retrieved chunk, never from
model text, so a fabricated URL or title cannot reach the user.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from uuid import UUID

from app.domain.answering import QUOTE_MAX_LENGTH, CitedSource
from app.domain.retrieval import RetrievedChunk


def resolve_citations(
    *,
    aliases: Mapping[str, RetrievedChunk],
    citations: Iterable[str],
) -> list[RetrievedChunk]:
    """Return retrieved chunks for valid aliases, preserving order and dropping dupes."""
    resolved: list[RetrievedChunk] = []
    seen: set[UUID] = set()
    for raw_alias in citations:
        alias = raw_alias.strip().upper()
        chunk = aliases.get(alias)
        if chunk is None or chunk.chunk_id in seen:
            continue
        seen.add(chunk.chunk_id)
        resolved.append(chunk)
    return resolved


def build_sources(chunks: Sequence[RetrievedChunk]) -> tuple[CitedSource, ...]:
    """Build public citations from retrieved chunks only."""
    return tuple(
        CitedSource(
            source_id=chunk.source_id,
            chunk_id=chunk.chunk_id,
            title=chunk.title,
            url=chunk.url,
            page=chunk.page,
            quote=build_quote(chunk.content),
        )
        for chunk in chunks
    )


def build_quote(content: str, *, max_length: int = QUOTE_MAX_LENGTH) -> str:
    """Return a short single-line excerpt of the supporting chunk."""
    if max_length < 1:
        raise ValueError("max_length must be positive")
    normalized = " ".join(content.split())
    if len(normalized) <= max_length:
        return normalized
    truncated = normalized[: max_length - 1].rstrip()
    # Prefer the last word boundary, but do not cut off more than half the excerpt.
    boundary = truncated.rfind(" ")
    if boundary >= max_length // 2:
        truncated = truncated[:boundary].rstrip()
    return f"{truncated}…"
