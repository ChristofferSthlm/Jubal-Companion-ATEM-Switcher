"""A WAV file through the real app and the mock Companion."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.audio import write_example_wav
from kameraklipp.settings import Settings

from support import AppCase, post


def _run(case: AppCase, settings: Settings, mode: str) -> tuple[object, list[str], list[dict]]:
    wav = case.root / "exempel.wav"
    write_example_wav(wav, seconds=80, rate=8000)
    mock = case.mock_companion()
    app = case.make(settings, wav_path=wav, wav_channel=0, fast_wav=True, seed=7, port=0, press_timeout=1)
    app.start()
    if mode == "live":
        code, payload = post(app.port, "/api/mode", {"mode": "live", "confirm": True})
        case.assertEqual(code, 200)
        case.assertTrue(payload["ok"])
    code, payload = post(app.port, "/api/autopilot", {"on": True})
    case.assertTrue(payload["autopilot"])
    case.assertTrue(app.file_done.wait(30), "ljudfilen blev inte klar")
    _count, presses = mock.snapshot()
    posts = [press for press in presses if press["method"] == "POST"]
    lines = [entry["line"] for entry in app.log.recent(200)]
    return app, lines, posts


class SampleRunTests(AppCase):
    def test_repetition_logs_cuts_and_presses_nothing(self) -> None:
        _app, lines, posts = _run(self, Settings(), "repetition")
        would = [line for line in lines if "hade klippt till kamera" in line]
        self.assertGreaterEqual(len(would), 3)
        self.assertEqual(posts, [])
        self.assertTrue(any("på volymtopp" in line for line in would))

    def test_live_presses_once_per_cut_on_the_peaks(self) -> None:
        app, lines, posts = _run(self, Settings(), "live")
        cuts = [line for line in lines if "klipp till kamera" in line and "hade klippt" not in line and "gjordes inte om" not in line]
        self.assertGreaterEqual(len(cuts), 3)
        self.assertEqual(len(posts), len(cuts))
        allowed = {f"/api/location/1/0/{column}/press" for column in range(4)}
        paths = [press["path"] for press in posts]
        self.assertTrue(set(paths) <= allowed)
        for previous, current in zip(paths, paths[1:]):
            self.assertNotEqual(previous, current)
        for line in cuts:
            match = re.search(r"efter (\d+) s, på volymtopp", line)
            self.assertIsNotNone(match, line)
            seconds = int(match.group(1))
            self.assertGreaterEqual(seconds, 8)
            self.assertLessEqual(seconds, 26)
        self.assertTrue(app.engine.autopilot)
