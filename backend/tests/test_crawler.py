"""Crawler behaviour against a local HTTP server: scope, limits, robots and redirects."""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.domain.entities import Source, SourceType
from app.domain.errors import AppError, ErrorCode
from app.infrastructure.config import Settings
from app.infrastructure.crawler import Crawler
from app.infrastructure.fetching import SafePageFetcher
from app.infrastructure.loaders import WebSourceLoader
from app.infrastructure.parsers.html import HtmlDocumentParser
from app.infrastructure.ssrf import SsrfGuard
from tests.local_server import LocalServer


def _page(title: str, links: tuple[str, ...] = (), *, body: str = "") -> str:
    anchors = "".join(f'<a href="{href}">{href}</a>' for href in links)
    filler = body or ("This documentation paragraph contains enough words to be extracted. " * 5)
    return (
        "<html><head><title>"
        f"{title}"
        "</title></head><body><main>"
        f"<h1>{title}</h1><p>{filler}</p>{anchors}"
        "</main><footer>footer</footer></body></html>"
    )


def _crawler(
    *,
    max_pages: int = 10,
    max_depth: int = 2,
    max_page_bytes: int = 5 * 1024 * 1024,
    respect_robots: bool = True,
) -> tuple[SafePageFetcher, Crawler]:
    guard = SsrfGuard(allowed_ips={"127.0.0.1"})
    fetcher = SafePageFetcher(guard=guard, timeout_seconds=5, max_redirects=3)
    crawler = Crawler(
        fetcher=fetcher,
        max_pages=max_pages,
        max_depth=max_depth,
        max_page_bytes=max_page_bytes,
        delay_seconds=0,
        respect_robots_txt=respect_robots,
    )
    return fetcher, crawler


async def test_crawls_same_host_and_skips_external_binary_and_robots_paths(
    local_server: LocalServer,
) -> None:
    local_server.route(
        "/robots.txt",
        "User-agent: *\nDisallow: /private\n",
        content_type="text/plain",
    )
    local_server.route(
        "/",
        _page(
            "Root",
            (
                "/a",
                "/a#fragment",
                "/b",
                "http://example.com/out",
                "/manual.pdf",
                "/private",
            ),
        ),
    )
    local_server.route("/a", _page("A", ("/b",)))
    local_server.route("/b", _page("B"))
    local_server.route("/manual.pdf", b"%PDF-1.7", content_type="application/pdf")
    local_server.route("/private", _page("Private"))

    fetcher, crawler = _crawler()
    try:
        pages = await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert [page.url for page in pages] == [
        local_server.url("/"),
        local_server.url("/a"),
        local_server.url("/b"),
    ]
    assert pages[0].title == "Root"


async def test_depth_and_page_limits_are_enforced(local_server: LocalServer) -> None:
    local_server.route("/", _page("Root", ("/one",)))
    local_server.route("/one", _page("One", ("/two",)))
    local_server.route("/two", _page("Two"))

    fetcher, crawler = _crawler(max_depth=1)
    try:
        pages = await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()
    assert [page.url for page in pages] == [local_server.url("/"), local_server.url("/one")]

    fetcher, crawler = _crawler(max_pages=1)
    try:
        pages = await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()
    assert [page.url for page in pages] == [local_server.url("/")]


async def test_redirect_within_the_host_is_followed(local_server: LocalServer) -> None:
    local_server.route("/", "", status=302, headers={"Location": "/new"})
    local_server.route("/new", _page("New"))

    fetcher, crawler = _crawler()
    try:
        pages = await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert [page.url for page in pages] == [local_server.url("/new")]
    assert pages[0].title == "New"


async def test_redirect_to_another_host_is_rejected(local_server: LocalServer) -> None:
    local_server.route(
        "/",
        "",
        status=302,
        headers={"Location": "https://example.com/elsewhere"},
    )

    fetcher, crawler = _crawler()
    try:
        with pytest.raises(AppError) as exc_info:
            await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED


