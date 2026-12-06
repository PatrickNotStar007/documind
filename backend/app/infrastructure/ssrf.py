"""SSRF guard and an HTTP transport that connects to the validated IP.

The guard rejects loopback, private, link-local, metadata, multicast, reserved and
IPv6 forms that embed such addresses, and it validates every address a host name
resolves to. The transport then connects to exactly one validated address, so a
DNS answer that changes between validation and connection (DNS rebinding) cannot
redirect the request.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Collection, Iterable, Sequence
from typing import Protocol
from urllib.parse import urlsplit

import httpcore
import httpx

from app.domain.errors import AppError, ErrorCode

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
SocketOption = (
    tuple[int, int, int] | tuple[int, int, bytes | bytearray] | tuple[int, int, None, int]
)

_NAT64_WKP = ipaddress.ip_network("64:ff9b::/96")
_NAT64_LOCAL = ipaddress.ip_network("64:ff9b:1::/48")
_SIX_TO_FOUR = ipaddress.ip_network("2002::/16")
_TEREDO = ipaddress.ip_network("2001::/32")
_ALLOWED_SCHEMES = frozenset({"http", "https"})


class HostResolver(Protocol):
    """Resolves a host name to textual IP addresses."""

    async def __call__(self, host: str, port: int) -> Sequence[str]:
        """Return every address the resolver reports."""
        ...


async def system_resolver(host: str, port: int) -> Sequence[str]:
    """Resolve through the event loop's system resolver."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]).split("%", 1)[0] for info in infos]


def is_forbidden_ip(address: IPAddress) -> bool:
    """Return whether an address must never be contacted by the web loader."""
    if address.version == 6:
        if address in _TEREDO or address in _NAT64_LOCAL:
            # No reliable way to validate the embedded target; reject outright.
            return True
        embedded = _embedded_ipv4(address)
        if embedded is not None:
            return is_forbidden_ip(embedded)

    return not address.is_global or address.is_multicast or address.is_reserved


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """Unwrap IPv4 addresses hidden inside well-known IPv6 transition forms."""
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address in _NAT64_WKP:
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    if address in _SIX_TO_FOUR:
        return ipaddress.IPv4Address((int(address) >> 80) & 0xFFFFFFFF)
    return None


class SsrfGuard:
    """Validates URLs and resolves hosts to a single vetted IP address."""

    def __init__(
        self,
        *,
        resolver: HostResolver = system_resolver,
        allowed_ips: Collection[str] = (),
    ) -> None:
        self._resolver = resolver
        # Test-only seam: integration tests need a local HTTP server while the
        # production default must keep loopback and private ranges blocked.
        self._allowed_ips = {ipaddress.ip_address(value) for value in allowed_ips}

    def validate_url(self, raw_url: str) -> str:
        """Reject malformed URLs, non-http(s) schemes and embedded credentials."""
        url = raw_url.strip()
        if not url:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL must not be empty.")
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError as exc:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL is malformed.") from exc
        if parts.scheme.lower() not in _ALLOWED_SCHEMES:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "Only http and https URLs are allowed.")
        if not parts.hostname:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL must contain a host name.")
        if parts.username is not None or parts.password is not None:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "URLs with credentials are not allowed.")
        if port is not None and not 1 <= port <= 65535:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL port is not valid.")
        return url

    async def resolve_pinned(self, host: str, port: int) -> IPAddress:
        """Resolve every address and return the first one that passes the policy.

        All reported addresses must pass; a mixed answer is rejected instead of
        trying only the public entries.
        """
        normalized_host = host.strip().rstrip(".").casefold()
        if not normalized_host:
            raise AppError(ErrorCode.URL_NOT_ALLOWED, "The URL must contain a host name.")

        literal = _parse_ip_literal(normalized_host)
        if literal is not None:
            candidates = [literal]
        else:
            try:
                raw_addresses = await self._resolver(normalized_host, port)
            except (OSError, UnicodeError) as exc:
                raise AppError(
                    ErrorCode.SOURCE_FETCH_FAILED,
                    "The source host name could not be resolved.",
                ) from exc
            candidates = []
            for raw in raw_addresses:
                try:
                    candidates.append(ipaddress.ip_address(raw.split("%", 1)[0]))
                except ValueError:
                    raise AppError(
                        ErrorCode.URL_NOT_ALLOWED,
                        "The source host name resolved to an invalid address.",
                    ) from None

        if not candidates:
            raise AppError(
                ErrorCode.SOURCE_FETCH_FAILED,
                "The source host name could not be resolved.",
            )
        for address in candidates:
            if address not in self._allowed_ips and is_forbidden_ip(address):
                raise AppError(
                    ErrorCode.URL_NOT_ALLOWED,
                    "The URL points to a network address that is not allowed.",
                )
        return candidates[0]


def _parse_ip_literal(host: str) -> IPAddress | None:
    """Parse canonical and legacy numeric host forms.

    ``ipaddress`` accepts only dotted-quad IPv4 and regular IPv6. Browsers and
    ``getaddrinfo`` also accept decimal, octal, hexadecimal and short IPv4 forms
    (``2130706433``, ``0177.0.0.1``, ``0x7f000001``, ``127.1``). Treating those as
    ordinary host names would leave the decision to the resolver, so they are parsed
    and validated as addresses here.
    """
    candidate = host.strip("[]")
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        pass
    try:
        return ipaddress.IPv4Address(socket.inet_aton(candidate))
    except OSError:
        return None


class PinnedNetworkBackend(httpcore.AsyncNetworkBackend):
    """Connects to the guard-vetted IP while preserving the original TLS SNI."""

    def __init__(self, guard: SsrfGuard, delegate: httpcore.AsyncNetworkBackend) -> None:
        self._guard = guard
        self._delegate = delegate

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - required by httpcore
        local_address: str | None = None,
        socket_options: Iterable[SocketOption] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        pinned = await self._guard.resolve_pinned(host, port)
        return await self._delegate.connect_tcp(
            str(pinned),
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 - required by httpcore
        socket_options: Iterable[SocketOption] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        del path, timeout, socket_options
        raise httpcore.ConnectError("Unix sockets are not allowed for web sources.")

    async def sleep(self, seconds: float) -> None:
        await self._delegate.sleep(seconds)


def build_guarded_transport(guard: SsrfGuard) -> httpx.AsyncBaseTransport:
    """Build an httpx transport whose TCP connections go to validated IPs.

    httpx 0.28 does not expose ``network_backend`` in its transport constructor, so
    the pool's backend is replaced after construction. Both versions are pinned in
    ``requirements.txt``; revisit this if either library is upgraded.
    """
    transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0)
    pool = transport._pool
    delegate = pool._network_backend
    pool._network_backend = PinnedNetworkBackend(guard, delegate)
    return transport
