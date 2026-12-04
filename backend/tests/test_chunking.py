"""Chunker boundaries, overlap, code preservation and metadata."""

from __future__ import annotations

from app.domain.ingestion import ContentType, ParsedBlock, ParsedDocument
from app.domain.text import estimate_tokens
from app.infrastructure.chunking import TextChunker

URL = "https://docs.example/guide"


def _paragraph(text: str, *, heading: tuple[str, ...] = (), page: int | None = None) -> ParsedBlock:
    return ParsedBlock(
        text=text,
        heading_path=heading,
        url=URL,
        title="Guide",
        page=page,
        content_type=ContentType.TEXT,
    )


def test_chunk_metadata_contains_heading_url_page_and_version_placeholder() -> None:
    document = ParsedDocument(
        title="Guide",
        blocks=(
            ParsedBlock(
                text="Install",
                heading_path=("Guide", "Install"),
                url=URL,
                title="Guide",
            ),
            _paragraph(
                "Run the installer with the documented flags.",
                heading=("Guide", "Install"),
                page=1,
            ),
            _paragraph("Then verify the result.", heading=("Guide", "Install"), page=2),
        ),
    )

    chunks = TextChunker(chunk_size_tokens=200, overlap_tokens=0).chunk(document)

    assert chunks
    metadata = chunks[0].metadata
    assert metadata["url"] == URL
    assert metadata["title"] == "Guide"
    assert metadata["heading"] == "Guide > Install"
    assert metadata["heading_path"] == ["Guide", "Install"]
    assert metadata["pages"] == [1, 2]
    assert metadata["content_type"] == "text"


def test_code_block_is_not_split_when_it_fits() -> None:
    code = "def run():\n    value = 1\n    return value"
    document = ParsedDocument(
        title="Guide",
        blocks=(
            ParsedBlock(
                text=code,
                heading_path=("Guide", "Code"),
                url=URL,
                title="Guide",
                content_type=ContentType.CODE,
            ),
        ),
    )

    chunks = TextChunker(chunk_size_tokens=100, overlap_tokens=10).chunk(document)

    assert len(chunks) == 1
    assert chunks[0].content == code
    assert chunks[0].metadata["content_type"] == "code"


def test_long_code_block_is_split_at_line_boundaries() -> None:
    lines = [f"line_{index} = {index}" for index in range(30)]
    document = ParsedDocument(
        title="Guide",
        blocks=(
            ParsedBlock(
                text="\n".join(lines),
                heading_path=("Guide", "Code"),
                url=URL,
                title="Guide",
                content_type=ContentType.CODE,
            ),
        ),
    )

    chunks = TextChunker(chunk_size_tokens=20, overlap_tokens=4).chunk(document)

    assert len(chunks) > 1
    for chunk in chunks:
        assert estimate_tokens(chunk.content) <= 20
        assert all(line.startswith("line_") for line in chunk.content.split("\n"))


def test_overlap_carries_the_tail_of_the_previous_chunk() -> None:
    first = "alpha beta gamma delta epsilon zeta eta theta"
    second = "one two three four five six seven eight"
    third = "red orange yellow green blue indigo violet black"
    document = ParsedDocument(
        title="Guide",
        blocks=(_paragraph(first), _paragraph(second), _paragraph(third)),
    )

    chunks = TextChunker(chunk_size_tokens=18, overlap_tokens=8).chunk(document)

    assert len(chunks) == 2
    assert second in chunks[0].content
    assert second in chunks[1].content
    assert chunks[1].content.startswith(second)


def test_a_new_heading_flushes_a_long_enough_section() -> None:
    section_one = " ".join(["alpha"] * 30)
    section_two = " ".join(["beta"] * 30)
    document = ParsedDocument(
        title="Guide",
        blocks=(
            ParsedBlock(
                text="First section",
                heading_path=("Guide", "First"),
                url=URL,
                title="Guide",
            ),
            _paragraph(section_one, heading=("Guide", "First")),
            ParsedBlock(
                text="Second section",
                heading_path=("Guide", "Second"),
                url=URL,
                title="Guide",
            ),
            _paragraph(section_two, heading=("Guide", "Second")),
        ),
    )

    chunks = TextChunker(chunk_size_tokens=40, overlap_tokens=0).chunk(document)

    headings = [chunk.metadata["heading"] for chunk in chunks]
    assert headings == ["Guide > First", "Guide > Second"]
    assert all(chunk.content for chunk in chunks)


def test_overlap_chunk_reports_the_new_section_heading() -> None:
    section_one = " ".join(["alpha"] * 30)
    section_two = " ".join(["beta"] * 8)
    document = ParsedDocument(
        title="Guide",
        blocks=(
            ParsedBlock(
                text="First section",
                heading_path=("Guide", "First"),
                url=URL,
                title="Guide",
            ),
            _paragraph(section_one, heading=("Guide", "First")),
            ParsedBlock(
                text="Second section",
                heading_path=("Guide", "Second"),
                url=URL,
                title="Guide",
            ),
            _paragraph(section_two, heading=("Guide", "Second")),
        ),
    )

    chunks = TextChunker(chunk_size_tokens=40, overlap_tokens=10).chunk(document)

    assert len(chunks) == 2
    assert chunks[1].metadata["heading"] == "Guide > Second"
    assert "Second section" in chunks[1].content
