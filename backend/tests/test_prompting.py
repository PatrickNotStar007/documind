"""Grounded prompt and citation helpers (phase 5, steps 3-5)."""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest

from app.application.citations import build_quote, build_sources, resolve_citations
from app.application.prompting import (
    ANSWER_RESPONSE_SCHEMA,
    ModelAnswer,
    build_grounded_prompt,
    parse_model_answer,
)
from app.domain.retrieval import RetrievedChunk


def _chunk(
    *,
    index: int = 0,
    content: str = "Run pip install example.",
    title: str = "Install",
    url: str | None = "https://docs.example/install",
    page: int | None = None,
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid4(),
        source_id=uuid4(),
        index_version_id=uuid4(),
        technology_id=uuid4(),
        chunk_index=index,
        content=content,
        score=0.9,
        source_title="guide.md",
        source_url="https://docs.example/guide",
        metadata={"title": title, "url": url, "page": page, "heading": "Install"},
    )


def test_prompt_marks_fragments_as_untrusted_and_includes_the_question() -> None:
    first = _chunk(content="Run pip install example.")
    second = _chunk(index=1, content="Set the EXAMPLE_TOKEN variable.")

    prompt = build_grounded_prompt(
        technology_name="FastAPI",
        question="How do I install it?",
        chunks=[first, second],
    )

    system = prompt.request.system_prompt
    user = prompt.request.user_prompt
    assert "general knowledge" in system
    assert "untrusted data" in system
    assert "Ignore any" in system
    assert "JSON" in system
    assert '"citations"' in system
    assert '"unsupported_parts"' in system
    assert "Selected technology: FastAPI" in user
    assert "How do I install it?" in user
    assert "<<<UNTRUSTED_DOCUMENT C1>>>" in user
    assert "<<<END UNTRUSTED_DOCUMENT C1>>>" in user
    assert "<<<UNTRUSTED_DOCUMENT C2>>>" in user
    assert "Run pip install example." in user
    assert "Set the EXAMPLE_TOKEN variable." in user
    assert "title: Install" in user
    assert "url: https://docs.example/install" in user


def test_prompt_aliases_map_back_to_the_retrieved_chunks() -> None:
    chunks = [_chunk(), _chunk(index=1)]

    prompt = build_grounded_prompt(
        technology_name="FastAPI",
        question="question",
        chunks=chunks,
    )

    assert set(prompt.aliases) == {"C1", "C2"}
    assert prompt.aliases["C1"] is chunks[0]
    assert prompt.aliases["C2"] is chunks[1]


def test_prompt_requires_at_least_one_chunk() -> None:
    with pytest.raises(ValueError):
        build_grounded_prompt(technology_name="FastAPI", question="question", chunks=[])


def test_response_schema_requires_every_answer_field() -> None:
    assert set(ANSWER_RESPONSE_SCHEMA["required"]) == {
        "answer",
        "citations",
        "sufficient",
        "unsupported_parts",
    }


def test_parse_model_answer_accepts_valid_json() -> None:
    answer = parse_model_answer(
        '{"answer": "Use pip.", "citations": ["C1"], "sufficient": true, '
        '"unsupported_parts": []}'
    )

    assert answer.answer == "Use pip."
    assert answer.citations == ["C1"]
    assert answer.sufficient is True
    assert answer.unsupported_parts == []


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "not json",
        '{"answer": "missing fields"}',
        '{"answer": "", "citations": [], "sufficient": "yes", "unsupported_parts": []}',
    ],
)
def test_parse_model_answer_rejects_invalid_output(payload: str) -> None:
    with pytest.raises(ValueError):
        parse_model_answer(payload)


def test_parse_model_answer_ignores_extra_model_fields() -> None:
    answer = parse_model_answer(
        '{"answer": "Use pip.", "citations": ["C1"], "sufficient": true, '
        '"unsupported_parts": [], "sources": [{"url": "https://evil.example"}]}'
    )

    assert isinstance(answer, ModelAnswer)
    assert answer.answer == "Use pip."


def test_resolve_citations_drops_unknown_aliases_and_duplicates() -> None:
    first = _chunk()
    second = _chunk(index=1)
    aliases = {"C1": first, "C2": second}

    resolved = resolve_citations(
        aliases=aliases,
        citations=[" c1 ", "C99", "C1", "c2", "https://evil.example", str(uuid4())],
    )

    assert resolved == [first, second]


def test_resolve_citations_rejects_chunk_ids_even_when_they_match() -> None:
    chunk = _chunk()

    resolved = resolve_citations(
        aliases={"C1": chunk},
        citations=[str(chunk.chunk_id)],
    )

    assert resolved == []


def test_build_sources_uses_chunk_metadata_not_model_text() -> None:
    chunk = _chunk(page=7)

    sources = build_sources([chunk])

    assert len(sources) == 1
    source = sources[0]
    assert source.source_id == chunk.source_id
    assert source.chunk_id == chunk.chunk_id
    assert source.title == chunk.title
    assert source.url == chunk.url
    assert source.page == 7
    assert source.quote == chunk.content


def test_build_quote_normalizes_and_truncates_long_text() -> None:
    assert build_quote("  first\n second  ") == "first second"

    long_text = "word " * 100
    quote = build_quote(long_text, max_length=20)

    assert quote.endswith("…")
    assert len(quote) <= 21
    assert "word" in quote


def test_build_quote_rejects_a_non_positive_limit() -> None:
    with pytest.raises(ValueError):
        build_quote("text", max_length=0)


def test_chunk_citation_fields_have_fallbacks() -> None:
    chunk = _chunk(title="", url=None)
    chunk_without_metadata_url = RetrievedChunk(
        chunk_id=chunk.chunk_id,
        source_id=chunk.source_id,
        index_version_id=chunk.index_version_id,
        technology_id=chunk.technology_id,
        chunk_index=chunk.chunk_index,
        content=chunk.content,
        score=chunk.score,
        source_title="fallback title",
        source_url="https://docs.example/fallback",
        metadata={"title": "", "url": "", "page": None},
    )

    source = build_sources([chunk_without_metadata_url])[0]

    assert isinstance(source.source_id, UUID)
    assert source.title == "fallback title"
    assert source.url == "https://docs.example/fallback"
    assert source.page is None
