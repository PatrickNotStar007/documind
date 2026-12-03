"""Use cases for documentation sources (FR-02).

Phase 2 stores sources and uploaded files only; fetching web pages and building
indexes happens in phase 3.
"""

from __future__ import annotations

from urllib.parse import urlsplit
from uuid import UUID

from app.domain.documents import (
    declared_source_type,
    sanitize_file_name,
    storage_extension,
    verify_content,
)
from app.domain.entities import SOURCE_TITLE_MAX_LENGTH, Source, SourceType
from app.domain.errors import AppError, ErrorCode
from app.domain.repositories import SourceRepository, TechnologyRepository
from app.domain.storage import FileStore, UploadStream
from app.domain.values import DocumentationUrl

_READ_CHUNK_BYTES = 1024 * 1024


async def read_limited(stream: UploadStream, *, max_bytes: int) -> bytes:
    """Read a stream, aborting as soon as ``max_bytes`` is exceeded."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await stream.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AppError(ErrorCode.FILE_TOO_LARGE)
        chunks.append(chunk)
    return b"".join(chunks)


async def list_technology_sources(
    *,
    technology_id: UUID,
    technologies: TechnologyRepository,
    sources: SourceRepository,
) -> list[Source] | None:
    """Return sources of one technology, or ``None`` when it does not exist."""
    if await technologies.get_by_id(technology_id) is None:
        return None
    return await sources.list_by_technology(technology_id)


async def get_source(*, source_id: UUID, sources: SourceRepository) -> Source | None:
    """Return one source, or ``None`` when it does not exist."""
    return await sources.get_by_id(source_id)


async def add_url_source(
    *,
    technology_id: UUID,
    url: str,
    technologies: TechnologyRepository,
    sources: SourceRepository,
) -> Source | None:
    """Create a ``pending`` web source, or return ``None`` for an unknown technology."""
    if await technologies.get_by_id(technology_id) is None:
        return None
    parsed = DocumentationUrl.parse(url)
    source = Source.create(
        technology_id=technology_id,
        source_type=SourceType.WEB,
        title=_provisional_web_title(parsed),
        source_url=parsed.value,
    )
    return await sources.add(source)


async def add_uploaded_source(
    *,
    technology_id: UUID,
    file_name: str,
    stream: UploadStream,
    technologies: TechnologyRepository,
    sources: SourceRepository,
    file_store: FileStore,
    max_pdf_bytes: int,
    max_markdown_bytes: int,
) -> Source | None:
    """Validate, store and register an uploaded PDF or Markdown document."""
    if await technologies.get_by_id(technology_id) is None:
        return None

    safe_name = sanitize_file_name(file_name)
    source_type = declared_source_type(safe_name)
    max_bytes = max_pdf_bytes if source_type is SourceType.PDF else max_markdown_bytes
    content = await read_limited(stream, max_bytes=max_bytes)
    verify_content(source_type, content)

    source = Source.create(
        technology_id=technology_id,
        source_type=source_type,
        title=safe_name,
        file_name=safe_name,
    )
    stored_name = await file_store.save(
        content,
        source_id=source.id,
        extension=storage_extension(source_type),
    )
    try:
        return await sources.add(source)
    except Exception:
        # Do not leave an orphan file behind when the insert fails; re-raise so the
        # API layer still renders the original error.
        await file_store.delete(stored_name)
        raise


def _provisional_web_title(url: DocumentationUrl) -> str:
    """Title shown until phase 3 replaces it with the page ``<title>``."""
    parts = urlsplit(url.value)
    host = parts.hostname or parts.netloc
    path = parts.path.rstrip("/")
    title = f"{host}{path}" if path else host
    return title[:SOURCE_TITLE_MAX_LENGTH]
