"""SSRF guard: URL policy, IP ranges and connection pinning."""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from typing import Any, cast

import httpcore
import pytest

from app.domain.errors import AppError, ErrorCode
from app.infrastructure.ssrf import PinnedNetworkBackend, SsrfGuard, is_forbidden_ip

PUBLIC = "93.184.216.34"


class StaticResolver:
    def __init__(self, answers: dict[str, Sequence[str]]) -> None:
        self._answers = answers
        self.calls = 0

    async def __call__(self, host: str, port: int) -> Sequence[str]:
        self.calls += 1
        return self._answers.get(host, [])


class RecordingBackend(httpcore.AsyncNetworkBackend):
    def __init__(self) -> None:
        self.hosts: list[str] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 - mirrors httpcore
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        del port, timeout, local_address, socket_options
        self.hosts.append(host)
        return cast(httpcore.AsyncNetworkStream, object())

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 - mirrors httpcore
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        raise AssertionError(f"unexpected unix socket: {path} {timeout} {socket_options}")

    async def sleep(self, seconds: float) -> None:
        del seconds


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "127.1.2.3",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "0.0.0.0",  # noqa: S104 - asserted as blocked, not bound
        "224.0.0.1",
        "240.0.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "::ffff:127.0.0.1",
        "64:ff9b::a9fe:a9fe",
        "64:ff9b:1::1",
        "2002:7f00:1::",
        "2001::1",
    ],
)
def test_forbidden_addresses_include_private_and_metadata_ranges(address: str) -> None:
    assert is_forbidden_ip(ipaddress.ip_address(address)) is True


@pytest.mark.parametrize("address", [PUBLIC, "2606:4700:4700::1111", "2001:4860:4860::8888"])
def test_public_addresses_are_allowed(address: str) -> None:
    assert is_forbidden_ip(ipaddress.ip_address(address)) is False


async def test_public_host_is_resolved_and_allowed() -> None:
    guard = SsrfGuard(resolver=StaticResolver({"docs.example": [PUBLIC]}))

    assert str(await guard.resolve_pinned("docs.example", 443)) == PUBLIC


async def test_ip_literal_is_validated_without_dns() -> None:
    resolver = StaticResolver({})
    guard = SsrfGuard(resolver=resolver)

    assert str(await guard.resolve_pinned(PUBLIC, 443)) == PUBLIC
    assert resolver.calls == 0


async def test_every_resolved_address_is_checked() -> None:
    guard = SsrfGuard(resolver=StaticResolver({"docs.example": [PUBLIC, "127.0.0.1"]}))

    with pytest.raises(AppError) as exc_info:
        await guard.resolve_pinned("docs.example", 443)

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED


@pytest.mark.parametrize(
    "host",
    [
        "2130706433",  # decimal 127.0.0.1
        "3232235521",  # decimal 192.168.0.1
        "0177.0.0.1",  # octal
        "0x7f000001",  # hexadecimal
        "0x7f.0.0.1",  # mixed hexadecimal
        "127.1",  # short form
        "017700000001",  # octal integer
    ],
)
async def test_legacy_numeric_ipv4_forms_are_parsed_and_blocked(host: str) -> None:
    resolver = StaticResolver({})
    guard = SsrfGuard(resolver=resolver)

    with pytest.raises(AppError) as exc_info:
        await guard.resolve_pinned(host, 80)

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED
    # The literal is recognised, so DNS is not consulted at all.
    assert resolver.calls == 0


async def test_loopback_is_blocked_by_default() -> None:
    guard = SsrfGuard(resolver=StaticResolver({"localhost": ["127.0.0.1"]}))

    with pytest.raises(AppError) as exc_info:
        await guard.resolve_pinned("localhost", 80)

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED


async def test_test_seam_allows_a_local_server_only_when_explicit() -> None:
    guard = SsrfGuard(
        resolver=StaticResolver({"localhost": ["127.0.0.1"]}),
        allowed_ips={"127.0.0.1"},
    )

    assert str(await guard.resolve_pinned("localhost", 80)) == "127.0.0.1"


async def test_unresolvable_host_is_a_fetch_error() -> None:
    guard = SsrfGuard(resolver=StaticResolver({}))

    with pytest.raises(AppError) as exc_info:
        await guard.resolve_pinned("missing.example", 443)

    assert exc_info.value.code is ErrorCode.SOURCE_FETCH_FAILED


@pytest.mark.parametrize(
    "url",
    [
        "ftp://docs.example/guide",
        "file:///etc/passwd",
        "https://user:secret@docs.example/guide",
        "https:///guide",
        "https://docs.example:99999/guide",
    ],
)
def test_invalid_urls_are_rejected(url: str) -> None:
    guard = SsrfGuard(resolver=StaticResolver({}))

    with pytest.raises(AppError) as exc_info:
        guard.validate_url(url)

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED


async def test_pinned_backend_connects_to_the_validated_ip() -> None:
    guard = SsrfGuard(resolver=StaticResolver({"docs.example": [PUBLIC]}))
    delegate = RecordingBackend()
    backend = PinnedNetworkBackend(guard, delegate)

    await backend.connect_tcp("docs.example", 443)

    assert delegate.hosts == [PUBLIC]


async def test_pinned_backend_rejects_a_rebound_private_answer() -> None:
    resolver = StaticResolver({"docs.example": ["127.0.0.1"]})
    delegate = RecordingBackend()
    backend = PinnedNetworkBackend(SsrfGuard(resolver=resolver), delegate)

    with pytest.raises(AppError) as exc_info:
        await backend.connect_tcp("docs.example", 443)

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED
    assert delegate.hosts == []


class ChangingResolver:
    """Answers public first and private later, like a rebinding DNS server."""

    def __init__(self, answers: Sequence[Sequence[str]]) -> None:
        self._answers = list(answers)
        self.calls = 0

    async def __call__(self, host: str, port: int) -> Sequence[str]:
        del host, port
        answer = self._answers[min(self.calls, len(self._answers) - 1)]
        self.calls += 1
        return answer


async def test_each_connection_resolves_and_checks_the_address_again() -> None:
    resolver = ChangingResolver([[PUBLIC], ["127.0.0.1"]])
    delegate = RecordingBackend()
    backend = PinnedNetworkBackend(SsrfGuard(resolver=resolver), delegate)

    await backend.connect_tcp("docs.example", 443)
    with pytest.raises(AppError) as exc_info:
        await backend.connect_tcp("docs.example", 443)

    assert exc_info.value.code is ErrorCode.URL_NOT_ALLOWED
    assert delegate.hosts == [PUBLIC]
    assert resolver.calls == 2


async def test_pinned_backend_rejects_unix_sockets() -> None:
    backend = PinnedNetworkBackend(
        SsrfGuard(resolver=StaticResolver({})),
        RecordingBackend(),
    )

    with pytest.raises(httpcore.ConnectError):
        await backend.connect_unix_socket("/var/run/docker.sock")
