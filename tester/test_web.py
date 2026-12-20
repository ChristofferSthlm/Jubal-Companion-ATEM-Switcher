"""The control room: gates, the camera limit, and the page the owner actually opens."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.audio import list_input_devices, read_wav, write_example_wav
from kameraklipp.settings import Settings

from support import AppCase, get, post


class WebTests(AppCase):
    def test_page_draws_the_later_buttons_disabled(self) -> None:
        app = self.make(port=0)
        app.start()
        status, body = get(app.port, "/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("Taktslag", html)
        self.assertIn("Återgå till volymtoppar", html)
        self.assertEqual(html.count("kommer i 1.1"), 2)
        self.assertIn('class="later" disabled', html)
        self.assertIn('id="qr-open"', html)
        self.assertIn("Klicka för att förstora QR-koden", html)
        self.assertIn("Stäng", html)
        self.assertIn('id="peak-track"', html)
        self.assertIn("EventSource", html)
        self.assertIn("/api/meter", html)
        self.assertIn("RELEASE_DB_PER_S = 19", html)
        self.assertIn("HOLD_MS = 1500", html)
        self.assertIn("dB över medel", html)
        self.assertIn("Lägre värde = känsligare, högre värde = kräver större toppar.", html)
        self.assertIn(">Tröskel<", html)
        self.assertIn("Tröskel (dB)", html)
        self.assertIn('min="1.6"', html)
        self.assertIn('max="8.0"', html)
        self.assertIn("{confirm: true}", html)
        self.assertIn("Kunde inte stänga av programmet. Försök igen eller stäng i Terminalen.", html)
        self.assertNotIn("Känslighet", html)
        self.assertIn('addEventListener("input"', html)
        self.assertIn('aria-label="Stäng av programmet"', html)
        self.assertIn("Stäng av Kameraklipp?", html)
        self.assertIn("Kameraklipp är avstängt. Du kan stänga den här fliken.", html)
        self.assertNotIn('id="chans"', html)
        self.assertNotIn("chan-track", html)
        status, svg = get(app.port, "/qr.svg")
        self.assertEqual(status, 200)
        self.assertIn(b"<svg", svg)

    def test_live_requires_confirmation_and_off_is_the_start_state(self) -> None:
        app = self.make(port=0)
        app.start()
        status, body = get(app.port, "/api/status")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertFalse(state["autopilot"])
        self.assertEqual(state["mode"], "repetition")
        code, payload = post(app.port, "/api/mode", {"mode": "live", "confirm": False})
        self.assertEqual(code, 200)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["need_confirm"])
        self.assertEqual(app.engine.mode, "repetition")
        code, payload = post(app.port, "/api/mode", {"mode": "live", "confirm": True})
        self.assertTrue(payload["ok"])
        self.assertEqual(app.engine.mode, "live")
        code, payload = post(app.port, "/api/autopilot", {"on": True})
        self.assertEqual(code, 200)
        self.assertFalse(payload["ok"])
        self.assertFalse(payload["autopilot"])
        self.assertIn("ljudkälla", payload["error"])
        code, payload = post(app.port, "/api/autopilot", {"on": False})
        self.assertFalse(app.engine.autopilot)

    def test_api_refuses_a_ninth_camera_and_keeps_the_old_settings(self) -> None:
        app = self.make(port=0)
        app.start()
        raw = app.settings.to_dict()
        raw["cameras"] = [
            {"name": f"Kamera {index}", "page": 1, "row": 0, "column": index - 1, "enabled": True}
            for index in range(1, 10)
        ]
        code, payload = post(app.port, "/api/settings", raw)
        self.assertEqual(code, 400)
        self.assertIn("8", payload["error"])
        self.assertEqual(len(app.settings.cameras), 4)

    def test_missing_audio_device_is_reported_once(self) -> None:
        settings = Settings()
        settings.audio_device = "Enhet som inte finns"
        app = self.make(settings, port=0)
        app.start()
        found = False
        for _ in range(40):
            if any("ljudet saknas" in line for line in app.log.displays()):
                found = True
                break
            time.sleep(0.05)
        self.assertTrue(found)
        time.sleep(0.6)
        losses = [line for line in app.log.displays() if "ljudet saknas" in line]
        self.assertEqual(len(losses), 1)
        self.assertFalse(app.engine.autopilot)

    def test_device_list_does_not_crash(self) -> None:
        devices, error = list_input_devices()
        self.assertIsInstance(devices, list)
        if error is None:
            for device in devices:
                self.assertGreaterEqual(device["channels"], 1)

    def test_wav_channel_is_the_one_channel_that_was_asked_for(self) -> None:
        path = self.root / "stereo.wav"
        import numpy as np
        import wave

        left = np.zeros(800, dtype=np.float64)
        right = np.full(800, 0.5, dtype=np.float64)
        interleaved = np.empty(1600, dtype=np.float64)
        interleaved[0::2] = left
        interleaved[1::2] = right
        pcm = (np.clip(interleaved, -1, 1) * 32767).astype("<i2")
        with wave.open(str(path), "w") as handle:
            handle.setnchannels(2)
            handle.setsampwidth(2)
            handle.setframerate(8000)
            handle.writeframes(pcm.tobytes())
        samples, rate = read_wav(path, 1)
        self.assertEqual(rate, 8000)
        self.assertGreater(float(samples.max()), 0.4)
        quiet, _rate = read_wav(path, 0)
        self.assertLess(float(abs(quiet).max()), 0.01)
        example = self.root / "exempel.wav"
        write_example_wav(example, seconds=2, rate=8000)
        mono, _rate = read_wav(example, 0)
        self.assertGreater(float(mono.max()), 0.8)
        self.assertLess(float(np.min(np.abs(mono))), 0.03)

    def test_24_bit_wav_round_trip(self) -> None:
        import numpy as np
        import wave

        path = self.root / "bred.wav"
        values = np.array([0, 8388607, -8388608, 1000], dtype=np.int32)
        raw = bytearray()
        for value in values:
            raw.extend(int(value).to_bytes(3, "little", signed=True))
        with wave.open(str(path), "w") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(3)
            handle.setframerate(8000)
            handle.writeframes(bytes(raw))
        samples, _rate = read_wav(path, 0)
        self.assertAlmostEqual(float(samples[0]), 0.0, places=5)
        self.assertGreater(float(samples[1]), 0.99)
        self.assertLess(float(samples[2]), -0.99)
