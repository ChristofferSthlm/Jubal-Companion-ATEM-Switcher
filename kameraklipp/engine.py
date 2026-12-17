# Kameraklipp 1.0 — GPL-3.0-or-later. See LICENSE.

"""When to cut, and what the signal lamp should show. No audio devices and no HTTP."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from kameraklipp.settings import Settings

# Louder than this is a real signal. Prayer still has noise; only digital silence is below it.
SILENCE_THRESHOLD = 1e-4
RED_AFTER_SECONDS = 60.0
GRACE_SECONDS = 2.0
FAILURES_BEFORE_STOP = 2
# How fast the music's own level is followed. The peak floor hangs off this.
LEVEL_WINDOW_SECONDS = 15.0
# Hiss and room noise sit under this. They are not music, so the floor never drops below it.
NOISE_FLOOR_DB = -48.0


@dataclass
class Cut:
    number: int
    name: str
    page: int
    row: int
    column: int
    seconds_since_previous: float
    reason: str


def cut_phrase(cut: Cut, *, would: bool) -> str:
    seconds = int(round(cut.seconds_since_previous))
    verb = "hade klippt till" if would else "klipp till"
    return f"{verb} kamera {cut.number} efter {seconds} s, {cut.reason}"


class Engine:
    """Volume-peak cutter.

    A wait is chosen in [min, max] and gets shorter when the recent level is
    high. After the wait, the next peak cuts. If no peak arrives within a
    couple of seconds, the cut happens anyway so the gap cannot run away.
    With audio guidance off, the cut happens when the wait ends.
    """

    def __init__(self, settings: Settings, rng: random.Random | None = None, grace_seconds: float = GRACE_SECONDS):
        self.settings = settings
        self.rng = rng or random.Random()
        self.grace_seconds = grace_seconds
        self.autopilot = False
        self.mode = "repetition"
        self.lamp = "wait"
        self.lamp_text = "Väntar på ljud"
        self.seen_signal = False
        self.silence_for = 0.0
        self.level = 0.0
        self.level_window_peak = 0.0
        self.peak_latched = False
        self.envelope = 0.0
        self.baseline = 0.0
        self.level_15 = 0.0
        self.wait_until: float | None = None
        self.armed_at: float | None = None
        self.last_cut_at: float | None = None
        self.last_camera_number: int | None = None
        self.current: Cut | None = None
        self.failures = 0
        self.companion_ok: bool | None = None
        self.companion_detail = ""
        self.companion_alert: str | None = None
        self.stopped_by_companion = False
        self.stopped_by_device = False
        self.device_warning: str | None = None
        self.input_warning: str | None = None
        self.no_camera = False
        self.scheduled_wait: float | None = None
        self.lamp_event: tuple[str, str] | None = None

    def set_mode(self, mode: str) -> None:
        if mode not in ("repetition", "live"):
            raise ValueError("Okänt läge.")
        self.mode = mode

    def set_autopilot(self, on: bool, now: float) -> None:
        self.autopilot = bool(on)
        self.stopped_by_companion = False
        self.failures = 0
        self.companion_alert = None
        if self.stopped_by_device and on:
            # The owner asked to try again. The audio thread stops us if the device is still gone.
            self.stopped_by_device = False
            self.device_warning = None
        if on:
            self.no_camera = False
            self.last_cut_at = now
            self._schedule(now)
        else:
            self.wait_until = None
            self.armed_at = None

    def note_device_lost(self, detail: str) -> None:
        self.stopped_by_device = True
        self.autopilot = False
        self.wait_until = None
        self.armed_at = None
        self.lamp = "red"
        self.lamp_text = "Ingen signal"
        self.device_warning = "Appen har stannat: ljudet saknas"
        self.companion_detail = detail

    def note_companion(self, ok: bool, detail: str) -> None:
        self.companion_detail = detail
        if ok:
            self.failures = 0
            self.companion_ok = True
            self.companion_alert = None
            self.stopped_by_companion = False
            return
        self.companion_ok = False
        self.failures += 1
        if self.failures >= FAILURES_BEFORE_STOP:
            self.stopped_by_companion = True
            self.companion_alert = "stopped"
            self.autopilot = False
            self.wait_until = None
            self.armed_at = None
        else:
            self.companion_alert = "miss"

    def banner(self) -> str | None:
        parts: list[str] = []
        if self.stopped_by_device and self.device_warning:
            parts.append(self.device_warning)
        elif self.companion_alert == "stopped":
            parts.append("Appen har stannat: Companion svarar inte")
        elif self.companion_alert == "miss":
            parts.append("Companion svarade inte på senaste klippet. Det klippet görs inte om.")
        if self.input_warning and not self.stopped_by_device:
            parts.append(self.input_warning)
        if self.lamp in ("orange", "red") and not self.stopped_by_device:
            if self.autopilot and not self.stopped_by_companion:
                parts.append("Signalen saknas – kontrollera ljudet. Appen fortsätter att klippa.")
            else:
                parts.append("Signalen saknas – kontrollera ljudet.")
        if self.no_camera:
            parts.append("Ingen kamera är ikryssad.")
        if not parts:
            return None
        return " ".join(parts)

    def update_audio(self, now: float, level: float, dt: float) -> Cut | None:
        if dt < 0:
            dt = 0.0
        self.level = 0.0 if level < 0 else float(level)
        if self.level > self.level_window_peak:
            self.level_window_peak = self.level
        self._follow(self.level, dt)
        self._update_lamp(dt)
        if self.is_peak(self.level):
            self.peak_latched = True
        if not self.autopilot or self.stopped_by_device or self.stopped_by_companion:
            return None
        enabled = [camera for camera in self.settings.cameras if camera.enabled]
        if not enabled:
            self.no_camera = True
            self.wait_until = None
            self.armed_at = None
            return None
        self.no_camera = False
        if self.wait_until is None:
            self._schedule(now)
            return None
        if now < self.wait_until:
            return None
        reason = self._reason(now)
        if reason is None:
            return None
        cut = self._pick(now, reason, enabled)
        self.last_cut_at = now
        self.last_camera_number = cut.number
        self.current = cut
        self._schedule(now)
        return cut

    def _reason(self, now: float) -> str | None:
        if not self.settings.audio_guided:
            return "på tid"
        if self.is_peak(self.level):
            return "på volymtopp"
        if self.armed_at is None:
            self.armed_at = now
        if now - self.armed_at >= self.grace_seconds:
            return "på tid"
        return None

    def is_peak(self, level: float) -> bool:
        """The one peak rule. Cutting and the page both use this."""
        if level <= SILENCE_THRESHOLD:
            return False
        return level >= self.peak_threshold()

    def peak_floor(self) -> float:
        """Floor under the last 15 s of music, never down in the hiss."""
        sensitivity = _sensitivity(self.settings.sensitivity)
        margin_db = 6.0 + 12.0 * sensitivity
        noise = 10.0 ** (NOISE_FLOOR_DB / 20.0)
        if self.level_15 <= SILENCE_THRESHOLD:
            relative = noise
        else:
            relative = self.level_15 * (10.0 ** (-margin_db / 20.0))
        return max(SILENCE_THRESHOLD, noise, relative)

    def peak_threshold(self) -> float:
        """Linear amplitude a block must reach. max(floor, baseline × ratio)."""
        sensitivity = _sensitivity(self.settings.sensitivity)
        ratio = 1.6 - 0.4 * sensitivity
        return max(self.peak_floor(), self.baseline * ratio)

    def take_meter_window(self) -> tuple[float, float, bool]:
        """Latest level, loudest block since last read, and whether a peak happened."""
        latest = self.level
        peak = self.level_window_peak
        flashed = self.peak_latched
        self.level_window_peak = latest
        self.peak_latched = False
        return latest, peak, flashed

    def _follow(self, level: float, dt: float) -> None:
        if dt <= 0:
            return
        envelope_gain = 1.0 - math.exp(-dt / 0.5)
        baseline_gain = 1.0 - math.exp(-dt / 1.5)
        slow_gain = 1.0 - math.exp(-dt / LEVEL_WINDOW_SECONDS)
        self.envelope += envelope_gain * (level - self.envelope)
        self.baseline += baseline_gain * (level - self.baseline)
        self.level_15 += slow_gain * (level - self.level_15)

    def _schedule(self, now: float) -> None:
        low = float(self.settings.interval_min)
        high = float(self.settings.interval_max)
        if high < low:
            low, high = high, low
        if self.settings.audio_guided:
            sensitivity = _sensitivity(self.settings.sensitivity)
            reference = self.level_15 if self.level_15 > SILENCE_THRESHOLD else SILENCE_THRESHOLD
            loud = self.envelope / reference
            if loud < 0.0:
                loud = 0.0
            elif loud > 1.0:
                loud = 1.0
            high = low + (high - low) * (1.0 - loud * sensitivity)
        if high < low:
            high = low
        wait = low if high <= low else self.rng.uniform(low, high)
        self.scheduled_wait = wait
        self.wait_until = now + wait
        self.armed_at = None

    def _pick(self, now: float, reason: str, enabled: list) -> Cut:
        choices = enabled
        if self.last_camera_number is not None and len(enabled) > 1:
            others = [
                camera
                for camera in enabled
                if _number(self.settings, camera) != self.last_camera_number
            ]
            if others:
                choices = others
        camera = self.rng.choice(choices)
        since = 0.0 if self.last_cut_at is None else now - self.last_cut_at
        return Cut(
            number=_number(self.settings, camera),
            name=camera.name,
            page=camera.page,
            row=camera.row,
            column=camera.column,
            seconds_since_previous=since,
            reason=reason,
        )

    def _update_lamp(self, dt: float) -> None:
        if self.stopped_by_device:
            return
        previous = self.lamp
        if self.level > SILENCE_THRESHOLD:
            self.silence_for = 0.0
            self.seen_signal = True
            self.lamp = "green"
            self.lamp_text = "Signal aktiv"
        else:
            self.silence_for += dt
            orange_after = float(self.settings.orange_after_seconds)
            if self.silence_for > RED_AFTER_SECONDS:
                self.lamp = "red"
                self.lamp_text = "Ingen signal"
            elif self.silence_for >= orange_after:
                self.lamp = "orange"
                self.lamp_text = "Signalen är noll"
            elif not self.seen_signal:
                self.lamp = "wait"
                self.lamp_text = "Väntar på ljud"
        if self.lamp != previous:
            self.lamp_event = (previous, self.lamp)


def linear_to_db(level: float) -> float:
    if level <= 1e-8:
        return -90.0
    if level > 1.0:
        level = 1.0
    return 20.0 * math.log10(level)


def _sensitivity(value) -> float:
    try:
        scaled = float(value) / 100.0
    except (TypeError, ValueError):
        return 0.5
    if scaled < 0.0:
        return 0.0
    if scaled > 1.0:
        return 1.0
    return scaled


def _number(settings: Settings, camera) -> int:
    return settings.cameras.index(camera) + 1
