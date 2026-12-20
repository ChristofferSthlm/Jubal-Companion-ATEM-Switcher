"""The peak floor follows the last 15 seconds of music."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.engine import NOISE_FLOOR_DB, SILENCE_THRESHOLD, Engine
from kameraklipp.settings import Settings

from support import AppCase


class FloorTests(AppCase):
    def engine(self, **changes) -> Engine:
        settings = Settings()
        settings.interval_min = 4
        settings.interval_max = 4
        settings.audio_guided = True
        settings.sensitivity = 50
        for key, value in changes.items():
            setattr(settings, key, value)
        return Engine(settings)

    def test_quiet_music_with_relative_peaks_cuts_on_the_peak(self) -> None:
        engine = self.engine()
        bed = 10 ** (-35 / 20)
        spike = 10 ** (-28 / 20)
        now = 0.0
        step = 0
        while now < 16:
            now += 0.05
            step += 1
            engine.update_audio(now, spike if step % 10 == 0 else bed, 0.05)
        self.assertLess(engine.peak_floor(), 10 ** (-26 / 20))
        self.assertGreaterEqual(engine.peak_floor(), 10 ** (NOISE_FLOOR_DB / 20))
        self.assertGreaterEqual(engine.peak_floor(), SILENCE_THRESHOLD)
        engine.set_autopilot(True, now)
        reasons = []
        while now < 28:
            now += 0.05
            step += 1
            cut = engine.update_audio(now, spike if step % 10 == 0 else bed, 0.05)
            if cut is not None:
                reasons.append(cut.reason)
        self.assertIn("på volymtopp", reasons)

    def test_steady_noise_is_not_a_peak(self) -> None:
        engine = self.engine()
        noise = 10 ** (-30 / 20)
        now = 0.0
        while now < 8:
            now += 0.05
            engine.update_audio(now, noise, 0.05)
        self.assertFalse(engine.is_peak(noise))
        engine.set_autopilot(True, now)
        reasons = []
        while now < 20:
            now += 0.05
            cut = engine.update_audio(now, noise, 0.05)
            if cut is not None:
                reasons.append(cut.reason)
        self.assertTrue(reasons)
        self.assertNotIn("på volymtopp", reasons)

    def test_a_loud_passage_lifts_the_floor_within_about_fifteen_seconds(self) -> None:
        engine = self.engine()
        quiet = 10 ** (-35 / 20)
        loud = 10 ** (-12 / 20)
        now = 0.0
        while now < 20:
            now += 0.05
            engine.update_audio(now, quiet, 0.05)
        settled = engine.level_15
        quiet_floor = engine.peak_floor()
        while now < 22:
            now += 0.05
            engine.update_audio(now, loud, 0.05)
        early = engine.level_15
        self.assertLess(early, settled + 0.5 * (loud - settled))
        while now < 35:
            now += 0.05
            engine.update_audio(now, loud, 0.05)
        self.assertGreater(engine.level_15, settled + 0.5 * (loud - settled))
        self.assertGreater(engine.peak_floor(), quiet_floor * 4)
