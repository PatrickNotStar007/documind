"""Size- and redirect-limited HTTP fetching on top of the SSRF guard."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from app.domain.errors import AppError, ErrorCode
from app.infrastructure.ssrf import SsrfGuard, build_guarded_transport

_USER_AGENT = "DocuMindBot/0.1 (local documentation indexer)"
_HTML_CONTENT_TYPES = frozenset({"text/html", "application/xhtml+xml"})


class SourceFetchError(AppError):
    """A safe fetch failure that remembers the HTTP status, when there was one."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(ErrorCode.SOURCE_FETCH_FAILED, message)
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class FetchedResponse:
    """One fetched page after redirects and size checks."""

    url: str
    content_type: str
    body: bytes
    text: str


class SafePageFetcher:
    """Fetches pages with manual redirect handling and a hard byte limit."""

    def __init__(
        self,
        *,
        guard: SsrfGuard,
        timeout_seconds: float,
        max_redirects: int,
    ) -> None:
        self._guard = guard
        self._max_redirects = max(0, max_redirects)
        self._client = httpx.AsyncClient(
            transport=build_guarded_transport(guard),
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(timeout_seconds),
            headers={"User-Agent": _USER_AGENT},
        )

    async def __aenter__(self) -> SafePageFetcher:
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(
        self,
        url: str,
        *,
        allowed_host: str,
        max_bytes: int,
        content_types: Collection[str] = _HTML_CONTENT_TYPES,
        allow_missing_content_type: bool = False,
    ) -> FetchedResponse:
        """Fetch ``url`` following only same-host http(s) redirects."""
        current = self._guard.validate_url(url)
        seen = {normalize_url(current)}
        redirects = 0

        while True:
            _require_allowed_host(current, allowed_host=allowed_host)
            headers = {
                "Accept": ", ".join(sorted(content_types)),
                "Accept-Encoding": "gzip, deflate",
            }
            try:
                async with self._client.stream("GET", current, headers=headers) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise SourceFetchError(
                                "The source returned a redirect without a target."
                            )
                        if redirects >= self._max_redirects:
                            raise SourceFetchError("The source redirected too many times.")
                        redirects += 1
                        target = self._guard.validate_url(urljoin(current, location))
                        _require_allowed_host(target, allowed_host=allowed_host)
                        normalized = normalize_url(target)
                        if normalized in seen:
                            raise SourceFetchError("The source redirected in a loop.")
                        seen.add(normalized)
                        current = target
                        continue

                    if response.status_code < 200 or response.status_code >= 300:
                        raise SourceFetchError(
                            f"The source returned HTTP {response.status_code}.",
                            status_code=response.status_code,
                        )

                    content_type = _media_type(response.headers.get("content-type"))
                    if content_type and content_type not in content_types:
                        raise SourceFetchError("The source returned an unsupported content type.")
                    body = await _read_limited(response, max_bytes=max_bytes)
                    if not content_type:
                        looks_html = _looks_like_html(body)
                        if not looks_html and not allow_missing_content_type:
                            raise SourceFetchError("The source did not return an HTML page.")
                        content_type = "text/html" if looks_html else "text/plain"

                    return FetchedResponse(
                        url=current,
                        content_type=content_type,
                        body=body,
                        text=_decode_body(body, response.charset_encoding),
                    )
            except AppError:
                raise
            except httpx.TimeoutException as exc:
                raise SourceFetchError("The source took too long to respond.") from exc
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                raise SourceFetchError("The source could not be downloaded.") from exc


async def _read_limited(response: httpx.Response, *, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise SourceFetchError("The source page is larger than the configured limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def _require_allowed_host(url: str, *, allowed_host: str) -> None:
    hostname = urlsplit(url).hostname or ""
    if hostname.casefold().rstrip(".") != allowed_host.casefold().rstrip("."):
        raise AppError(
            ErrorCode.URL_NOT_ALLOWED,
            "The source redirected outside the documentation host.",
        )


def normalize_url(url: str) -> str:
    """Normalize a URL for crawl deduplication without changing its target."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").casefold().rstrip(".")
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    if port is not None and not default_port:
        host = f"{host}:{port}"
    path = parts.path or "/"
    query = f"?{parts.query}" if parts.query else ""
    return f"{scheme}://{host}{path}{query}"


def _media_type(value: str | None) -> str:
    if not value:
        return ""
    return value.split(";", 1)[0].strip().lower()


def _looks_like_html(body: bytes) -> bool:
    head = body[:1024].lstrip().lower()
    return head.startswith(b"<!doctype html") or any(
        marker in head for marker in (b"<html", b"<head", b"<body", b"<title")
    )


def _decode_body(body: bytes, charset: str | None) -> str:
    encoding = charset or "utf-8"
    try:
        return body.decode(encoding)
    except (LookupError, UnicodeDecodeError):
        return body.decode("cp1252", errors="replace")
