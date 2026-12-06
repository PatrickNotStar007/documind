"""Markdown, PDF and HTML parsers preserve the metadata needed for citations."""

from __future__ import annotations

from io import BytesIO
from uuid import uuid4

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.domain.entities import Source, SourceType
from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import ContentType
from app.infrastructure.parsers.html import HtmlDocumentParser, read_page_metadata
from app.infrastructure.parsers.markdown import MarkdownDocumentParser
from app.infrastructure.parsers.pdf import PdfDocumentParser


def _source(
    source_type: SourceType,
    *,
    file_name: str | None = None,
    url: str | None = None,
) -> Source:
    return Source.create(
        technology_id=uuid4(),
        source_type=source_type,
        title=file_name or url or "source",
        source_url=url,
        file_name=file_name,
    )


def make_pdf(pages: list[str]) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for text in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _html_document() -> str:
    paragraph = " ".join(
        ["This paragraph explains the installation process in enough detail."] * 12
    )
    return f"""<html><head><title>Guide</title>
<link rel="canonical" href="https://docs.example/guide">
</head><body>
<nav><a href="/">Home</a><a href="/search">Search</a></nav>
<main>
<h1>Guide</h1>
<p>{paragraph}</p>
<h2>Install</h2>
<p>{paragraph}</p>
<pre><code>pip install example
    python -m example</code></pre>
<h3>Options</h3>
<ul><li>first option</li><li>second option</li></ul>
</main>
<footer>footer</footer>
</body></html>"""


def test_markdown_preserves_heading_paths_and_code() -> None:
    source = _source(SourceType.MARKDOWN, file_name="guide.md")
    markdown = b"""# Guide

Intro paragraph.

## Install

Run the command:

```python
pip install example
    indented line
```

## Options

- first
- second
"""

    document = MarkdownDocumentParser().parse(markdown, source=source)

    assert document.title == "Guide"
    assert document.page_count is None
    paths = [block.heading_path for block in document.blocks]
    assert paths[:3] == [("Guide",), ("Guide",), ("Guide", "Install")]
    code = next(block for block in document.blocks if block.content_type is ContentType.CODE)
    assert "pip install example" in code.text
    assert "    indented line" in code.text
    assert code.heading_path == ("Guide", "Install")
    assert any("first" in block.text for block in document.blocks)


@pytest.mark.parametrize(
    ("content", "expected_code"),
    [
        (b"", ErrorCode.DOCUMENT_PARSE_FAILED),
        (b"   \n\n", ErrorCode.DOCUMENT_PARSE_FAILED),
        (b"\xff\xfe\x00", ErrorCode.DOCUMENT_PARSE_FAILED),
    ],
)
def test_markdown_rejects_empty_or_unreadable_content(
    content: bytes,
    expected_code: ErrorCode,
) -> None:
    source = _source(SourceType.MARKDOWN, file_name="guide.md")

    with pytest.raises(AppError) as exc_info:
        MarkdownDocumentParser().parse(content, source=source)

    assert exc_info.value.code is expected_code


def test_pdf_preserves_page_numbers() -> None:
    source = _source(SourceType.PDF, file_name="manual.pdf")
    content = make_pdf(["First page text", "Second page text"])

    document = PdfDocumentParser(max_pages=10).parse(content, source=source)

    assert document.page_count == 2
    assert document.title == "manual.pdf"
    assert [block.page for block in document.blocks] == [1, 2]
    assert "First page text" in document.blocks[0].text
    assert "Second page text" in document.blocks[1].text


def test_pdf_extracted_text_limit_is_enforced() -> None:
    source = _source(SourceType.PDF, file_name="manual.pdf")
    content = make_pdf(["A" * 500])

    with pytest.raises(AppError) as exc_info:
        PdfDocumentParser(max_pages=10, max_text_bytes=100).parse(content, source=source)

    assert exc_info.value.code is ErrorCode.DOCUMENT_PARSE_FAILED


