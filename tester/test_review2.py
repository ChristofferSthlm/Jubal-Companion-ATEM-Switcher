"""Non-finite samples, rise-only timing, and a floor that waits for real music."""

from __future__ import annotations

import json
import math
import random
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.engine import NOISE_FLOOR_DB, SILENCE_THRESHOLD, Engine, linear_to_db
from kameraklipp.settings import Settings
from kameraklipp.web import QuietHTTPServer, make_handler

from support import AppCase, get


def _feed(engine: Engine, start: float, seconds: float, level: float, step: float = 0.05) -> float:
    now = start
    end = start + seconds
    while now < end - 1e-9:
        nxt = min(end, now + step)
        engine.update_audio(nxt, level, nxt - now)
        now = nxt
    return now


def _waits(engine: Engine, now: float, count: int = 24) -> list[float]:
    found = []
    for _ in range(count):
        engine._schedule(now)
        found.append(engine.scheduled_wait)
    return found


class NonFiniteTests(AppCase):
    def test_bad_samples_do_not_burst_and_status_stays_json(self) -> None:
        settings = Settings()
        settings.interval_min = 8
        settings.interval_max = 25
        settings.audio_guided = True
        app = self.make(settings)
        engine = app.engine
        engine.set_autopilot(True, 0.0)
        now = 0.0
        cuts = []
        for bad in (float("nan"), float("inf"), float("-inf")):
            now += 0.05
            cut = engine.update_audio(now, bad, 0.05)
            if cut is not None:
                cuts.append(cut)
        # Long enough to pass the first wait. A poisoned clock then cuts on every block.
        while now < 30:
            now += 0.05
            cut = engine.update_audio(now, 0.02, 0.05)
            if cut is not None:
                cuts.append(cut)
        self.assertLessEqual(len(cuts), 4)
        self.assertTrue(math.isfinite(engine.envelope))
        self.assertTrue(math.isfinite(engine.baseline))
        self.assertTrue(math.isfinite(engine.level_15))
        self.assertIsNotNone(engine.wait_until)
        self.assertTrue(math.isfinite(engine.wait_until))
        for value in (float("nan"), float("inf"), float("-inf")):
            self.assertEqual(linear_to_db(value), -90.0)

        for bad in (float("nan"), float("inf"), float("-inf")):
            app.advance(0.05, bad)
        app.advance(0.05, 0.02)
        encoded = json.dumps(app.status(), allow_nan=False)
        self.assertNotIn("NaN", encoded)
        self.assertNotIn("Infinity", encoded)

        server = QuietHTTPServer(("127.0.0.1", 0), make_handler(app))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        status, body = get(server.server_address[1], "/api/status")
        self.assertEqual(status, 200)
        text = body.decode("utf-8")
        self.assertNotIn("NaN", text)
        self.assertNotIn("Infinity", text)
        payload = json.loads(text)
        for key in ("db", "peak_db", "baseline_db", "threshold_db"):
            self.assertTrue(math.isfinite(payload["meter"][key]))


class RiseTests(AppCase):
    def _engine(self) -> Engine:
        settings = Settings()
        settings.interval_min = 8
        settings.interval_max = 25
        settings.sensitivity = 100
        settings.audio_guided = True
        return Engine(settings, random.Random(1))

    def test_a_steady_bed_keeps_the_full_interval_whether_quiet_or_loud(self) -> None:
        for level in (10 ** (-40 / 20), 10 ** (-6 / 20)):
            engine = self._engine()
            now = _feed(engine, 0.0, 8.0, level)
            waits = _waits(engine, now)
            self.assertGreater(min(waits), 7.9)
            self.assertLess(max(waits), 25.1)
            self.assertLess(min(waits), 14)
            self.assertGreater(max(waits), 18)

    def test_an_unknown_level_does_not_shorten(self) -> None:
        engine = self._engine()
        waits = _waits(engine, 0.0)
        self.assertLess(min(waits), 14)
        self.assertGreater(max(waits), 18)

    def test_a_loud_chorus_after_a_quiet_verse_shortens_the_gap(self) -> None:
        engine = self._engine()
        quiet = 10 ** (-24 / 20)
        chorus = quiet * (10 ** (12 / 20))
        now = _feed(engine, 0.0, 16.0, quiet)
        now = _feed(engine, now, 1.0, chorus)
        engine._schedule(now)
        self.assertLessEqual(engine.scheduled_wait, 8.05)


class FloorWindowTests(AppCase):
    def _engine(self) -> Engine:
        settings = Settings()
        settings.interval_min = 4
        settings.interval_max = 4
        settings.audio_guided = True
        settings.sensitivity = 50
        return Engine(settings, random.Random(1))

    def test_no_recent_level_uses_the_old_absolute_floor(self) -> None:
        engine = self._engine()
        absolute = 0.08 - 0.06 * 0.5
        bed = 10 ** (-34 / 20)
        self.assertGreaterEqual(engine.peak_floor(), absolute - 1e-9)
        self.assertGreater(engine.peak_floor(), 10 ** (NOISE_FLOOR_DB / 20) * 2)
        self.assertFalse(engine.is_peak(bed))
        engine.set_autopilot(True, 0.0)
        cut = engine.update_audio(0.05, bed, 0.05)
        self.assertIsNone(cut)
        self.assertFalse(engine.is_peak(bed))

    def test_silence_for_fifteen_seconds_forgets_a_loud_passage(self) -> None:
        engine = self._engine()
        loud = 10 ** (-12 / 20)
        now = _feed(engine, 0.0, 20.0, loud)
        self.assertGreater(engine.level_15, loud * 0.5)
        now = _feed(engine, now, 15.0, 0.0)
        self.assertLess(engine.level_15, SILENCE_THRESHOLD)
        absolute = 0.08 - 0.06 * 0.5
        self.assertGreaterEqual(engine.peak_floor(), absolute - 1e-9)
        bed = 10 ** (-34 / 20)
        self.assertFalse(engine.is_peak(bed))

    def test_a_steady_quiet_bed_is_not_a_peak_in_the_first_three_seconds(self) -> None:
        engine = self._engine()
        bed = 10 ** (-34 / 20)
        now = 0.0
        while now < 3.0 - 1e-9:
            now += 0.05
            engine.update_audio(now, bed, 0.05)
            self.assertFalse(engine.is_peak(bed))

    def test_the_first_block_after_a_rest_is_not_logged_as_a_peak(self) -> None:
        engine = self._engine()
        now = _feed(engine, 0.0, 8.0, 0.2)
        now = _feed(engine, now, 15.0, 0.0)
        engine.set_autopilot(True, now)
        bed = 10 ** (-34 / 20)
        cut = engine.update_audio(now + 0.05, bed, 0.05)
        self.assertTrue(cut is None or cut.reason != "på volymtopp")
        self.assertFalse(engine.is_peak(bed))
