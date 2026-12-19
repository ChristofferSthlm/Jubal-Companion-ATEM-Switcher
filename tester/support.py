"""Shared helpers for the Kameraklipp tests."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["KAMERAKLIPP_QUIET"] = "1"

from kameraklipp.app import App  # noqa: E402
from kameraklipp.companion import MockCompanion  # noqa: E402
from kameraklipp.settings import Settings  # noqa: E402


class AppCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.mock: MockCompanion | None = None

    def make(self, settings: Settings | None = None, **kwargs) -> App:
        if self.mock is not None and "companion_override" not in kwargs:
            kwargs["companion_override"] = ("127.0.0.1", self.mock.port)
        app = App(
            settings=settings,
            settings_file=self.root / "installningar.json",
            log_directory=self.root / "logg",
            **kwargs,
        )
        self.addCleanup(app.shutdown)
        return app

    def mock_companion(self, mode: str = "ok") -> MockCompanion:
        self.mock = MockCompanion(mode)
        self.addCleanup(self.mock.stop)
        self.mock.start()
        return self.mock

    def phrases(self, app: App, text: str) -> list[str]:
        return [line for line in app.log.displays() if text in line]


def post(port: int, path: str, payload: dict, timeout: float = 3) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    call = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(call, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8")
        return exc.code, json.loads(body) if body else {}


def get(port: int, path: str, timeout: float = 3) -> tuple[int, bytes]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=timeout) as response:
        return response.status, response.read()
