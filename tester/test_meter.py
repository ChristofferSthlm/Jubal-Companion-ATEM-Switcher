"""The level meter and the peak marks share the engine's one peak rule."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.engine import MAX_PEAK_DB, MIN_PEAK_DB, linear_to_db
from kameraklipp.settings import Settings

from support import AppCase


class MeterTests(AppCase):
    def test_a_peak_is_reported_while_autopilot_is_off(self) -> None:
        app = self.make(Settings())
        self.assertFalse(app.engine.autopilot)
        for _ in range(10):
            app.advance(0.05, 0.001)
        quiet = app.status()["meter"]
        self.assertFalse(quiet["is_peak"])
        self.assertAlmostEqual(quiet["threshold_db"], round(linear_to_db(app.engine.peak_threshold()), 1))
        app.advance(0.05, 0.4)
        loud = app.status()["meter"]
        self.assertTrue(loud["is_peak"])
        self.assertTrue(app.engine.is_peak(0.4))
        self.assertGreaterEqual(loud["peak_db"], loud["db"])
        self.assertAlmostEqual(loud["threshold_db"], round(linear_to_db(app.engine.peak_threshold()), 1))
        self.assertAlmostEqual(loud["baseline_db"], round(linear_to_db(app.engine.baseline), 1))
        self.assertAlmostEqual(loud["margin_db"], round(app.engine.peak_margin_db(), 1))
        self.assertFalse(app.status()["meter"]["is_peak"])

    def test_silent_baseline_reports_the_floor_not_a_rise_above_silence(self) -> None:
        app = self.make(Settings())
        silent = app.status()["meter"]
        self.assertTrue(silent["baseline_silent"])
        self.assertLessEqual(app.engine.baseline, 1e-4)
        self.assertAlmostEqual(silent["threshold_db"], round(linear_to_db(app.engine.peak_threshold()), 1))
        self.assertAlmostEqual(silent["ratio_db"], round(app.engine.peak_ratio_db(), 1))
        self.assertAlmostEqual(silent["threshold_db"], -26.0, places=1)
        for _ in range(40):
            app.advance(0.05, 0.2)
        music = app.status()["meter"]
        self.assertFalse(music["baseline_silent"])
        self.assertGreater(app.engine.baseline, 1e-4)
        self.assertAlmostEqual(music["margin_db"], round(app.engine.peak_margin_db(), 1))
        self.assertAlmostEqual(
            music["margin_db"],
            round(music["threshold_db"] - music["baseline_db"], 1),
        )

    def test_higher_sensitivity_needs_a_smaller_rise(self) -> None:
        settings = Settings()
        settings.sensitivity = 0
        app = self.make(settings)
        low = app.status()["meter"]["margin_db"]
        app.update_settings({"sensitivity": 100})
        high = app.status()["meter"]["margin_db"]
        self.assertGreater(low, high)
        self.assertAlmostEqual(high, round(app.engine.peak_margin_db(), 1))

    def test_threshold_slider_maps_sensitivity_onto_the_db_range(self) -> None:
        settings = Settings()
        settings.sensitivity = 100
        app = self.make(settings)
        self.assertAlmostEqual(app.engine.peak_ratio_db(), MIN_PEAK_DB)
        self.assertAlmostEqual(app.engine.peak_ratio(), 10.0 ** (MIN_PEAK_DB / 20.0))
        app.update_settings({"sensitivity": 0})
        self.assertAlmostEqual(app.engine.peak_ratio_db(), MAX_PEAK_DB)
        self.assertAlmostEqual(app.engine.peak_ratio(), 10.0 ** (MAX_PEAK_DB / 20.0))
        app.update_settings({"sensitivity": 50})
        self.assertAlmostEqual(app.engine.peak_ratio_db(), 4.8)

    def test_the_cut_uses_the_same_peak_helper(self) -> None:
        settings = Settings()
        settings.interval_min = 1
        settings.interval_max = 1
        settings.audio_guided = True
        app = self.make(settings)
        app.engine.set_autopilot(True, 0)
        app.advance(1.0, 0.001)
        self.assertFalse(app.engine.is_peak(0.001))
        app.advance(0.05, 0.5)
        self.assertTrue(app.engine.is_peak(0.5))
        self.assertTrue(any("på volymtopp" in line for line in app.log.displays()))

    def test_display_meter_keeps_a_peak_after_the_next_quiet_block(self) -> None:
        app = self.make(Settings())
        app.advance(0.05, 0.02)
        app.advance(0.05, 0.8)
        app.advance(0.05, 0.02)
        frame = app.meter_frame()
        self.assertGreater(frame["peak_db"], frame["db"])
        self.assertGreater(frame["peak_db"], -6.0)
        status = app.status()["meter"]
        self.assertGreaterEqual(status["peak_db"], status["db"])

    def test_peak_flash_goes_out_when_audio_stops(self) -> None:
        app = self.make(Settings())
        for _ in range(10):
            app.advance(0.05, 0.001)
        app.advance(0.05, 0.4)
        self.assertTrue(app.meter_frame()["is_peak"])
        time.sleep(0.32)
        self.assertFalse(app.meter_frame()["is_peak"])