def test_pdf_page_limit_is_enforced() -> None:
    source = _source(SourceType.PDF, file_name="manual.pdf")
    content = make_pdf(["One", "Two"])

    with pytest.raises(AppError) as exc_info:
        PdfDocumentParser(max_pages=1).parse(content, source=source)

    assert exc_info.value.code is ErrorCode.DOCUMENT_PARSE_FAILED


def test_broken_pdf_is_reported_as_parse_failure() -> None:
    source = _source(SourceType.PDF, file_name="manual.pdf")

    with pytest.raises(AppError) as exc_info:
        PdfDocumentParser(max_pages=10).parse(b"%PDF-1.7\nnot a real pdf", source=source)

    assert exc_info.value.code is ErrorCode.DOCUMENT_PARSE_FAILED


def test_html_preserves_title_headings_code_and_url() -> None:
    source = _source(SourceType.WEB, url="https://docs.example/guide")

    document = HtmlDocumentParser().parse(
        _html_document().encode(),
        source=source,
        page_url="https://docs.example/guide",
    )

    assert document.title == "Guide"
    paths = [block.heading_path for block in document.blocks]
    assert ("Guide",) in paths
    assert ("Guide", "Install") in paths
    assert ("Guide", "Install", "Options") in paths
    code = next(block for block in document.blocks if block.content_type is ContentType.CODE)
    assert "pip install example" in code.text
    assert code.url == "https://docs.example/guide"
    assert code.title == "Guide"
    assert all(block.url == "https://docs.example/guide" for block in document.blocks)


def test_html_uses_the_page_title_override() -> None:
    source = _source(SourceType.WEB, url="https://docs.example/guide")

    document = HtmlDocumentParser().parse(
        _html_document().encode(),
        source=source,
        page_url="https://docs.example/guide",
        page_title="Custom title",
    )

    assert document.title == "Custom title"


def test_html_extracted_text_limit_is_enforced() -> None:
    source = _source(SourceType.WEB, url="https://docs.example/guide")

    with pytest.raises(AppError) as exc_info:
        HtmlDocumentParser(max_text_bytes=10).parse(
            _html_document().encode(),
            source=source,
            page_url="https://docs.example/guide",
        )

    assert exc_info.value.code is ErrorCode.DOCUMENT_PARSE_FAILED


def test_deeply_nested_html_does_not_raise_an_unexpected_error() -> None:
    source = _source(SourceType.WEB, url="https://docs.example/deep")
    body = "<div>" * 3000 + "<p>Deeply nested documentation text.</p>" + "</div>" * 3000
    html = f"<html><head><title>Deep</title></head><body>{body}</body></html>"

    try:
        document = HtmlDocumentParser().parse(
            html.encode(),
            source=source,
            page_url="https://docs.example/deep",
        )
    except AppError as exc:
        # A graceful parser limit is acceptable; an unhandled RecursionError is not.
        assert exc.code is ErrorCode.DOCUMENT_PARSE_FAILED
    else:
        assert document.blocks


def test_html_without_readable_text_is_rejected() -> None:
    source = _source(SourceType.WEB, url="https://docs.example/app")

    with pytest.raises(AppError) as exc_info:
        HtmlDocumentParser().parse(
            b"<html><body><div id='app'></div><script>var x = 1;</script></body></html>",
            source=source,
            page_url="https://docs.example/app",
        )

    assert exc_info.value.code is ErrorCode.DOCUMENT_PARSE_FAILED


def test_page_metadata_extracts_title_canonical_base_and_links() -> None:
    html = b"""<html><head><title>Page title</title>
<link rel="canonical" href="/canonical">
<base href="https://docs.example/base/">
</head><body>
<a href="one">One</a><a href="one#fragment">Duplicate</a>
<a href="mailto:docs@example.com">Mail</a>
<a href="javascript:void(0)">JS</a>
</body></html>"""

    metadata = read_page_metadata(html, page_url="https://docs.example/guide")

    assert metadata.title == "Page title"
    assert metadata.base_url == "https://docs.example/base/"
    assert metadata.canonical_url == "https://docs.example/canonical"
    assert metadata.links == (
        "https://docs.example/base/one",
        "https://docs.example/base/one#fragment",
    )
