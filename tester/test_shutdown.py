"""POST /api/shutdown stops the app without hanging HTTP or meter streams."""

from __future__ import annotations

import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import AppCase, get, post


class ShutdownTests(AppCase):
    def test_shutdown_returns_at_once_and_stops_cleanly(self) -> None:
        app = self.make(port=0)
        app.start()
        meter = urllib.request.urlopen(f"http://127.0.0.1:{app.port}/api/meter", timeout=2)
        seen = {"ok": False}

        def reader() -> None:
            try:
                meter.read(64)
                seen["ok"] = True
            except Exception:
                seen["ok"] = True

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        time.sleep(0.1)
        started = time.monotonic()
        code, payload = post(app.port, "/api/shutdown", {"confirm": True})
        self.assertEqual(code, 200)
        self.assertEqual(payload, {"ok": True, "stopping": True})
        self.assertLess(time.monotonic() - started, 1.5)
        deadline = time.monotonic() + 3
        while not app._stopped.is_set() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(app._stopped.is_set())
        self.assertFalse(app.engine.autopilot)
        self.assertTrue(any("Avslutas från webbsidan." in line for line in app.log.displays()))
        thread.join(timeout=2)
        meter.close()
        self.assertTrue(seen["ok"] or not thread.is_alive())
        http = app._http_thread
        if http is not None:
            http.join(timeout=2)
            self.assertFalse(http.is_alive())

    def test_shutdown_from_the_web_lets_wait_return(self) -> None:
        app = self.make(port=0)
        app.start()
        finished = {"ok": False}

        def waiter() -> None:
            app.wait_until_stopped()
            finished["ok"] = True

        thread = threading.Thread(target=waiter, daemon=True)
        thread.start()
        code, payload = post(app.port, "/api/shutdown", {"confirm": True})
        self.assertEqual(code, 200)
        self.assertTrue(payload["stopping"])
        thread.join(timeout=3)
        self.assertTrue(finished["ok"])
        self.assertFalse(thread.is_alive())

    def test_shutdown_without_confirm_is_rejected(self) -> None:
        app = self.make(port=0)
        app.start()
        code, payload = post(app.port, "/api/shutdown", {})
        self.assertEqual(code, 400)
        self.assertFalse(payload.get("ok", True))
        self.assertFalse(app._stopped.is_set())
        code, payload = post(app.port, "/api/shutdown", {"confirm": False})
        self.assertEqual(code, 400)
        self.assertFalse(app._stopped.is_set())
        status, body = get(app.port, "/api/status")
        self.assertEqual(status, 200)
        self.assertIn(b"1.0.2", body)
