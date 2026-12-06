"""HTML parsing and page metadata extraction for the crawler.

``trafilatura`` isolates the main content and can return structured XML with
heading levels, code blocks and lists. Navigation and footer markup is dropped by
that extraction step; raw HTML is parsed only for title, canonical URL and links.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import trafilatura
from lxml import etree
from lxml import html as lxml_html

from app.domain.entities import FILE_NAME_MAX_LENGTH, Source
from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import ContentType, ParsedBlock, ParsedDocument
from app.domain.text import normalize_code, normalize_text, truncate_text

_HEADING_LEVEL_RE = re.compile(r"h([1-6])", re.IGNORECASE)
_BLOCK_TAGS = frozenset({"p", "item", "quote", "cell"})
_SKIP_TAGS = frozenset({"list", "table", "row", "graphic", "figure"})
_CONTAINER_TAGS = frozenset({"p", "item", "quote", "cell"})


@dataclass(frozen=True, slots=True)
class HtmlPageMetadata:
    """Metadata the crawler needs from a raw HTML page."""

    title: str | None
    canonical_url: str | None
    base_url: str
    links: tuple[str, ...]


def read_page_metadata(content: bytes, *, page_url: str) -> HtmlPageMetadata:
    """Extract title, canonical URL and absolute links from raw HTML bytes."""
    try:
        root = lxml_html.fromstring(content)
    except (etree.ParserError, ValueError):
        return HtmlPageMetadata(
            title=None,
            canonical_url=None,
            base_url=page_url,
            links=(),
        )

    base_url = page_url
    base_nodes = root.xpath("//base[@href]")
    if base_nodes:
        base_href = base_nodes[0].get("href", "").strip()
        if base_href:
            base_url = _resolve_url(page_url, base_href) or page_url

    title = None
    title_nodes = root.xpath("//title")
    if title_nodes:
        title = normalize_text(title_nodes[0].text_content()) or None

    canonical_url = None
    canonical_xpath = (
        "//link[contains(translate(@rel, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
        "'abcdefghijklmnopqrstuvwxyz'), 'canonical')][@href]"
    )
    canonical_nodes = root.xpath(canonical_xpath)
    if canonical_nodes:
        canonical_url = _resolve_url(base_url, canonical_nodes[0].get("href", "").strip())

    links: list[str] = []
    seen: set[str] = set()
    for anchor in root.xpath("//a[@href]"):
        href = anchor.get("href", "").strip()
        resolved = _resolve_url(base_url, href)
        if resolved is None:
            continue
        if resolved not in seen:
            seen.add(resolved)
            links.append(resolved)

    return HtmlPageMetadata(
        title=title,
        canonical_url=canonical_url,
        base_url=base_url,
        links=tuple(links),
    )


def _resolve_url(base_url: str, href: str) -> str | None:
    if not href or href.startswith("#"):
        return None
    lowered = href.lower()
    if lowered.startswith(("javascript:", "mailto:", "tel:", "data:")):
        return None
    try:
        resolved = urljoin(base_url, href)
        parts = urlsplit(resolved)
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    return resolved


class HtmlDocumentParser:
    """Turns one crawled HTML page into heading-aware blocks."""

    def __init__(self, *, max_text_bytes: int = 5 * 1024 * 1024) -> None:
        if max_text_bytes < 1:
            raise ValueError("max_text_bytes must be positive")
        self._max_text_bytes = max_text_bytes

    def parse(
        self,
        content: bytes,
        *,
        source: Source,
        page_url: str | None = None,
        page_title: str | None = None,
    ) -> ParsedDocument:
        del source
        url = page_url or ""
        metadata = read_page_metadata(content, page_url=url) if content else None
        title = page_title or (metadata.title if metadata else None)
        safe_title = (
            truncate_text(title, max_length=FILE_NAME_MAX_LENGTH)
            if title
            else truncate_text(url, max_length=FILE_NAME_MAX_LENGTH)
        )

        html_text = _decode_html(content)
        try:
            xml_text = trafilatura.extract(
                html_text,
                output_format="xml",
                include_formatting=True,
                include_links=False,
                include_images=False,
                include_tables=True,
                include_comments=False,
                favor_recall=True,
                url=url or None,
            )
        except Exception as exc:
            # trafilatura wraps several parser errors; the API contract is one
            # safe DOCUMENT_PARSE_FAILED code.
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "The HTML document could not be parsed.",
            ) from exc
        if xml_text and len(xml_text.encode("utf-8")) > self._max_text_bytes:
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "The HTML document contains too much extractable text.",
            )
        blocks = _blocks_from_xml(xml_text, url=url, title=safe_title)
        if not blocks:
            try:
                blocks = _fallback_blocks(html_text, url=url, title=safe_title)
            except Exception as exc:
                raise AppError(
                    ErrorCode.DOCUMENT_PARSE_FAILED,
                    "The HTML document could not be parsed.",
                ) from exc
            if sum(len(block.text.encode("utf-8")) for block in blocks) > self._max_text_bytes:
                raise AppError(
                    ErrorCode.DOCUMENT_PARSE_FAILED,
                    "The HTML document contains too much extractable text.",
                )
        if not blocks:
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "No readable text was found on the page; it may require JavaScript rendering.",
            )
        return ParsedDocument(title=safe_title, blocks=tuple(blocks))


def _decode_html(content: bytes) -> str:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        # HTML without a UTF-8 declaration is still commonly windows-1252.
        return content.decode("cp1252", errors="replace")


def _blocks_from_xml(xml_text: str | None, *, url: str, title: str) -> list[ParsedBlock]:
    if not xml_text:
        return []
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        # Entity resolution, DTD loading and network access are disabled above.
        root = etree.fromstring(xml_text.encode("utf-8"), parser=parser)  # noqa: S320
    except (etree.XMLSyntaxError, ValueError):
        return []

    main = root.find(".//main")
    container = main if main is not None else root
    heading_stack: list[tuple[int, str]] = []
    blocks: list[ParsedBlock] = []

    def heading_path() -> tuple[str, ...]:
        return tuple(value for _, value in heading_stack)

    for element in container.iter():
        tag = _local_name(element)
        if tag is None:
            continue

        if tag == "head":
            heading_level = _heading_level(element)
            heading_text = normalize_text("".join(element.itertext()))
            if not heading_text:
                continue
            while heading_stack and heading_stack[-1][0] >= heading_level:
                heading_stack.pop()
            heading_stack.append((heading_level, heading_text))
            blocks.append(
                ParsedBlock(
                    text=heading_text,
                    heading_path=heading_path(),
                    url=url or None,
                    title=title,
                    content_type=ContentType.TEXT,
                )
            )
            continue

        if tag == "code":
            if _has_container_ancestor(element):
                continue
            code = normalize_code("".join(element.itertext()))
            if code:
                blocks.append(
                    ParsedBlock(
                        text=code,
                        heading_path=heading_path(),
                        url=url or None,
                        title=title,
                        content_type=ContentType.CODE,
                    )
                )
            continue

        if tag in _CONTAINER_TAGS:
            if _has_container_ancestor(element):
                continue
            text = normalize_text("".join(element.itertext()))
            if not text:
                continue
            prefix = "- " if tag == "item" else ""
            blocks.append(
                ParsedBlock(
                    text=prefix + text,
                    heading_path=heading_path(),
                    url=url or None,
                    title=title,
                    content_type=ContentType.TEXT,
                )
            )
            continue

        if tag in _SKIP_TAGS or tag in _BLOCK_TAGS:
            continue

    return blocks


def _fallback_blocks(html_text: str, *, url: str, title: str) -> list[ParsedBlock]:
    text = trafilatura.extract(
        html_text,
        output_format="txt",
        include_comments=False,
        favor_recall=True,
        url=url or None,
    )
    if not text:
        return []
    blocks: list[ParsedBlock] = []
    for paragraph in re.split(r"\n\s*\n", text):
        cleaned = normalize_text(paragraph)
        if cleaned:
            blocks.append(
                ParsedBlock(
                    text=cleaned,
                    url=url or None,
                    title=title,
                    content_type=ContentType.TEXT,
                )
            )
    return blocks


def _local_name(element: etree._Element) -> str | None:
    tag = element.tag
    if not isinstance(tag, str):
        return None
    return tag.rsplit("}", 1)[-1].lower()


def _heading_level(element: etree._Element) -> int:
    rend = element.get("rend", "")
    match = _HEADING_LEVEL_RE.search(rend)
    return int(match.group(1)) if match else 1


def _has_container_ancestor(element: etree._Element) -> bool:
    parent = element.getparent()
    while parent is not None:
        if _local_name(parent) in _CONTAINER_TAGS:
            return True
        parent = parent.getparent()
    return False
