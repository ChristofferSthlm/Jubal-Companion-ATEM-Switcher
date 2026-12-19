"""Live meter frames over Server-Sent Events, and a shutdown that does not hang."""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import AppCase


def _read_frames(port: int, count: int, timeout: float = 2.0) -> list[dict]:
    response = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/meter", timeout=timeout)
    frames: list[dict] = []
    deadline = time.monotonic() + timeout
    buffer = b""
    try:
        while len(frames) < count and time.monotonic() < deadline:
            chunk = response.read(128)
            if not chunk:
                break
            buffer += chunk
            while b"\n\n" in buffer:
                raw, buffer = buffer.split(b"\n\n", 1)
                for line in raw.split(b"\n"):
                    if line.startswith(b"data: "):
                        frames.append(json.loads(line[6:].decode("utf-8")))
    finally:
        response.close()
    return frames


class MeterStreamTests(AppCase):
    def test_meter_stream_sends_frames_faster_than_status_polling(self) -> None:
        app = self.make(port=0)
        app.start()
        started = time.monotonic()
        frames = _read_frames(app.port, 8, timeout=2.0)
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(len(frames), 8)
        self.assertLess(elapsed, 1.2)
        for key in ("db", "peak_db", "baseline_db", "threshold_db", "is_peak"):
            self.assertIn(key, frames[-1])

    def test_a_peak_between_frames_is_not_dropped(self) -> None:
        app = self.make(port=0)
        app.start()
        stop = threading.Event()

        def feed() -> None:
            while not stop.is_set():
                app.advance(0.05, 0.02)
                app.advance(0.05, 0.85)
                app.advance(0.05, 0.02)
                time.sleep(0.01)

        thread = threading.Thread(target=feed, daemon=True)
        thread.start()
        try:
            frames = _read_frames(app.port, 12, timeout=2.0)
        finally:
            stop.set()
            thread.join(timeout=1)
        self.assertTrue(any(frame["peak_db"] > frame["db"] + 3 for frame in frames))

    def test_too_many_meter_clients_are_refused(self) -> None:
        app = self.make(port=0)
        app.start()
        held = []
        try:
            for _ in range(4):
                held.append(urllib.request.urlopen(f"http://127.0.0.1:{app.port}/api/meter", timeout=2))
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(f"http://127.0.0.1:{app.port}/api/meter", timeout=2)
            self.assertEqual(caught.exception.code, 503)
        finally:
            for response in held:
                response.close()

    def test_shutdown_does_not_wait_on_an_open_meter_stream(self) -> None:
        app = self.make(port=0)
        app.start()
        response = urllib.request.urlopen(f"http://127.0.0.1:{app.port}/api/meter", timeout=2)
        seen = {"ok": False}

        def reader() -> None:
            try:
                response.read(64)
                seen["ok"] = True
            except Exception:
                seen["ok"] = True

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        time.sleep(0.1)
        started = time.monotonic()
        app.shutdown()
        self.assertLess(time.monotonic() - started, 2.5)
        thread.join(timeout=2)
        response.close()
        self.assertTrue(seen["ok"] or not thread.is_alive())
