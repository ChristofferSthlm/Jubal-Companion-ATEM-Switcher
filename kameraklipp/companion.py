# Kameraklipp 1.0 — GPL-3.0-or-later. See LICENSE.

"""One HTTP call to Bitfocus Companion, and a mock that stands in for it during tests.

The app never talks to the video mixer. A press is a single POST with a short
timeout. Nothing in this module tries the same press again.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import error, request

DEFAULT_TIMEOUT = 1.5
_PRESS_PATH = re.compile(r"^/api/location/(\d+)/(\d+)/(\d+)/press$")
# Ignore http_proxy. Companion is on this machine, and a proxy must not see the presses.
_OPENER = request.build_opener(request.ProxyHandler({}))


@dataclass
class PressResult:
    ok: bool
    status: int | None
    detail: str


def press_button(host: str, port: int, page: int, row: int, column: int, timeout: float = DEFAULT_TIMEOUT) -> PressResult:
    """Press one Companion button. Exactly one attempt."""
    url = f"http://{host}:{int(port)}/api/location/{int(page)}/{int(row)}/{int(column)}/press"
    call = request.Request(
        url,
        data=b"",
        method="POST",
        headers={"Content-Type": "text/plain; charset=utf-8"},
    )
    return _open(call, timeout, kind="press")


def test_connection(host: str, port: int, timeout: float = DEFAULT_TIMEOUT) -> PressResult:
    """Ask Companion for its connection list. Exactly one attempt. Does not press a button."""
    url = f"http://{host}:{int(port)}/api/connections"
    call = request.Request(url, method="GET")
    return _open(call, timeout, kind="connections")


def _open(call: request.Request, timeout: float, kind: str) -> PressResult:
    try:
        with _OPENER.open(call, timeout=timeout) as response:
            status = getattr(response, "status", None)
            body = response.read(8192).decode("utf-8", "replace").strip()
    except error.HTTPError as exc:
        return PressResult(False, exc.code, f"HTTP {exc.code}")
    except Exception:
        return PressResult(False, None, "Companion svarade inte")
    if status == 204 or "no control" in body.lower():
        return PressResult(False, status, "204 No control")
    if kind == "press" and status == 200 and body == "ok":
        return PressResult(True, 200, "ok")
    if kind == "connections" and status == 200 and _looks_like_connections(body):
        return PressResult(True, 200, "ansluten")
    if kind == "connections":
        return PressResult(False, status, "Svaret kom inte från Companion")
    return PressResult(False, status, body or f"HTTP {status}")


def _looks_like_connections(body: str) -> bool:
    """Companion 5.1 answers GET /api/connections with a JSON list of connection objects."""
    try:
        payload = json.loads(body) if body else None
    except json.JSONDecodeError:
        return False
    if not isinstance(payload, list):
        return False
    for item in payload:
        if not isinstance(item, dict) or "id" not in item or "label" not in item:
            return False
    return True


class MockCompanion:
    """A tiny Companion stand-in. It records every press and never touches a mixer."""

    def __init__(self, mode: str = "ok"):
        if mode not in ("ok", "204", "500", "timeout"):
            raise ValueError(mode)
        self.mode = mode
        self.presses: list[dict] = []
        self.request_count = 0
        self.port: int | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def start(self) -> int:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
        server.mock = self  # type: ignore[attr-defined]
        self._httpd = server
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, name="mock-companion", daemon=True).start()
        return self.port

    def stop(self) -> None:
        self._stop.set()
        server = self._httpd
        self._httpd = None
        if server is not None:
            server.shutdown()
            server.server_close()

    def record(self, entry: dict) -> None:
        with self._lock:
            self.request_count += 1
            self.presses.append(entry)

    def snapshot(self) -> tuple[int, list[dict]]:
        with self._lock:
            return self.request_count, list(self.presses)


class _MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        self.server.mock.record({"method": "GET", "path": path})  # type: ignore[attr-defined]
        if path == "/api/connections":
            body = b"[]"
            self._send(200, body, "application/json")
            return
        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length:
            self.rfile.read(length)
        match = _PRESS_PATH.fullmatch(path)
        mock: MockCompanion = self.server.mock  # type: ignore[attr-defined]
        entry = {"method": "POST", "path": path}
        if match:
            entry["page"] = int(match.group(1))
            entry["row"] = int(match.group(2))
            entry["column"] = int(match.group(3))
        mock.record(entry)
        if mock.mode == "timeout":
            # Stay quiet until the client gives up, but wake as soon as the test stops us.
            for _ in range(40):
                if mock._stop.wait(0.05):
                    break
            return
        if mock.mode == "204":
            self._send(204, b"", "text/plain")
            return
        if mock.mode == "500":
            self._send(500, b"error", "text/plain")
            return
        if match is None:
            self._send(404, b"not found", "text/plain")
            return
        self._send(200, b"ok", "text/plain")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:
        return
