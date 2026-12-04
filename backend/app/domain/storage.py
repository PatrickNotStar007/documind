"""Ports for reading request uploads and persisting uploaded documents."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID


class UploadStream(Protocol):
    """Async byte stream supplied by the API layer (``UploadFile`` satisfies it)."""

    async def read(self, size: int = -1) -> bytes:
        """Read up to ``size`` bytes; an empty result signals the end."""
        ...


class FileStore(Protocol):
    """Stores raw uploaded documents under server-generated names."""

    async def save(self, content: bytes, *, source_id: UUID, extension: str) -> str:
        """Store ``content`` and return the generated stored name."""
        ...

    async def read(self, stored_name: str) -> bytes:
        """Read a previously stored document; a missing file is an error."""
        ...

    async def delete(self, stored_name: str) -> None:
        """Remove a previously stored document; missing files are ignored."""
        ...
