"""Settings stay on disk, and version 1.0 stops at 8 cameras."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.app import App
from kameraklipp.engine import Engine
from kameraklipp.settings import (
    THRESHOLD_SCALE,
    Camera,
    Settings,
    load_settings,
    save_settings,
    settings_from_dict,
)

from support import AppCase


class SettingsTests(AppCase):
    def test_round_trip_keeps_buttons_device_and_intervals(self) -> None:
        settings = Settings(
            companion_host="127.0.0.1",
            companion_port=8000,
            mixer="other",
            cameras=[
                Camera("Scen, vidvinkel", page=2, row=0, column=4, enabled=True),
                Camera("Predikstol", page=2, row=1, column=1, enabled=False),
            ],
            interval_min=9,
            interval_max=22,
            sensitivity=70,
            audio_guided=True,
            audio_device="BlackHole 2ch",
            audio_channel=1,
            orange_after_seconds=4,
        )
        path = self.root / "installningar.json"
        save_settings(settings, path)
        loaded, warning = load_settings(path)
        self.assertIsNone(warning)
        self.assertEqual(loaded.companion_host, "127.0.0.1")
        self.assertEqual(loaded.companion_port, 8000)
        self.assertEqual(loaded.mixer, "other")
        self.assertEqual(loaded.interval_min, 9)
        self.assertEqual(loaded.interval_max, 22)
        self.assertEqual(loaded.sensitivity, 70)
        self.assertEqual(loaded.audio_device, "BlackHole 2ch")
        self.assertEqual(loaded.audio_channel, 1)
        self.assertEqual(loaded.orange_after_seconds, 4)
        self.assertEqual(loaded.cameras[0].page, 2)
        self.assertEqual(loaded.cameras[0].row, 0)
        self.assertEqual(loaded.cameras[0].column, 4)
        self.assertFalse(loaded.cameras[1].enabled)
        self.assertEqual(loaded.cameras[1].name, "Predikstol")
        again = App(settings_file=path, log_directory=self.root / "logg")
        self.addCleanup(again.shutdown)
        self.assertEqual(again.settings.cameras[0].column, 4)
        self.assertEqual(again.settings.audio_channel, 1)
        self.assertFalse(again.engine.autopilot)
        self.assertEqual(again.engine.mode, "repetition")

    def test_saved_mode_cannot_turn_live_on_at_startup(self) -> None:
        path = self.root / "installningar.json"
        save_settings(Settings(), path)
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["mode"] = "live"
        raw["autopilot"] = True
        path.write_text(json.dumps(raw), encoding="utf-8")
        app = App(settings_file=path, log_directory=self.root / "logg")
        self.addCleanup(app.shutdown)
        self.assertEqual(app.engine.mode, "repetition")
        self.assertFalse(app.engine.autopilot)

    def test_eight_cameras_ok_and_nine_refused(self) -> None:
        eight = Settings().to_dict()
        eight["cameras"] = [
            {"name": f"Kamera {index}", "page": 1, "row": 0, "column": index - 1, "enabled": True}
            for index in range(1, 9)
        ]
        loaded = settings_from_dict(eight)
        self.assertEqual(len(loaded.cameras), 8)
        nine = Settings().to_dict()
        nine["cameras"] = eight["cameras"] + [
            {"name": "Kamera 9", "page": 1, "row": 0, "column": 8, "enabled": True}
        ]
        with self.assertRaises(ValueError) as caught:
            settings_from_dict(nine)
        self.assertIn("8", str(caught.exception))

    def test_interval_must_stay_ordered_and_at_least_one_second(self) -> None:
        raw = Settings().to_dict()
        raw["interval_min"] = 0
        with self.assertRaises(ValueError):
            settings_from_dict(raw)
        raw = Settings().to_dict()
        raw["interval_min"] = 20
        raw["interval_max"] = 8
        with self.assertRaises(ValueError):
            settings_from_dict(raw)

    def test_a_broken_file_does_not_crash_and_is_left_in_place(self) -> None:
        path = self.root / "installningar.json"
        path.write_text("{ detta är inte json", encoding="utf-8")
        loaded, warning = load_settings(path)
        self.assertIsNotNone(warning)
        self.assertEqual(len(loaded.cameras), 4)
        self.assertEqual(path.read_text(encoding="utf-8"), "{ detta är inte json")

    def test_settings_are_not_written_into_the_working_directory(self) -> None:
        app = self.make()
        app.update_settings(app.settings.to_dict())
        self.assertTrue((self.root / "installningar.json").is_file())
        self.assertFalse((Path.cwd() / "installningar.json").exists())

    def test_old_sensitivity_keeps_its_db_threshold_after_upgrade(self) -> None:
        path = self.root / "installningar.json"
        path.write_text(json.dumps({"sensitivity": 50, "cameras": Settings().to_dict()["cameras"]}), encoding="utf-8")
        loaded, warning = load_settings(path)
        self.assertIsNone(warning)
        engine = Engine(loaded)
        self.assertAlmostEqual(engine.peak_ratio_db(), 2.9, places=1)
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["threshold_scale"], THRESHOLD_SCALE)
        again, warning = load_settings(path)
        self.assertIsNone(warning)
        self.assertEqual(again.sensitivity, loaded.sensitivity)
        self.assertAlmostEqual(Engine(again).peak_ratio_db(), 2.9, places=1)

    def test_new_settings_file_round_trips_without_changing_threshold(self) -> None:
        path = self.root / "installningar.json"
        save_settings(Settings(sensitivity=50), path)
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw["threshold_scale"], THRESHOLD_SCALE)
        self.assertEqual(raw["sensitivity"], 50)
        loaded, warning = load_settings(path)
        self.assertIsNone(warning)
        self.assertEqual(loaded.sensitivity, 50)
        self.assertAlmostEqual(Engine(loaded).peak_ratio_db(), 4.8)
