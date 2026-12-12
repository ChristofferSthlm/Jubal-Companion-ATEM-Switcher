"""Companion is one POST, with a short timeout, and failures are not retried."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.companion import press_button, test_connection
from kameraklipp.settings import Camera, Settings

from support import AppCase


def quick(settings: Settings | None = None) -> Settings:
    settings = settings or Settings()
    settings.interval_min = 1
    settings.interval_max = 1
    settings.audio_guided = False
    return settings


class CompanionTests(AppCase):
    def test_live_posts_the_configured_button_once(self) -> None:
        mock = self.mock_companion()
        settings = quick()
        settings.cameras = [Camera("Scen, vidvinkel", page=2, row=3, column=4, enabled=True)]
        app = self.make(settings, press_timeout=1)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.advance(1, 0.0)
        count, presses = mock.snapshot()
        posts = [press for press in presses if press["method"] == "POST"]
        self.assertEqual(count, 1)
        self.assertEqual(posts[0]["path"], "/api/location/2/3/4/press")
        self.assertEqual(posts[0]["page"], 2)
        self.assertEqual(posts[0]["row"], 3)
        self.assertEqual(posts[0]["column"], 4)
        self.assertTrue(any("klipp till kamera 1 efter 1 s, på tid" in line for line in app.log.displays()))

    def test_repetition_sends_nothing(self) -> None:
        mock = self.mock_companion()
        app = self.make(quick(), press_timeout=1)
        app.set_autopilot(True)
        app.advance(1, 0.0)
        app.advance(1, 0.0)
        count, _presses = mock.snapshot()
        self.assertEqual(count, 0)
        self.assertGreaterEqual(len(self.phrases(app, "hade klippt till kamera")), 2)
        self.assertEqual(self.phrases(app, "klipp till kamera"), [])

    def test_off_sends_nothing_and_logs_no_cut(self) -> None:
        mock = self.mock_companion()
        app = self.make(quick(), press_timeout=1)
        app.set_mode("live", confirm=True)
        app.advance(5, 0.0)
        count, _presses = mock.snapshot()
        self.assertEqual(count, 0)
        self.assertEqual(self.phrases(app, "hade klippt"), [])
        self.assertEqual(self.phrases(app, "klipp till kamera"), [])
        self.assertFalse(app.engine.autopilot)

    def test_a_failed_cut_is_not_retried(self) -> None:
        mock = self.mock_companion("500")
        app = self.make(quick(), press_timeout=1)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.advance(1, 0.0)
        app.advance(0.2, 0.0)
        count, _presses = mock.snapshot()
        self.assertEqual(count, 1)
        self.assertTrue(app.engine.autopilot)
        self.assertTrue(any("gjordes inte om" in line for line in app.log.displays()))
        self.assertEqual(self.phrases(app, "klipp till kamera"), [])

    def test_two_failures_stop_the_autopilot_and_then_nothing_is_pressed(self) -> None:
        mock = self.mock_companion("500")
        app = self.make(quick(), press_timeout=1)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.advance(1, 0.0)
        app.advance(1, 0.0)
        app.advance(5, 0.0)
        count, _presses = mock.snapshot()
        self.assertEqual(count, 2)
        self.assertFalse(app.engine.autopilot)
        self.assertIn("Companion svarar inte", app.engine.banner())
        self.assertTrue(any("Inga fler tryck" in line for line in app.log.displays()))

    def test_204_is_an_error_and_is_not_retried(self) -> None:
        mock = self.mock_companion("204")
        app = self.make(quick(), press_timeout=1)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.advance(1, 0.0)
        app.advance(0.2, 0.0)
        count, _presses = mock.snapshot()
        self.assertEqual(count, 1)
        self.assertTrue(any("204 No control" in line for line in app.log.displays()))

    def test_timeout_is_one_attempt(self) -> None:
        mock = self.mock_companion("timeout")
        app = self.make(quick(), press_timeout=0.2)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        started = time.monotonic()
        app.advance(1, 0.0)
        elapsed = time.monotonic() - started
        count, _presses = mock.snapshot()
        self.assertEqual(count, 1)
        self.assertLess(elapsed, 1.0)
        self.assertTrue(any("svarade inte" in line for line in app.log.displays()))

    def test_switching_away_from_live_before_the_press_sends_nothing(self) -> None:
        mock = self.mock_companion()
        app = self.make(quick(), press_timeout=1)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)

        def leave_live(_app) -> None:
            _app.set_mode("repetition", confirm=False)

        app.before_press = leave_live
        app.advance(1, 0.0)
        count, _presses = mock.snapshot()
        self.assertEqual(count, 0)
        self.assertTrue(self.phrases(app, "hade klippt till kamera"))

    def test_shutdown_and_quit_do_not_press(self) -> None:
        mock = self.mock_companion()
        app = self.make(quick(), press_timeout=1)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        app.shutdown()
        app.advance(2, 0.0)
        count, _presses = mock.snapshot()
        self.assertEqual(count, 0)
        fresh = self.make(quick(), press_timeout=1)
        fresh.set_mode("live", confirm=True)
        fresh.note_sigint()
        fresh._on_ctrl_c(interactive=False)
        self.assertFalse(fresh._stopped.is_set())
        fresh.note_sigint()
        fresh._on_ctrl_c(interactive=False)
        self.assertTrue(fresh._stopped.is_set())

    def test_client_talks_to_the_mock_directly(self) -> None:
        mock = self.mock_companion()
        result = press_button("127.0.0.1", mock.port, 1, 0, 2, timeout=1)
        self.assertTrue(result.ok)
        self.assertEqual(result.detail, "ok")
        _count, presses = mock.snapshot()
        self.assertEqual(presses[-1]["path"], "/api/location/1/0/2/press")
        self.assertEqual(presses[-1]["method"], "POST")
        connected = test_connection("127.0.0.1", mock.port, timeout=1)
        self.assertTrue(connected.ok)
        _count, presses = mock.snapshot()
        self.assertEqual(presses[-1]["path"], "/api/connections")
        self.assertEqual(presses[-1]["method"], "GET")

    def test_consecutive_presses_use_different_configured_buttons(self) -> None:
        mock = self.mock_companion()
        settings = quick()
        settings.cameras = [
            Camera("Ett", page=1, row=0, column=0, enabled=True),
            Camera("Två", page=1, row=0, column=5, enabled=True),
        ]
        app = self.make(settings, seed=1, press_timeout=1)
        app.set_mode("live", confirm=True)
        app.set_autopilot(True)
        for _ in range(6):
            app.advance(1, 0.0)
        _count, presses = mock.snapshot()
        paths = [press["path"] for press in presses if press["method"] == "POST"]
        self.assertEqual(len(paths), 6)
        allowed = {"/api/location/1/0/0/press", "/api/location/1/0/5/press"}
        self.assertTrue(set(paths) <= allowed)
        for previous, current in zip(paths, paths[1:]):
            self.assertNotEqual(previous, current)
