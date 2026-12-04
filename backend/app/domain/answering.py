"""Answer value objects and safe user-facing messages (SPEC FR-06..FR-09).

The HTTP layer serialises these dataclasses; keeping them in the domain layer means
citation validation and the insufficient-context decision do not depend on FastAPI.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

# Implementation choice, not an agreed product requirement: the SPEC does not define
# a maximum question length. Kept small enough to bound prompt size and documented in
# docs/decisions.md.
QUESTION_MAX_LENGTH = 2000

# A citation excerpt is a short supporting fragment, not the whole chunk. The SPEC
# only requires that a quote be present (FR-09); the exact length is an assumption.
QUOTE_MAX_LENGTH = 300

INSUFFICIENT_CONTEXT_ANSWER = "Not enough information was found in the selected documentation."

# Used when the model reports partial coverage but gives no explicit gap list, so the
# UI can still distinguish a partial answer from a complete one.
PARTIAL_ANSWER_LIMITATION = "The documentation does not fully confirm every part of the question."


@dataclass(frozen=True, slots=True)
class CitedSource:
    """A citation assembled from a retrieved chunk stored in the database."""

    source_id: UUID
    chunk_id: UUID
    title: str
    url: str | None
    page: int | None
    quote: str


@dataclass(frozen=True, slots=True)
class AnswerResult:
    """One answer and its verified sources.

    ``insufficient_context`` is a normal answer state, not an HTTP error (SPEC
    section 9). ``limitations`` is populated for partial coverage.
    """

    answer: str
    insufficient_context: bool
    limitations: tuple[str, ...] = ()
    sources: tuple[CitedSource, ...] = ()

    @classmethod
    def insufficient(cls) -> AnswerResult:
        """Return the safe refusal used when evidence is missing or unverifiable."""
        return cls(answer=INSUFFICIENT_CONTEXT_ANSWER, insufficient_context=True)
