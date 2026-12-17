"""Cut timing, peaks, the on/off gate, and the signal lamp."""

from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.engine import RED_AFTER_SECONDS, Engine
from kameraklipp.settings import Settings, default_cameras

from support import AppCase


def feed(engine: Engine, start: float, end: float, level: float, step: float = 0.05):
    now = start
    cuts = []
    while now < end - 1e-9:
        nxt = min(end, now + step)
        cut = engine.update_audio(nxt, level, nxt - now)
        now = nxt
        if cut is not None:
            cuts.append((now, cut))
    return now, cuts


class EngineTests(AppCase):
    def settings(self, **changes) -> Settings:
        settings = Settings()
        for key, value in changes.items():
            setattr(settings, key, value)
        return settings

    def test_time_mode_stays_inside_min_and_max(self) -> None:
        settings = self.settings(interval_min=8, interval_max=25, audio_guided=False)
        engine = Engine(settings, random.Random(1))
        engine.set_autopilot(True, 0)
        now = 0.0
        gaps = []
        for _ in range(12):
            wait = engine.scheduled_wait
            now += wait
            cut = engine.update_audio(now, 0.0, wait)
            self.assertIsNotNone(cut)
            gaps.append(cut.seconds_since_previous)
        self.assertEqual(len(gaps), 12)
        for gap in gaps:
            self.assertGreaterEqual(gap, 8)
            self.assertLessEqual(gap, 25)

    def test_a_steady_level_does_not_collapse_the_interval(self) -> None:
        # Shortening follows a rise over the last 15 s, not how loud a steady bed is.
        for level in (0.02, 0.9):
            gaps = self._gaps(level=level, seed=3)
            self.assertGreater(max(gaps), 18)
            for gap in gaps:
                self.assertGreaterEqual(gap, 8)
                self.assertLessEqual(gap, 25 + 2.2)

    def _gaps(self, level: float, seed: int) -> list[float]:
        settings = self.settings(interval_min=8, interval_max=25, sensitivity=100, audio_guided=True)
        engine = Engine(settings, random.Random(seed))
        now = 0.0
        for _ in range(40):
            now += 0.05
            engine.update_audio(now, level, 0.05)
        engine.set_autopilot(True, now)
        gaps = []
        while len(gaps) < 6:
            now += 0.05
            cut = engine.update_audio(now, level, 0.05)
            if cut is not None:
                gaps.append(cut.seconds_since_previous)
        return gaps

    def test_a_peak_during_the_wait_does_not_cut(self) -> None:
        engine = Engine(self.settings(interval_min=4, interval_max=4, audio_guided=True), random.Random(1))
        engine.set_autopilot(True, 0)
        now = 0.0
        reasons = []
        while now < 6.3:
            now += 0.05
            level = 0.9 if 1.95 < now <= 2.05 else 0.02
            cut = engine.update_audio(now, level, 0.05)
            if cut is not None:
                reasons.append((now, cut.reason))
        self.assertEqual(len(reasons), 1)
        self.assertGreater(reasons[0][0], 5.5)
        self.assertLess(reasons[0][0], 6.3)
        self.assertEqual(reasons[0][1], "på tid")

    def test_cut_lands_on_the_next_peak_inside_the_grace(self) -> None:
        engine = Engine(self.settings(interval_min=4, interval_max=4, audio_guided=True), random.Random(1))
        engine.set_autopilot(True, 0)
        now, cuts = feed(engine, 0, 4.5, 0.02)
        self.assertEqual(cuts, [])
        cut = engine.update_audio(now + 0.05, 0.9, 0.05)
        self.assertIsNotNone(cut)
        self.assertEqual(cut.reason, "på volymtopp")
        self.assertGreater(cut.seconds_since_previous, 4)
        self.assertLess(cut.seconds_since_previous, 5)

    def test_no_peak_cuts_on_time_after_the_grace(self) -> None:
        engine = Engine(self.settings(interval_min=4, interval_max=4, audio_guided=True), random.Random(1))
        engine.set_autopilot(True, 0)
        _now, cuts = feed(engine, 0, 6.3, 0.02)
        self.assertEqual(len(cuts), 1)
        self.assertEqual(cuts[0][1].reason, "på tid")
        self.assertGreater(cuts[0][0], 5.9)
        self.assertLess(cuts[0][0], 6.3)

    def test_audio_guidance_off_ignores_peaks(self) -> None:
        engine = Engine(self.settings(interval_min=2, interval_max=2, audio_guided=False), random.Random(1))
        engine.set_autopilot(True, 0)
        now, cuts = feed(engine, 0, 1.9, 0.9)
        self.assertEqual(cuts, [])
        cut = engine.update_audio(now + 0.1, 0.9, 0.1)
        self.assertEqual(cut.reason, "på tid")

    def test_autopilot_off_never_cuts(self) -> None:
        engine = Engine(self.settings(interval_min=1, interval_max=1, audio_guided=False), random.Random(1))
        _now, cuts = feed(engine, 0, 10, 0.9)
        self.assertEqual(cuts, [])

    def test_never_the_same_camera_twice_in_a_row(self) -> None:
        settings = self.settings(interval_min=1, interval_max=1, audio_guided=False)
        settings.cameras = default_cameras(4)
        engine = Engine(settings, random.Random(2))
        engine.set_autopilot(True, 0)
        numbers = []
        now = 0.0
        while len(numbers) < 20:
            now += 1
            cut = engine.update_audio(now, 0.0, 1)
            self.assertIsNotNone(cut)
            numbers.append(cut.number)
        for previous, current in zip(numbers, numbers[1:]):
            self.assertNotEqual(previous, current)

    def test_lamp_waits_then_orange_then_red_and_returns_to_green(self) -> None:
        engine = Engine(Settings(), random.Random(1))
        engine.update_audio(2, 0.0, 2)
        self.assertEqual(engine.lamp, "wait")
        engine.update_audio(3, 0.0, 1)
        self.assertEqual(engine.lamp, "orange")
        self.assertNotEqual(engine.lamp_text, "Ingen signal")
        engine.update_audio(3.1, 0.2, 0.1)
        self.assertEqual(engine.lamp, "green")
        self.assertEqual(engine.lamp_text, "Signal aktiv")
        engine.update_audio(6.0, 0.0, 2.9)
        self.assertEqual(engine.lamp, "green")
        engine.update_audio(6.2, 0.0, 0.2)
        self.assertEqual(engine.lamp, "orange")
        engine.update_audio(6.2 + 56.9, 0.0, 56.9)
        self.assertEqual(engine.lamp, "orange")
        self.assertLessEqual(engine.silence_for, RED_AFTER_SECONDS)
        engine.update_audio(6.2 + 57, 0.0, 0.1)
        self.assertEqual(engine.lamp, "red")
        self.assertEqual(engine.lamp_text, "Ingen signal")
        engine.update_audio(100, 0.2, 0.05)
        self.assertEqual(engine.lamp, "green")

    def test_orange_threshold_comes_from_settings(self) -> None:
        settings = Settings()
        settings.orange_after_seconds = 5
        engine = Engine(settings, random.Random(1))
        engine.update_audio(0.1, 0.2, 0.1)
        engine.update_audio(5.0, 0.0, 4.9)
        self.assertEqual(engine.lamp, "green")
        engine.update_audio(5.2, 0.0, 0.2)
        self.assertEqual(engine.lamp, "orange")

    def test_keeps_cutting_when_the_lamp_is_red(self) -> None:
        settings = self.settings(interval_min=1, interval_max=1, audio_guided=False)
        engine = Engine(settings, random.Random(1))
        engine.set_autopilot(True, 0)
        cut = engine.update_audio(61, 0.0, 61)
        self.assertEqual(engine.lamp, "red")
        self.assertEqual(engine.lamp_text, "Ingen signal")
        self.assertIsNotNone(cut)
        self.assertTrue(engine.autopilot)
        self.assertIn("fortsätter att klippa", engine.banner())
