"""Source loaders for web pages, PDF and Markdown."""

from __future__ import annotations

import logging
from collections.abc import Mapping

from app.domain.entities import Source, SourceType
from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import DocumentParser, ParsedBlock, ParsedDocument, SourceLoader
from app.domain.storage import FileStore
from app.infrastructure.config import Settings
from app.infrastructure.crawler import Crawler
from app.infrastructure.fetching import SafePageFetcher
from app.infrastructure.file_store import stored_document_name
from app.infrastructure.parsers.html import HtmlDocumentParser
from app.infrastructure.parsers.markdown import MarkdownDocumentParser
from app.infrastructure.parsers.pdf import PdfDocumentParser
from app.infrastructure.ssrf import SsrfGuard

logger = logging.getLogger(__name__)


class FileSourceLoader:
    """Loads an uploaded PDF or Markdown file from the local store."""

    def __init__(self, *, file_store: FileStore, parser: DocumentParser) -> None:
        self._file_store = file_store
        self._parser = parser

    async def load(self, source: Source) -> ParsedDocument:
        if source.source_type is SourceType.WEB:
            raise AppError(ErrorCode.INDEXING_FAILED, "A web source cannot be loaded from disk.")
        stored_name = stored_document_name(source.id, source.source_type)
        try:
            content = await self._file_store.read(stored_name)
        except FileNotFoundError as exc:
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "The uploaded document is no longer available.",
            ) from exc
        if not content:
            raise AppError(ErrorCode.DOCUMENT_PARSE_FAILED, "The uploaded document is empty.")
        return self._parser.parse(content, source=source)


class WebSourceLoader:
    """Crawls a documentation site and parses every reachable HTML page."""

    def __init__(
        self,
        *,
        settings: Settings,
        parser: HtmlDocumentParser | None = None,
        guard: SsrfGuard | None = None,
    ) -> None:
        self._settings = settings
        self._parser = parser or HtmlDocumentParser(
            max_text_bytes=settings.crawler_max_extracted_text_bytes
        )
        self._guard = guard or SsrfGuard()

    async def load(self, source: Source) -> ParsedDocument:
        if not source.source_url:
            raise AppError(ErrorCode.INDEXING_FAILED, "A web source requires a URL.")
        async with SafePageFetcher(
            guard=self._guard,
            timeout_seconds=self._settings.crawler_request_timeout_seconds,
            max_redirects=self._settings.crawler_max_redirects,
        ) as fetcher:
            crawler = Crawler(
                fetcher=fetcher,
                max_pages=self._settings.crawler_max_pages,
                max_depth=self._settings.crawler_max_depth,
                max_page_bytes=self._settings.crawler_max_page_bytes,
                delay_seconds=self._settings.crawler_request_delay_seconds,
                respect_robots_txt=self._settings.crawler_respect_robots_txt,
            )
            pages = await crawler.crawl(source.source_url)

        blocks: list[ParsedBlock] = []
        page_title: str | None = None
        parsed_pages = 0
        extracted_bytes = 0
        for page in pages:
            try:
                document = self._parser.parse(
                    page.body,
                    source=source,
                    page_url=page.url,
                    page_title=page.title,
                )
            except AppError as exc:
                if exc.code is ErrorCode.DOCUMENT_PARSE_FAILED:
                    logger.info("Skipping page without readable text")
                    continue
                raise
            parsed_pages += 1
            if page_title is None:
                page_title = document.title
            extracted_bytes += sum(len(block.text.encode("utf-8")) for block in document.blocks)
            if extracted_bytes > self._settings.crawler_max_extracted_text_bytes:
                raise AppError(
                    ErrorCode.DOCUMENT_PARSE_FAILED,
                    "The documentation contains too much extractable text.",
                )
            blocks.extend(document.blocks)

        if parsed_pages == 0 or not blocks:
            raise AppError(
                ErrorCode.DOCUMENT_PARSE_FAILED,
                "The documentation pages contain no readable text.",
            )
        return ParsedDocument(title=page_title, blocks=tuple(blocks))


def build_source_loaders(
    *,
    settings: Settings,
    file_store: FileStore,
) -> Mapping[SourceType, SourceLoader]:
    """Wire the loaders used by the indexing service."""
    pdf_parser = PdfDocumentParser(
        max_pages=settings.upload_max_pdf_pages,
        max_text_bytes=settings.upload_max_pdf_text_bytes,
    )
    markdown_parser = MarkdownDocumentParser()
    return {
        SourceType.WEB: WebSourceLoader(settings=settings),
        SourceType.PDF: FileSourceLoader(file_store=file_store, parser=pdf_parser),
        SourceType.MARKDOWN: FileSourceLoader(file_store=file_store, parser=markdown_parser),
    }


__all__ = [
    "FileSourceLoader",
    "WebSourceLoader",
    "build_source_loaders",
]
