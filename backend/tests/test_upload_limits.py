"""Upload size limits are enforced while the request body is still streaming."""

from __future__ import annotations

import pytest

from app.application.sources import read_limited
from app.domain.errors import AppError, ErrorCode


class FakeStream:
    """Minimal ``UploadStream`` that returns at most ``chunk_size`` bytes per read."""

    def __init__(self, payload: bytes, *, chunk_size: int = 4) -> None:
        self._payload = payload
        self._chunk_size = chunk_size
        self._offset = 0
        self.reads = 0

    async def read(self, size: int = -1) -> bytes:
        self.reads += 1
        step = self._chunk_size if size < 0 else min(size, self._chunk_size)
        chunk = self._payload[self._offset : self._offset + step]
        self._offset += len(chunk)
        return chunk


async def test_reading_stops_when_the_limit_is_exceeded() -> None:
    stream = FakeStream(b"x" * 100, chunk_size=10)

    with pytest.raises(AppError) as exc_info:
        await read_limited(stream, max_bytes=10)

    assert exc_info.value.code is ErrorCode.FILE_TOO_LARGE
    # The second read crosses the limit and aborts the stream immediately.
    assert stream.reads == 2


async def test_content_within_the_limit_is_returned_whole() -> None:
    assert await read_limited(FakeStream(b"# Guide"), max_bytes=100) == b"# Guide"
