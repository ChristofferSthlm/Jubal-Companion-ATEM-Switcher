"""Fixes from the review of pull request 1."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.companion import press_button, test_connection
from kameraklipp.engine import Cut
from kameraklipp.settings import Settings, save_settings, settings_from_dict
from kameraklipp.__main__ import install_signals

from support import ROOT, AppCase


def quick() -> Settings:
    settings = Settings()
    settings.interval_min = 1
    settings.interval_max = 1
    settings.audio_guided = False
    return settings


class _Quiet(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return


def _serve(body: bytes, content_type: str = "text/plain") -> tuple[ThreadingHTTPServer, int]:
    class Handler(_Quiet):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


class ReviewTests(AppCase):
    def test_start_during_the_failure_log_does_not_restore_the_device_key(self) -> None:
        app = self.make()
        seen = {}
        original = app.log.event

        def wrapped(kind, display, file_extra=""):
            if "ljudet saknas" in display:
                seen["at_log"] = app._opened_key
                with app._lock:
                    app._opened_key = None
                    app.engine.autopilot = True
            return original(kind, display, file_extra)

        app.log.event = wrapped
        app._mark_device_lost("kabeln är borta", ("Mic", 0))
        self.assertEqual(seen["at_log"], ("Mic", 0))
        self.assertIsNone(app._opened_key)
        self.assertTrue(app.engine.autopilot)

    def test_start_without_an_open_device_does_not_arm_or_press(self) -> None:
        mock = self.mock_companion()
        app = self.make(quick(), port=0)
        app.start()
        app.set_mode("live", confirm=True)
        refused = app.set_autopilot(True)
        self.assertFalse(refused["ok"])
        self.assertFalse(refused["autopilot"])
        self.assertIn("ljudkälla", refused["error"])
        with app._lock:
            app.engine.set_autopilot(True, app.now)
        time.sleep(0.4)
        self.assertFalse(app.engine.autopilot)
        _count, presses = mock.snapshot()
        self.assertEqual([press for press in presses if press["method"] == "POST"], [])

    def test_silence_on_an_open_source_still_cuts(self) -> None:
        mock = self.mock_companion()
        app = self.make(quick(), wav_path=self.root / "fil.wav")
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.advance(1, 0.0)
        _count, presses = mock.snapshot()
        self.assertEqual(len([press for press in presses if press["method"] == "POST"]), 1)
        self.assertTrue(app.engine.autopilot)

    def test_companion_ignores_proxy_and_rejects_a_page_that_is_not_companion(self) -> None:
        mock = self.mock_companion()
        previous = {name: os.environ.get(name) for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")}
        os.environ["http_proxy"] = "http://127.0.0.1:1"
        os.environ["HTTP_PROXY"] = "http://127.0.0.1:1"
        os.environ["https_proxy"] = "http://127.0.0.1:1"
        os.environ["HTTPS_PROXY"] = "http://127.0.0.1:1"
        html, html_port = _serve(b"<html>not companion</html>", "text/html")
        weird, weird_port = _serve(b'{"ok": true}', "application/json")
        real, real_port = _serve(b'[{"id": "atem", "label": "ATEM"}]', "application/json")
        try:
            pressed = press_button("127.0.0.1", mock.port, 1, 0, 2, timeout=1)
            self.assertTrue(pressed.ok)
            self.assertFalse(test_connection("127.0.0.1", html_port, timeout=1).ok)
            self.assertFalse(test_connection("127.0.0.1", weird_port, timeout=1).ok)
            listed = test_connection("127.0.0.1", real_port, timeout=1)
            self.assertTrue(listed.ok)
            self.assertEqual(listed.detail, "ansluten")
        finally:
            for server in (html, weird, real):
                server.shutdown()
                server.server_close()
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def test_a_press_result_from_the_previous_session_is_ignored(self) -> None:
        mock = self.mock_companion("timeout")
        app = self.make(quick(), press_timeout=0.6)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.advance(1, 0.0, async_press=True)
        deadline = time.monotonic() + 2
        count = 0
        while time.monotonic() < deadline:
            count, _presses = mock.snapshot()
            if count:
                break
            time.sleep(0.01)
        self.assertGreaterEqual(count, 1)
        app.set_autopilot(False)
        app.set_autopilot(True)
        time.sleep(0.9)
        self.assertEqual(app.engine.failures, 0)
        self.assertIsNone(app.engine.companion_alert)
        self.assertTrue(app.engine.autopilot)
        self.assertTrue(any("nya omgången" in line for line in app.log.displays()))
        self.assertFalse(any("gjordes inte om" in line for line in app.log.displays()))

    def test_a_second_cut_does_not_wait_on_the_press_or_send_a_second_one(self) -> None:
        mock = self.mock_companion("timeout")
        app = self.make(quick(), press_timeout=0.5)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.advance(1, 0.2, async_press=True)
        started = time.monotonic()
        app.advance(3, 0.0, async_press=True)
        self.assertLess(time.monotonic() - started, 0.3)
        self.assertEqual(app.engine.lamp, "orange")
        self.assertTrue(app.engine.autopilot)
        time.sleep(0.8)
        _count, presses = mock.snapshot()
        posts = [press for press in presses if press["method"] == "POST"]
        self.assertEqual(len(posts), 1)

    def test_patches_do_not_overwrite_each_other(self) -> None:
        app = self.make()
        app.update_settings({"interval_min": 9})
        app.update_settings({"interval_max": 20})
        self.assertEqual(app.settings.interval_min, 9)
        self.assertEqual(app.settings.interval_max, 20)
        app.update_settings({"camera_enabled": {"index": 1, "enabled": False}})
        self.assertTrue(app.settings.cameras[0].enabled)
        self.assertFalse(app.settings.cameras[1].enabled)
        self.assertEqual(len(app.settings.cameras), 4)

    def test_nan_and_fractional_button_numbers_are_rejected(self) -> None:
        raw = Settings().to_dict()
        raw["interval_min"] = float("nan")
        with self.assertRaises(ValueError):
            settings_from_dict(raw)
        raw = Settings().to_dict()
        raw["interval_max"] = float("inf")
        with self.assertRaises(ValueError):
            settings_from_dict(raw)
        raw = Settings().to_dict()
        raw["cameras"][0]["column"] = 1.5
        with self.assertRaises(ValueError):
            settings_from_dict(raw)
        raw = Settings().to_dict()
        raw["cameras"][0]["page"] = "2"
        loaded = settings_from_dict(raw)
        self.assertEqual(loaded.cameras[0].page, 2)

    def test_logging_happens_after_the_app_lock_is_released(self) -> None:
        mock = self.mock_companion()
        app = self.make(quick(), press_timeout=1)
        original = app.log.event
        held = []

        def wrapped(kind, display, file_extra=""):
            held.append(app._lock.locked())
            return original(kind, display, file_extra)

        app.log.event = wrapped
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.advance(1, 0.0)
        self.assertTrue(held)
        self.assertFalse(any(held))
        _count, presses = mock.snapshot()
        self.assertEqual(len(presses), 1)

    def test_audio_thread_failure_stops_autopilot_before_the_log_line(self) -> None:
        app = self.make()
        app.engine.autopilot = True
        original = app.log.event
        seen = []

        def wrapped(kind, display, file_extra=""):
            seen.append(app.engine.autopilot)
            return original(kind, display, file_extra)

        app.log.event = wrapped
        app._audio_thread_failed(RuntimeError("boom"))
        self.assertEqual(seen, [False])
        self.assertFalse(app.engine.autopilot)

    def test_settings_save_fsyncs_the_file_and_the_directory(self) -> None:
        import kameraklipp.settings as settings_module

        calls = []
        real = settings_module.os.fsync

        def spy(fd):
            calls.append(fd)
            return real(fd)

        settings_module.os.fsync = spy
        try:
            save_settings(Settings(), self.root / "installningar.json")
        finally:
            settings_module.os.fsync = real
        self.assertGreaterEqual(len(calls), 2)

    def test_sighup_requests_the_same_shutdown_as_sigterm(self) -> None:
        app = self.make()
        previous = signal.getsignal(signal.SIGHUP)
        try:
            install_signals(app)
            os.kill(os.getpid(), signal.SIGHUP)
            self.assertTrue(app._sigterm)
        finally:
            signal.signal(signal.SIGHUP, previous)

    def test_start_script_reinstalls_a_broken_venv_and_waits(self) -> None:
        script = self.root / "Starta.command"
        script.write_text((ROOT / "Starta.command").read_text(encoding="utf-8"), encoding="utf-8")
        (self.root / "requirements.txt").write_text("", encoding="utf-8")
        bindir = self.root / ".venv" / "bin"
        bindir.mkdir(parents=True)
        python = bindir / "python"
        python.write_text(
            "#!/bin/bash\n"
            'if [[ "$*" == *"import kameraklipp"* ]]; then\n'
            "  exit 1\n"
            "fi\n"
            "exit 0\n",
            encoding="utf-8",
        )
        python.chmod(0o755)
        env = os.environ.copy()
        env["HOME"] = str(self.root)
        result = subprocess.run(
            ["bash", str(script)],
            input="\n",
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
            env=env,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ofullständig", result.stdout)
        self.assertIn("retur", result.stdout)

    def test_guide_mentions_local_name_grace_and_chmod(self) -> None:
        text = (ROOT / "LÄS-MIG.md").read_text(encoding="utf-8")
        self.assertIn(".local", text)
        self.assertIn("2 sekunder", text)
        self.assertIn("chmod +x Starta.command", text)

    def test_stale_session_constant_is_what_the_worker_compares(self) -> None:
        mock = self.mock_companion()
        app = self.make(quick(), press_timeout=1)
        app.set_mode("live", confirm=True)
        app._session = 4
        app.engine.autopilot = True
        app._press_inflight = True
        cut = Cut(number=1, name="Kamera 1", page=1, row=0, column=0, seconds_since_previous=1, reason="på tid")
        app._press_job(cut, "127.0.0.1", mock.port, 1, 0, 0, 1, 4)
        _count, presses = mock.snapshot()
        self.assertEqual(len([press for press in presses if press["method"] == "POST"]), 1)
        self.assertTrue(app.engine.companion_ok)
        app._press_inflight = True
        app._session = 5
        app._press_job(cut, "127.0.0.1", mock.port, 1, 0, 0, 1, 4)
        self.assertFalse(app._press_inflight)
        self.assertTrue(any("nya omgången" in line or "slogs av innan" in line for line in app.log.displays()))
