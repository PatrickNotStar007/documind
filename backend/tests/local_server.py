"""A threaded local HTTP server for crawler tests (no real internet access)."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class Route:
    body: bytes
    status: int = 200
    content_type: str | None = "text/html; charset=utf-8"
    headers: dict[str, str] = field(default_factory=dict)


class _Handler(BaseHTTPRequestHandler):
    routes: ClassVar[dict[str, Route]] = {}

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        route = self.routes.get(urlsplit(self.path).path)
        if route is None:
            route = Route(b"not found", status=404, content_type="text/plain")
        self.send_response(route.status)
        if route.content_type:
            self.send_header("Content-Type", route.content_type)
        for name, value in route.headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(route.body)))
        self.end_headers()
        self.wfile.write(route.body)

    def log_message(self, _format: str, *args: object) -> None:
        del args


class LocalServer:
    """A running local server with a path-to-response map."""

    def __init__(self) -> None:
        handler = type("_HandlerWithRoutes", (_Handler,), {"routes": {}})
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        self.handler: type[_Handler] = handler

    @property
    def base_url(self) -> str:
        address = self._httpd.server_address
        host = address[0]
        if isinstance(host, bytes):
            host = host.decode("ascii")
        return f"http://{host}:{address[1]}"

    def url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def route(
        self,
        path: str,
        body: str | bytes,
        *,
        status: int = 200,
        content_type: str | None = "text/html; charset=utf-8",
        headers: dict[str, str] | None = None,
    ) -> None:
        encoded = body.encode("utf-8") if isinstance(body, str) else body
        self.handler.routes[path] = Route(
            body=encoded,
            status=status,
            content_type=content_type,
            headers=headers or {},
        )

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)
