"""Markdown parser that preserves heading hierarchy and fenced code blocks."""

from __future__ import annotations

import re

from app.domain.entities import FILE_NAME_MAX_LENGTH, Source
from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import ContentType, ParsedBlock, ParsedDocument
from app.domain.text import normalize_code, normalize_text, truncate_text

_ATX_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*(.*)$")
_SETEXT_RE = re.compile(r"^\s{0,3}(=+|-+)\s*$")


class MarkdownDocumentParser:
    """Parses UTF-8 Markdown without executing or rendering embedded HTML."""

    def parse(
        self,
        content: bytes,
        *,
        source: Source,
        page_url: str | None = None,
        page_title: str | None = None,
    ) -> ParsedDocument:
        del page_url  # files have no page URL
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "The Markdown document is not valid UTF-8 text.",
            ) from exc

        fallback_title = page_title or source.file_name or "Markdown document"
        title = truncate_text(fallback_title, max_length=FILE_NAME_MAX_LENGTH)
        blocks, first_h1 = _parse_lines(text, fallback_title)
        if not blocks:
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "The Markdown document contains no readable text.",
            )
        return ParsedDocument(title=first_h1 or title, blocks=tuple(blocks))


def _parse_lines(text: str, title: str) -> tuple[list[ParsedBlock], str | None]:
    lines = text.splitlines()
    blocks: list[ParsedBlock] = []
    heading_stack: list[tuple[int, str]] = []
    paragraph: list[str] = []
    first_h1: str | None = None
    index = 0

    def heading_path() -> tuple[str, ...]:
        return tuple(value for _, value in heading_stack)

    def flush_paragraph() -> None:
        if not paragraph:
            return
        cleaned = normalize_text(" ".join(paragraph))
        paragraph.clear()
        if cleaned:
            blocks.append(
                ParsedBlock(
                    text=cleaned,
                    heading_path=heading_path(),
                    title=title,
                    content_type=ContentType.TEXT,
                )
            )

    while index < len(lines):
        line = lines[index]
        fence = _FENCE_RE.match(line)
        if fence:
            flush_paragraph()
            marker = fence.group(1)
            index += 1
            code_lines: list[str] = []
            while index < len(lines):
                candidate = lines[index]
                if candidate.strip().startswith(marker[0] * len(marker)):
                    index += 1
                    break
                code_lines.append(candidate)
                index += 1
            code = normalize_code("\n".join(code_lines))
            if code:
                blocks.append(
                    ParsedBlock(
                        text=code,
                        heading_path=heading_path(),
                        title=title,
                        content_type=ContentType.CODE,
                    )
                )
            continue

        heading = _ATX_HEADING_RE.match(line)
        if heading:
            flush_paragraph()
            level = len(heading.group(1))
            heading_text = normalize_text(heading.group(2))
            if heading_text:
                _push_heading(heading_stack, level, heading_text)
                if level == 1 and first_h1 is None:
                    first_h1 = heading_text
                blocks.append(
                    ParsedBlock(
                        text=heading_text,
                        heading_path=heading_path(),
                        title=title,
                        content_type=ContentType.TEXT,
                    )
                )
            index += 1
            continue

        if (
            line.strip()
            and index + 1 < len(lines)
            and _SETEXT_RE.match(lines[index + 1])
            and not _SETEXT_RE.match(line)
        ):
            flush_paragraph()
            level = 1 if lines[index + 1].strip().startswith("=") else 2
            heading_text = normalize_text(line)
            if heading_text:
                _push_heading(heading_stack, level, heading_text)
                if level == 1 and first_h1 is None:
                    first_h1 = heading_text
                blocks.append(
                    ParsedBlock(
                        text=heading_text,
                        heading_path=heading_path(),
                        title=title,
                        content_type=ContentType.TEXT,
                    )
                )
            index += 2
            continue

        if not line.strip():
            flush_paragraph()
        else:
            paragraph.append(line)
        index += 1

    flush_paragraph()
    return blocks, first_h1


def _push_heading(stack: list[tuple[int, str]], level: int, text: str) -> None:
    while stack and stack[-1][0] >= level:
        stack.pop()
    stack.append((level, text))
