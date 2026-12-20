# Kameraklipp 1.0.2 — GPL-3.0-or-later. See LICENSE.

"""The control room: one web page and a small JSON API. No extra web framework."""

from __future__ import annotations

import io
import json
import math
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import segno

from kameraklipp.audio import list_input_devices
from kameraklipp.settings import _host, _port

PAGE = Path(__file__).resolve().parent.parent / "webb" / "index.html"
MAX_BODY = 65536


class QuietHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    block_on_close = False


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "Kameraklipp/1.0.2"

        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        def _dispatch(self, method: str) -> None:
            path = urlsplit(self.path).path
            try:
                if method == "GET" and path in ("/", "/index.html"):
                    self._page()
                elif method == "GET" and path == "/api/status":
                    self._json(200, app.status())
                elif method == "GET" and path == "/api/meter":
                    self._meter()
                elif method == "GET" and path == "/api/devices":
                    devices, error = list_input_devices()
                    self._json(200, {"devices": devices, "error": error})
                elif method == "GET" and path == "/qr.svg":
                    self._qr()
                elif method == "POST" and path == "/api/autopilot":
                    self._autopilot()
                elif method == "POST" and path == "/api/mode":
                    self._mode()
                elif method == "POST" and path == "/api/settings":
                    self._settings()
                elif method == "POST" and path == "/api/companion/test":
                    self._test()
                elif method == "POST" and path == "/api/shutdown":
                    self._shutdown()
                else:
                    self._json(404, {"ok": False, "error": "Sidan finns inte."})
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
            except Exception as exc:
                traceback.print_exc()
                app.log.event("fel", f"Fel i kontrollrummet: {exc}")
                self._json(500, {"ok": False, "error": "Något gick fel i appen."})

        def _page(self) -> None:
            if not PAGE.is_file():
                self._text(500, "Kontrollrummet saknas på disk.")
                return
            self._bytes(200, PAGE.read_bytes(), "text/html; charset=utf-8")

        def _qr(self) -> None:
            target = app.links().get("qr") or f"http://localhost:{app.port}"
            self._bytes(200, _svg(target), "image/svg+xml")

        def _meter(self) -> None:
            if not app.open_meter_client():
                self._json(503, {"ok": False, "error": "För många mätare är öppna."})
                return
            try:
                self.connection.settimeout(1.0)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                self.wfile.write(b"retry: 1000\n\n")
                self.wfile.flush()
                while not app._stopped.is_set():
                    frame = app.meter_frame()
                    payload = json.dumps(frame, ensure_ascii=False, allow_nan=False)
                    try:
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
                        break
                    if app._stopped.wait(0.04):
                        break
            finally:
                app.close_meter_client()
                self.close_connection = True

        def _autopilot(self) -> None:
            data = self._body()
            if "on" not in data or not isinstance(data["on"], bool):
                raise ValueError("Säg till om autopiloten ska vara på eller av.")
            self._json(200, app.set_autopilot(data["on"]))

        def _mode(self) -> None:
            data = self._body()
            mode = data.get("mode")
            confirm = data.get("confirm", False)
            if not isinstance(confirm, bool):
                raise ValueError("Bekräftelsen ska vara ja eller nej.")
            self._json(200, app.set_mode(mode, confirm=confirm))

        def _settings(self) -> None:
            fresh = app.update_settings(self._body())
            self._json(200, {"ok": True, "settings": fresh.to_dict()})

        def _test(self) -> None:
            data = self._body()
            host = _host(data.get("host", ""))
            port = _port(data.get("port", 0))
            self._json(200, app.test_companion(host, port))

        def _shutdown(self) -> None:
            data = self._body()
            confirm = data.get("confirm", False)
            if confirm is not True:
                raise ValueError("Bekräfta att programmet ska stängas av.")
            self._json(200, app.request_shutdown())

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length < 0 or length > MAX_BODY:
                raise ValueError("För stor begäran.")
            raw = self.rfile.read(length) if length else b""
            if not raw:
                raise ValueError("Tom begäran.")
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("Ogiltig JSON.") from exc
            if not isinstance(data, dict):
                raise ValueError("Begäran måste vara ett objekt.")
            return data

        def _json(self, status: int, payload: dict) -> None:
            try:
                body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
            except (ValueError, TypeError):
                body = json.dumps(_finite(payload), ensure_ascii=False, allow_nan=False).encode("utf-8")
            self._bytes(status, body, "application/json; charset=utf-8")

        def _text(self, status: int, message: str) -> None:
            self._bytes(status, message.encode("utf-8"), "text/plain; charset=utf-8")

        def _bytes(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args) -> None:
            return

    return Handler


def _finite(value):
    """Replace NaN and infinity so a status reply is always real JSON."""
    if isinstance(value, float):
        return value if math.isfinite(value) else 0.0
    if isinstance(value, dict):
        return {key: _finite(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_finite(item) for item in value]
    return value


def _svg(url: str) -> bytes:
    code = segno.make(url, error="m")
    buffer = io.BytesIO()
    # save() includes the SVG namespace, which an <img> needs in order to paint the code.
    code.save(buffer, kind="svg", scale=6, border=2, dark="#121519", light="#ffffff")
    return buffer.getvalue()
