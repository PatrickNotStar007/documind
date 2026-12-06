"""PDF parser: text per page with the page number preserved (FR-04)."""

from __future__ import annotations

from io import BytesIO

from pypdf import PdfReader

from app.domain.entities import FILE_NAME_MAX_LENGTH, Source
from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import ContentType, ParsedBlock, ParsedDocument
from app.domain.text import normalize_text, truncate_text

_PARAGRAPH_SPLIT = "\n\n"


class PdfDocumentParser:
    """Extracts text page by page and records 1-based page numbers."""

    def __init__(self, *, max_pages: int, max_text_bytes: int = 10 * 1024 * 1024) -> None:
        if max_pages < 1:
            raise ValueError("max_pages must be positive")
        if max_text_bytes < 1:
            raise ValueError("max_text_bytes must be positive")
        self._max_pages = max_pages
        self._max_text_bytes = max_text_bytes

    def parse(
        self,
        content: bytes,
        *,
        source: Source,
        page_url: str | None = None,
        page_title: str | None = None,
    ) -> ParsedDocument:
        del page_url
        if not content.startswith(b"%PDF-"):
            raise AppError(ErrorCode.DOCUMENT_PARSE_FAILED, "The file is not a PDF document.")

        title = truncate_text(
            page_title or source.file_name or "PDF document",
            max_length=FILE_NAME_MAX_LENGTH,
        )
        try:
            reader = PdfReader(BytesIO(content))
            if reader.is_encrypted and reader.decrypt("") == 0:
                raise AppError(
                    ErrorCode.DOCUMENT_PARSE_FAILED,
                    "The PDF document is encrypted and cannot be read.",
                )
            page_count = len(reader.pages)
            if page_count > self._max_pages:
                raise AppError(
                    ErrorCode.DOCUMENT_PARSE_FAILED,
                    f"The PDF has more than {self._max_pages} pages.",
                )

            blocks: list[ParsedBlock] = []
            extracted_bytes = 0
            for page_number, page in enumerate(reader.pages, start=1):
                raw = page.extract_text() or ""
                text = normalize_text(raw)
                extracted_bytes += len(text.encode("utf-8"))
                if extracted_bytes > self._max_text_bytes:
                    # A small compressed PDF can expand into an enormous amount of
                    # text; stop instead of constructing blocks for all of it.
                    raise AppError(
                        ErrorCode.DOCUMENT_PARSE_FAILED,
                        "The PDF document contains too much extractable text.",
                    )
                if not text:
                    continue
                for paragraph in text.split(_PARAGRAPH_SPLIT):
                    paragraph = normalize_text(paragraph)
                    if not paragraph:
                        continue
                    blocks.append(
                        ParsedBlock(
                            text=paragraph,
                            title=title,
                            page=page_number,
                            content_type=ContentType.TEXT,
                        )
                    )
        except AppError:
            raise
        except Exception as exc:
            # pypdf raises several unrelated exception types for malformed files;
            # the client always receives the safe DOCUMENT_PARSE_FAILED code.
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "The PDF document could not be read.",
            ) from exc

        if not blocks:
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "The PDF document contains no extractable text.",
            )
        return ParsedDocument(title=title, blocks=tuple(blocks), page_count=page_count)
