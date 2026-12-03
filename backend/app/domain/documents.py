"""Business rules for supported upload formats (FR-04).

Only pure helpers live here: the caller reads the request stream and persists the
validated document, so the format policy is testable without FastAPI or a database.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Final

from app.domain.entities import FILE_NAME_MAX_LENGTH, SourceType
from app.domain.errors import AppError, ErrorCode

_EXTENSIONS: Final[Mapping[str, SourceType]] = MappingProxyType(
    {
        ".pdf": SourceType.PDF,
        ".md": SourceType.MARKDOWN,
        ".markdown": SourceType.MARKDOWN,
    }
)

_STORAGE_EXTENSIONS: Final[Mapping[SourceType, str]] = MappingProxyType(
    {
        SourceType.PDF: ".pdf",
        SourceType.MARKDOWN: ".md",
    }
)

_PDF_MAGIC = b"%PDF-"
_UNSAFE_NAME_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def declared_source_type(file_name: str) -> SourceType:
    """Map a file extension to a supported source type.

    The extension only declares the intent; ``verify_content`` checks the bytes.
    """
    suffix = PurePosixPath(file_name.replace("\\", "/")).suffix.lower()
    source_type = _EXTENSIONS.get(suffix)
    if source_type is None:
        raise AppError(
            ErrorCode.UNSUPPORTED_FILE_TYPE,
            "Only PDF (.pdf) and Markdown (.md, .markdown) files are supported.",
        )
    return source_type


def verify_content(source_type: SourceType, content: bytes) -> None:
    """Reject empty files and files whose bytes contradict the declared type."""
    if not content:
        raise AppError(ErrorCode.INVALID_INPUT, "The uploaded file is empty.")
    if source_type is SourceType.PDF:
        if not content.startswith(_PDF_MAGIC):
            raise AppError(
                ErrorCode.UNSUPPORTED_FILE_TYPE,
                "The uploaded file is not a valid PDF document.",
            )
        return

    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError(
            ErrorCode.UNSUPPORTED_FILE_TYPE,
            "The uploaded file is not UTF-8 text.",
        ) from exc
    if not text.strip():
        raise AppError(ErrorCode.INVALID_INPUT, "The uploaded file is empty.")


def storage_extension(source_type: SourceType) -> str:
    """Extension used for the server-generated file name on disk."""
    extension = _STORAGE_EXTENSIONS.get(source_type)
    if extension is None:
        raise AppError(
            ErrorCode.UNSUPPORTED_FILE_TYPE,
            "Only file sources are stored on disk.",
        )
    return extension


def sanitize_file_name(raw: str) -> str:
    """Reduce a client-supplied name to a safe display name that is never a path."""
    last_segment = raw.replace("\\", "/").rsplit("/", 1)[-1]
    name = _UNSAFE_NAME_CHARS.sub("", last_segment).strip().strip(" .")
    if not name:
        return "document"
    if len(name) <= FILE_NAME_MAX_LENGTH:
        return name
    return _truncate_name(name)


def _truncate_name(name: str) -> str:
    stem, dot, suffix = name.rpartition(".")
    if dot and 0 < len(suffix) <= 10:
        keep = FILE_NAME_MAX_LENGTH - len(suffix) - 1
        return f"{stem[:keep]}.{suffix}"
    return name[:FILE_NAME_MAX_LENGTH]
