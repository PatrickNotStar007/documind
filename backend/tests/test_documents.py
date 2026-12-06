"""Upload format policy: declared type, content checks and file-name sanitisation."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from app.domain.documents import (
    declared_source_type,
    sanitize_file_name,
    storage_extension,
    verify_content,
)
from app.domain.entities import SourceType
from app.domain.errors import AppError, ErrorCode
from app.infrastructure.file_store import LocalFileStore


def test_declared_type_uses_the_extension_case_insensitively() -> None:
    assert declared_source_type("Guide.PDF") is SourceType.PDF
    assert declared_source_type("guide.markdown") is SourceType.MARKDOWN
    assert storage_extension(SourceType.MARKDOWN) == ".md"


def test_unsupported_extension_is_rejected() -> None:
    with pytest.raises(AppError) as exc_info:
        declared_source_type("setup.exe")

    assert exc_info.value.code is ErrorCode.UNSUPPORTED_FILE_TYPE


def test_pdf_requires_pdf_magic_bytes() -> None:
    verify_content(SourceType.PDF, b"%PDF-1.7\n1 0 obj\n")

    with pytest.raises(AppError) as exc_info:
        # An executable renamed to .pdf passes the extension check only.
        verify_content(SourceType.PDF, b"MZ\x90\x00\x03\x00\x00\x00")

    assert exc_info.value.code is ErrorCode.UNSUPPORTED_FILE_TYPE


def test_markdown_must_be_utf8_text() -> None:
    verify_content(SourceType.MARKDOWN, b"# Guide\n\nText\n")

    with pytest.raises(AppError) as exc_info:
        verify_content(SourceType.MARKDOWN, b"\xff\xfe\x00\x00")

    assert exc_info.value.code is ErrorCode.UNSUPPORTED_FILE_TYPE


@pytest.mark.parametrize("source_type", [SourceType.PDF, SourceType.MARKDOWN])
def test_empty_documents_are_rejected(source_type: SourceType) -> None:
    with pytest.raises(AppError) as exc_info:
        verify_content(source_type, b"")

    assert exc_info.value.code is ErrorCode.INVALID_INPUT


def test_whitespace_only_markdown_is_rejected() -> None:
    with pytest.raises(AppError) as exc_info:
        verify_content(SourceType.MARKDOWN, b"   \n\t")

    assert exc_info.value.code is ErrorCode.INVALID_INPUT


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("C:\\Temp\\guide.pdf", "guide.pdf"),
        ("  guide.md  ", "guide.md"),
        ("/", "document"),
        ("..\\..\\evil.md", "evil.md"),
        ("guide\x00.md", "guide.md"),
    ],
)
def test_file_names_are_sanitised(raw: str, expected: str) -> None:
    assert sanitize_file_name(raw) == expected


async def test_stored_names_cannot_escape_the_upload_directory(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path / "uploads")

    with pytest.raises(ValueError):
        await store.read("../../etc/passwd")


async def test_uploaded_files_are_stored_under_a_generated_name(tmp_path: Path) -> None:
    store = LocalFileStore(tmp_path / "uploads")
    source_id = uuid4()

    stored_name = await store.save(b"%PDF-1.7", source_id=source_id, extension=".pdf")

    assert stored_name == f"{source_id.hex}.pdf"
    assert await store.read(stored_name) == b"%PDF-1.7"
