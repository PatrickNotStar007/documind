"""Local filesystem storage for uploaded documents.

The on-disk name is derived from the generated source id and a fixed extension,
never from client input, so a crafted file name cannot escape ``root``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import UUID

from app.domain.documents import storage_extension
from app.domain.entities import SourceType


def stored_document_name(source_id: UUID, source_type: SourceType) -> str:
    """Deterministic on-disk name: the source id plus its fixed extension."""
    return f"{source_id.hex}{storage_extension(source_type)}"


class LocalFileStore:
    """Stores uploads as ``<root>/<source_id><extension>``."""

    def __init__(self, root: Path) -> None:
        self._root = root

    async def save(self, content: bytes, *, source_id: UUID, extension: str) -> str:
        stored_name = f"{source_id.hex}{extension}"
        path = self._path_for(stored_name)
        await asyncio.to_thread(self._write, path, content)
        return stored_name

    async def read(self, stored_name: str) -> bytes:
        path = self._path_for(stored_name)
        return await asyncio.to_thread(self._read, path)

    async def delete(self, stored_name: str) -> None:
        path = self._path_for(stored_name)
        await asyncio.to_thread(self._unlink, path)

    def _path_for(self, stored_name: str) -> Path:
        root = self._root.resolve()
        candidate = (root / stored_name).resolve()
        if not candidate.is_relative_to(root):
            raise ValueError("stored name escapes the upload directory")
        return candidate

    def _write(self, path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def _read(self, path: Path) -> bytes:
        return path.read_bytes()

    def _unlink(self, path: Path) -> None:
        path.unlink(missing_ok=True)
