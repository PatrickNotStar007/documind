"""Heading-aware, code-preserving chunker (SPEC section 7.1).

Sizes are measured with the deterministic token estimate from ``domain.text``.
Chunks start at the longest safe boundary (heading, paragraph, sentence, code line)
and carry a small overlap into the next chunk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from app.domain.entities import SOURCE_TITLE_MAX_LENGTH
from app.domain.ingestion import ChunkDraft, ContentType, ParsedBlock, ParsedDocument
from app.domain.text import estimate_tokens, normalize_code, normalize_text

_PARAGRAPH_RE = re.compile(r"\n\s*\n")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_MIN_HEADING_FLUSH_TOKENS = 20
_CODE_JOIN = "\n"
_TEXT_JOIN = "\n\n"


@dataclass(frozen=True, slots=True)
class _Piece:
    text: str
    heading_path: tuple[str, ...]
    url: str | None
    title: str | None
    page: int | None
    content_type: ContentType

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)


class TextChunker:
    """Splits parsed blocks into overlapping chunks with citation metadata."""

    def __init__(self, *, chunk_size_tokens: int, overlap_tokens: int) -> None:
        if chunk_size_tokens < 1:
            raise ValueError("chunk size must be positive")
        self._max_tokens = chunk_size_tokens
        # A misconfigured overlap must never make progress impossible.
        self._overlap_tokens = max(0, min(overlap_tokens, chunk_size_tokens // 2))

    def chunk(self, document: ParsedDocument) -> list[ChunkDraft]:
        pieces = self._to_pieces(document)
        chunks: list[ChunkDraft] = []
        current: list[_Piece] = []
        primary: _Piece | None = None
        new_piece_count = 0

        def flush() -> None:
            nonlocal current, primary, new_piece_count
            if not current or new_piece_count == 0:
                return
            chunks.append(self._build_chunk(len(chunks), current, primary or current[0]))
            carried = self._overlap_tail(current)
            current = carried
            primary = None
            new_piece_count = 0

        for piece in pieces:
            if (
                current
                and new_piece_count
                and piece.heading_path != current[-1].heading_path
                and self._tokens(current) >= _MIN_HEADING_FLUSH_TOKENS
            ):
                flush()
            elif current and not new_piece_count and piece.heading_path != current[-1].heading_path:
                # Do not carry overlap from the previous section into the new one.
                current = []
                primary = None

            if current and self._tokens(current) + piece.tokens > self._max_tokens:
                if new_piece_count:
                    flush()
                else:
                    # Only carried overlap is present; do not emit it as a
                    # standalone duplicate of the previous chunk.
                    current = []
                    primary = None

            if primary is None:
                primary = piece
            current.append(piece)
            new_piece_count += 1

        flush()
        return chunks

    def _to_pieces(self, document: ParsedDocument) -> list[_Piece]:
        pieces: list[_Piece] = []
        for block in document.blocks:
            if block.content_type is ContentType.CODE:
                code = normalize_code(block.text)
                if not code:
                    continue
                for part in self._split_code(code):
                    pieces.append(self._piece(part, block))
            else:
                text = normalize_text(block.text)
                if not text:
                    continue
                for part in self._split_prose(text):
                    pieces.append(self._piece(part, block))
        return pieces

    def _piece(self, text: str, block: ParsedBlock) -> _Piece:
        return _Piece(
            text=text,
            heading_path=block.heading_path,
            url=block.url,
            title=_trim_title(block.title),
            page=block.page,
            content_type=block.content_type,
        )

    def _split_prose(self, text: str) -> list[str]:
        if estimate_tokens(text) <= self._max_tokens:
            return [text]

        parts: list[str] = []
        for paragraph in _PARAGRAPH_RE.split(text):
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            if estimate_tokens(paragraph) <= self._max_tokens:
                parts.append(paragraph)
                continue
            for sentence in _SENTENCE_RE.split(paragraph):
                sentence = sentence.strip()
                if not sentence:
                    continue
                if estimate_tokens(sentence) <= self._max_tokens:
                    parts.append(sentence)
                else:
                    parts.extend(self._split_words(sentence))
        return parts

    def _split_code(self, text: str) -> list[str]:
        if estimate_tokens(text) <= self._max_tokens:
            return [text]

        parts: list[str] = []
        buffer: list[str] = []
        buffer_tokens = 0
        for line in text.split("\n"):
            line_tokens = estimate_tokens(line)
            if line_tokens > self._max_tokens:
                if buffer:
                    parts.append("\n".join(buffer))
                    buffer = []
                    buffer_tokens = 0
                parts.extend(self._split_words(line))
                continue
            if buffer and buffer_tokens + line_tokens > self._max_tokens:
                parts.append("\n".join(buffer))
                buffer = []
                buffer_tokens = 0
            buffer.append(line)
            buffer_tokens += line_tokens
        if buffer:
            parts.append("\n".join(buffer))
        return parts

    def _split_words(self, text: str) -> list[str]:
        words = text.split()
        if not words:
            return []
        parts: list[str] = []
        buffer: list[str] = []
        for word in words:
            candidate = " ".join([*buffer, word])
            if buffer and estimate_tokens(candidate) > self._max_tokens:
                parts.append(" ".join(buffer))
                buffer = [word]
            else:
                buffer.append(word)
        if buffer:
            parts.append(" ".join(buffer))
        return parts

    def _tokens(self, pieces: list[_Piece]) -> int:
        return sum(piece.tokens for piece in pieces)

    def _overlap_tail(self, pieces: list[_Piece]) -> list[_Piece]:
        if self._overlap_tokens <= 0 or not pieces:
            return []
        carried: list[_Piece] = []
        total = 0
        for piece in reversed(pieces):
            if total + piece.tokens > self._overlap_tokens:
                break
            carried.insert(0, piece)
            total += piece.tokens
        return carried

    def _build_chunk(self, index: int, pieces: list[_Piece], primary: _Piece) -> ChunkDraft:
        text = _join_pieces(pieces)
        pages = sorted({piece.page for piece in pieces if piece.page is not None})
        metadata: dict[str, Any] = {
            "url": primary.url,
            "title": primary.title,
            "page": primary.page,
            "pages": pages,
            "heading": " > ".join(primary.heading_path) if primary.heading_path else None,
            "heading_path": list(primary.heading_path),
            "content_type": primary.content_type.value,
            "contains_code": any(piece.content_type is ContentType.CODE for piece in pieces),
        }
        return ChunkDraft(chunk_index=index, content=text, metadata=metadata)


def _join_pieces(pieces: list[_Piece]) -> str:
    joined = pieces[0].text
    for previous, current in pairwise(pieces):
        separator = (
            _CODE_JOIN
            if previous.content_type is ContentType.CODE
            and current.content_type is ContentType.CODE
            else _TEXT_JOIN
        )
        joined += separator + current.text
    return joined


def _trim_title(title: str | None) -> str | None:
    if title is None:
        return None
    cleaned = normalize_text(title)
    return cleaned[:SOURCE_TITLE_MAX_LENGTH] if cleaned else None
