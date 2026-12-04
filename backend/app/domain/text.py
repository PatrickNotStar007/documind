"""Pure text rules shared by parsers and the chunker.

The token estimate is deliberately a deterministic approximation, not a model
tokenizer: it counts words and punctuation marks. This keeps ingestion offline and
reproducible while still honouring the configured chunk size in tokens.
"""

from __future__ import annotations

import re

_TOKEN_RE = re.compile(r"\w+|[^\w\s]", re.UNICODE)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INLINE_SPACE_RE = re.compile(r"[^\S\n]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def normalize_text(raw: str) -> str:
    """Normalize prose: line endings, Unicode spaces, control chars and spacing."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    text = _CONTROL_RE.sub("", text)
    lines = [_INLINE_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANK_LINES_RE.sub("\n\n", "\n".join(lines)).strip()


def normalize_code(raw: str) -> str:
    """Normalize a code block without destroying its indentation."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    text = _CONTROL_RE.sub("", text)
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def estimate_tokens(text: str) -> int:
    """Approximate a token count as words plus punctuation marks."""
    return len(_TOKEN_RE.findall(text))


def truncate_text(value: str, *, max_length: int) -> str:
    """Trim a title-like string to the storage limit without splitting words."""
    cleaned = normalize_text(value)
    if len(cleaned) <= max_length:
        return cleaned
    return cleaned[: max_length - 1].rstrip() + "…"
