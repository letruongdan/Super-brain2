"""The local page of ``brain dashboard``: it answers ``GET`` from this computer and hands out finished HTML only.

Who it keeps out: another web page that is open in the browser, and another account of this computer. The link that is
opened holds a code that works once, because other accounts may see the command line of a browser. It leads to an
address that only this browser was told. There is no cookie: a browser sends those to every port of the same host. A
program of the owner's own account can read the profile and the store anyway, so nothing here is meant to stop it.
"""

from __future__ import annotations

import hmac
import secrets
import socket
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from urllib.parse import parse_qs, urlsplit

from superbrain.core.incidents import log_failure

HOST = "127.0.0.1"
Show = Callable[[str, bool], str]
"""The page for a period and whether it refreshes itself."""


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self) -> None:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)  # Windows: no other program may share the port
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()

    def handle_error(self, request: object, client_address: object) -> None:
        log_failure("dashboard_connection")


class DashboardServer:
    def __init__(self, show: Show, *, periods: frozenset[str], first_period: str, csp: str) -> None:
        self._code: str | None = secrets.token_urlsafe(32)
        self._lock = threading.Lock()
        self._place = f"/{secrets.token_urlsafe(32)}/"
        self._show, self._periods, self._first_period, self._csp = show, periods, first_period, csp
        outer = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 10
            server_version, sys_version = "brain", ""

            def do_GET(self) -> None:  # noqa: N802 - the name http.server calls; it refuses every other method
                outer._answer(self)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                """The address is a secret, so nothing is logged."""

        self._http = _Server((HOST, 0), Handler)
        self._origin = f"{HOST}:{self._http.server_address[1]}"
        self._thread = threading.Thread(target=self._http.serve_forever, name="dashboard-web", daemon=True)

    @property
    def launch_url(self) -> str:
        return f"http://{self._origin}/open/{self._code}"

    def __enter__(self) -> DashboardServer:
        self._thread.start()
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, trace: TracebackType | None
    ) -> None:
        self._http.shutdown()
        self._http.server_close()
        self._thread.join(timeout=2.0)

    def _answer(self, request: BaseHTTPRequestHandler) -> None:
        if request.headers.get_all("Host") != [self._origin]:  # a name that a web page made lead here
            return self._send(request, 403, "Địa chỉ không đúng.")
        target = urlsplit(request.path)
        if target.path.startswith("/open/"):
            if self._use_code(target.path.removeprefix("/open/")):
                return self._send(request, 303, "", place=self._place)
            return self._send(request, 403, "Liên kết này đã dùng rồi. Hãy chạy lại lệnh brain dashboard.")
        if not hmac.compare_digest(target.path.encode(), self._place.encode()):
            return self._send(request, 404, "Không có trang này.")
        asked = parse_qs(target.query)
        period = asked.get("days", [self._first_period])[0]
        if period not in self._periods:
            return self._send(request, 404, "Không có trang này.")
        try:
            page = self._show(period, asked.get("live") != ["0"])
        except Exception:  # noqa: BLE001
            log_failure("dashboard_page")
            return self._send(request, 500, "Không dựng được trang. Xem nhật ký của brain.")
        self._send(request, 200, page, html=True)

    def _use_code(self, given: str) -> bool:
        with self._lock:
            right = self._code is not None and hmac.compare_digest(given.encode(), self._code.encode())
            if right:
                self._code = None
            return right

    def _send(
        self, request: BaseHTTPRequestHandler, status: int, text: str, *, html: bool = False, place: str | None = None
    ) -> None:
        body = text.encode("utf-8")
        request.send_response(status)
        for name, value in (
            ("Content-Type", f"text/{'html' if html else 'plain'}; charset=utf-8"), ("Content-Length", str(len(body))),
            ("Content-Security-Policy", self._csp), ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"), ("Cross-Origin-Resource-Policy", "same-origin"),
            ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
            *((("Location", place),) if place is not None else ()),
        ):
            request.send_header(name, value)
        request.end_headers()
        request.wfile.write(body)


__all__ = ["DashboardServer"]