async def test_links_to_metadata_addresses_are_not_followed(
    local_server: LocalServer,
) -> None:
    local_server.route(
        "/",
        _page("Root", ("http://169.254.169.254/latest/meta-data", "/guide")),
    )
    local_server.route("/guide", _page("Guide"))

    fetcher, crawler = _crawler()
    try:
        pages = await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert [page.url for page in pages] == [local_server.url("/"), local_server.url("/guide")]


async def test_redirect_to_a_metadata_address_is_blocked(local_server: LocalServer) -> None:
    local_server.route(
        "/",
        "",
        status=302,
        headers={"Location": "http://169.254.169.254/latest/meta-data"},
    )

    fetcher, crawler = _crawler()
    try:
        with pytest.raises(AppError) as exc_info:
            await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED


async def test_robots_disallowing_the_root_fails_the_source(local_server: LocalServer) -> None:
    local_server.route("/robots.txt", "User-agent: *\nDisallow: /\n", content_type="text/plain")
    local_server.route("/", _page("Root"))

    fetcher, crawler = _crawler()
    try:
        with pytest.raises(AppError) as exc_info:
            await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert exc_info.value.code is ErrorCode.SOURCE_FETCH_FAILED


async def test_non_html_root_is_rejected(local_server: LocalServer) -> None:
    local_server.route("/", "<html><body>ok</body></html>", content_type="application/octet-stream")

    fetcher, crawler = _crawler()
    try:
        with pytest.raises(AppError) as exc_info:
            await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert exc_info.value.code is ErrorCode.SOURCE_FETCH_FAILED


async def test_html_without_a_content_type_is_sniffed(local_server: LocalServer) -> None:
    local_server.route("/", _page("Sniffed"), content_type=None)

    fetcher, crawler = _crawler()
    try:
        pages = await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert [page.title for page in pages] == ["Sniffed"]


@pytest.mark.filterwarnings(
    "ignore:coroutine method 'aclose' of 'Response.aiter_raw' was never awaited:RuntimeWarning"
)
async def test_oversized_page_is_rejected(local_server: LocalServer) -> None:
    local_server.route("/", _page("Large", body="x" * 2000))

    fetcher, crawler = _crawler(max_page_bytes=100)
    try:
        with pytest.raises(AppError) as exc_info:
            await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert exc_info.value.code is ErrorCode.SOURCE_FETCH_FAILED


async def test_a_broken_child_link_does_not_fail_the_source(local_server: LocalServer) -> None:
    local_server.route("/", _page("Root", ("/missing", "/a")))
    local_server.route("/a", _page("A"))

    fetcher, crawler = _crawler()
    try:
        pages = await crawler.crawl(local_server.url("/"))
    finally:
        await fetcher.aclose()

    assert [page.url for page in pages] == [local_server.url("/"), local_server.url("/a")]


async def test_web_loader_limits_the_total_extracted_text(local_server: LocalServer) -> None:
    local_server.route("/", _page("Root", ("/a",), body="A" * 80))
    local_server.route("/a", _page("A", body="B" * 80))
    settings = Settings(
        crawler_max_pages=2,
        crawler_max_depth=1,
        crawler_max_extracted_text_bytes=150,
        crawler_request_delay_seconds=0,
        crawler_respect_robots_txt=False,
    )
    loader = WebSourceLoader(
        settings=settings,
        parser=HtmlDocumentParser(max_text_bytes=10_000),
        guard=SsrfGuard(allowed_ips={"127.0.0.1"}),
    )
    source = Source.create(
        technology_id=uuid4(),
        source_type=SourceType.WEB,
        title="local",
        source_url=local_server.url("/"),
    )

    with pytest.raises(AppError) as exc_info:
        await loader.load(source)

    assert exc_info.value.code is ErrorCode.DOCUMENT_PARSE_FAILED


async def test_canonical_page_is_stored_once(local_server: LocalServer) -> None:
    root = local_server.url("/")
    local_server.route("/", _page("Root", ("/a",)))
    local_server.route(
        "/a",
        f'<html><head><title>A</title><link rel="canonical" href="{root}"></head>'
        "<body><main><p>duplicate</p></main></body></html>",
    )

    fetcher, crawler = _crawler()
    try:
        pages = await crawler.crawl(root)
    finally:
        await fetcher.aclose()

    assert [page.url for page in pages] == [root]
