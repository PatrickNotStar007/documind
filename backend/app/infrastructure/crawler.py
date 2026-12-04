"""Same-host, depth- and page-limited crawler (FR-03).

The crawler only follows links on the documentation host, skips binary targets and
consults ``robots.txt`` by default. A failing child page is skipped; a failing root
page fails the source so the user sees a real error instead of an empty index.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from app.domain.errors import AppError, ErrorCode
from app.infrastructure.fetching import (
    FetchedResponse,
    SafePageFetcher,
    SourceFetchError,
    normalize_url,
)
from app.infrastructure.parsers.html import read_page_metadata

logger = logging.getLogger(__name__)

_ROBOTS_MAX_BYTES = 512 * 1024
_BINARY_EXTENSIONS = frozenset(
    {
        ".7z",
        ".avi",
        ".css",
        ".dmg",
        ".doc",
        ".docx",
        ".eot",
        ".exe",
        ".gif",
        ".gz",
        ".ico",
        ".jpeg",
        ".jpg",
        ".js",
        ".json",
        ".mp3",
        ".mp4",
        ".pdf",
        ".png",
        ".ppt",
        ".pptx",
        ".svg",
        ".tar",
        ".tgz",
        ".ttf",
        ".txt",
        ".webp",
        ".woff",
        ".woff2",
        ".xml",
        ".zip",
    }
)


@dataclass(frozen=True, slots=True)
class CrawlPage:
    """One crawled HTML page."""

    url: str
    title: str | None
    body: bytes


class Crawler:
    """Breadth-first crawler restricted to the starting host."""

    def __init__(
        self,
        *,
        fetcher: SafePageFetcher,
        max_pages: int,
        max_depth: int,
        max_page_bytes: int,
        delay_seconds: float,
        respect_robots_txt: bool,
        user_agent: str = "DocuMindBot",
    ) -> None:
        if max_pages < 1:
            raise ValueError("max_pages must be positive")
        self._fetcher = fetcher
        self._max_pages = max_pages
        self._max_depth = max(0, max_depth)
        self._max_page_bytes = max_page_bytes
        self._delay_seconds = max(0.0, delay_seconds)
        self._respect_robots_txt = respect_robots_txt
        self._user_agent = user_agent

    async def crawl(self, root_url: str) -> list[CrawlPage]:
        root_host = urlsplit(root_url).hostname
        if not root_host:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL must contain a host name.")

        robots = (
            await self._robots_policy(root_url, root_host) if self._respect_robots_txt else None
        )
        frontier: deque[tuple[str, int]] = deque([(root_url, 0)])
        seen: set[str] = {normalize_url(root_url)}
        stored_pages: set[str] = set()
        pages: list[CrawlPage] = []
        first_page = True

        while frontier and len(pages) < self._max_pages:
            url, depth = frontier.popleft()
            if robots is not None and not robots.can_fetch(self._user_agent, url):
                if not pages:
                    raise AppError(
                        ErrorCode.SOURCE_FETCH_FAILED,
                        "The source's robots.txt disallows crawling this documentation.",
                    )
                continue

            if not first_page and self._delay_seconds > 0:
                await asyncio.sleep(self._delay_seconds)

            try:
                response = await self._fetch_page(url, root_host)
            except AppError as exc:
                if not pages:
                    raise
                logger.info(
                    "Skipping linked page after fetch failure: code=%s",
                    exc.code.value,
                )
                continue
            first_page = False

            metadata = read_page_metadata(response.body, page_url=response.url)
            page_url = response.url
            if metadata.canonical_url and _same_host(metadata.canonical_url, root_host):
                page_url = metadata.canonical_url
            normalized_page = normalize_url(page_url)
            if normalized_page in stored_pages:
                continue
            stored_pages.add(normalized_page)
            if normalized_page != normalize_url(url):
                seen.add(normalized_page)
            pages.append(CrawlPage(url=page_url, title=metadata.title, body=response.body))

            if depth >= self._max_depth:
                continue
            for link in metadata.links:
                if len(pages) >= self._max_pages:
                    break
                if not _is_crawlable(link, root_host):
                    continue
                normalized = normalize_url(link)
                if normalized in seen:
                    continue
                seen.add(normalized)
                frontier.append((link, depth + 1))

        return pages

    async def _fetch_page(self, url: str, host: str) -> FetchedResponse:
        return await self._fetcher.fetch(
            url,
            allowed_host=host,
            max_bytes=self._max_page_bytes,
        )

    async def _robots_policy(self, root_url: str, host: str) -> RobotFileParser:
        parts = urlsplit(root_url)
        robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
        parser = RobotFileParser()
        parser.set_url(robots_url)
        try:
            response = await self._fetcher.fetch(
                robots_url,
                allowed_host=host,
                max_bytes=_ROBOTS_MAX_BYTES,
                content_types={"text/plain", "text/html"},
                allow_missing_content_type=True,
            )
        except SourceFetchError as exc:
            if exc.status_code in {404, 410}:
                parser.parse([])  # no robots.txt means everything is allowed
                return parser
            if exc.status_code in {401, 403}:
                parser.parse(["User-agent: *", "Disallow: /"])
                return parser
            raise AppError(
                ErrorCode.SOURCE_FETCH_FAILED,
                "The source's robots.txt policy could not be checked.",
            ) from exc
        parser.parse(response.text.splitlines())
        return parser


def _is_crawlable(url: str, root_host: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if not _same_host(url, root_host):
        return False
    path = parts.path.lower()
    return not any(path.endswith(extension) for extension in _BINARY_EXTENSIONS)


def _same_host(url: str, host: str) -> bool:
    try:
        candidate = urlsplit(url).hostname or ""
    except ValueError:
        return False
    return candidate.casefold().rstrip(".") == host.casefold().rstrip(".")
