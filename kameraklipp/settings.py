# Kameraklipp 1.0 — GPL-3.0-or-later. See LICENSE.

"""Settings the owner edits in the web UI. Nothing here is hardcoded at runtime."""

from __future__ import annotations

import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

MAX_CAMERAS = 8
MIN_CAMERAS = 1
DEFAULT_CAMERA_COUNT = 4
THRESHOLD_SCALE = "db_1_6_to_8_0"
MIN_PEAK_DB = 1.6
MAX_PEAK_DB = 8.0

_HOST_RE = re.compile(r"^[A-Za-z0-9._-]{1,253}$")


@dataclass
class Camera:
    name: str
    page: int
    row: int
    column: int
    enabled: bool = True

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "page": self.page,
            "row": self.row,
            "column": self.column,
            "enabled": self.enabled,
        }


def default_cameras(count: int = DEFAULT_CAMERA_COUNT) -> list[Camera]:
    count = max(MIN_CAMERAS, min(MAX_CAMERAS, int(count)))
    return [
        Camera(name=f"Kamera {index}", page=1, row=0, column=index - 1, enabled=True)
        for index in range(1, count + 1)
    ]


@dataclass
class Settings:
    companion_host: str = "127.0.0.1"
    companion_port: int = 8000
    mixer: str = "atem"
    cameras: list[Camera] = field(default_factory=default_cameras)
    interval_min: float = 8.0
    interval_max: float = 25.0
    sensitivity: int = 50
    audio_guided: bool = True
    audio_device: str | None = None
    audio_channel: int = 0
    orange_after_seconds: float = 3.0

    def to_dict(self) -> dict:
        return {
            "companion_host": self.companion_host,
            "companion_port": self.companion_port,
            "mixer": self.mixer,
            "cameras": [camera.to_dict() for camera in self.cameras],
            "interval_min": self.interval_min,
            "interval_max": self.interval_max,
            "sensitivity": self.sensitivity,
            "audio_guided": self.audio_guided,
            "audio_device": self.audio_device,
            "audio_channel": self.audio_channel,
            "orange_after_seconds": self.orange_after_seconds,
            "threshold_scale": THRESHOLD_SCALE,
        }


def data_dir() -> Path:
    """Where settings live. Never inside the git repo."""
    override = os.environ.get("KAMERAKLIPP_DATA")
    if override:
        path = Path(override)
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "Kameraklipp"
    else:
        path = Path.home() / ".config" / "kameraklipp"
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_dir() -> Path:
    override = os.environ.get("KAMERAKLIPP_DATA")
    if override:
        path = Path(override) / "logg"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Logs" / "Kameraklipp"
    else:
        path = Path.home() / ".local" / "share" / "kameraklipp" / "logg"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_path() -> Path:
    return data_dir() / "installningar.json"


def settings_from_dict(data: dict) -> Settings:
    if not isinstance(data, dict):
        raise ValueError("Inställningarna måste vara ett objekt.")
    settings = Settings()
    settings.companion_host = _host(data.get("companion_host", settings.companion_host))
    settings.companion_port = _port(data.get("companion_port", settings.companion_port))
    mixer = data.get("mixer", settings.mixer)
    if mixer not in ("atem", "other"):
        raise ValueError("Mixern ska vara ATEM eller annan mixer via Companion.")
    settings.mixer = mixer
    if "cameras" in data and data["cameras"] is not None:
        settings.cameras = _cameras(data["cameras"])
    settings.interval_min = _number(data.get("interval_min", settings.interval_min), 1, 120, "Minsta intervall")
    settings.interval_max = _number(data.get("interval_max", settings.interval_max), 1, 120, "Högsta intervall")
    if settings.interval_min > settings.interval_max:
        raise ValueError("Minsta intervall kan inte vara större än högsta.")
    sensitivity = int(_number(data.get("sensitivity", settings.sensitivity), 0, 100, "Tröskel"))
    if data.get("threshold_scale") != THRESHOLD_SCALE:
        sensitivity = _migrate_sensitivity(sensitivity)
    settings.sensitivity = sensitivity
    if "audio_guided" in data:
        settings.audio_guided = _flag(data["audio_guided"], "Ljudstyrt")
    device = data.get("audio_device", settings.audio_device)
    if device in (None, ""):
        settings.audio_device = None
    elif isinstance(device, str) and 0 < len(device) <= 200:
        settings.audio_device = device
    else:
        raise ValueError("Ogiltig ljudkälla.")
    settings.audio_channel = int(_number(data.get("audio_channel", settings.audio_channel), 0, 63, "Kanal"))
    settings.orange_after_seconds = _number(
        data.get("orange_after_seconds", settings.orange_after_seconds),
        1,
        30,
        "Sekunder till orange",
    )
    return settings


def load_settings(path: Path | None = None) -> tuple[Settings, str | None]:
    path = path or settings_path()
    if not path.exists():
        return Settings(), None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        settings = settings_from_dict(data)
        if isinstance(data, dict) and data.get("threshold_scale") != THRESHOLD_SCALE:
            try:
                save_settings(settings, path)
            except OSError:
                pass
        return settings, None
    except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
        return Settings(), (
            f"Kunde inte läsa inställningarna ({exc}). "
            "Startar med grundinställningar. Filen skrevs inte över."
        )


def save_settings(settings: Settings, path: Path | None = None) -> Path:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(settings.to_dict(), ensure_ascii=False, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return path


def _cameras(raw) -> list[Camera]:
    if not isinstance(raw, list) or len(raw) < MIN_CAMERAS:
        raise ValueError("Minst en kamera krävs.")
    if len(raw) > MAX_CAMERAS:
        raise ValueError("Högst 8 kameror i version 1.0.")
    cameras = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Kamera {index} är ogiltig.")
        name = item.get("name", f"Kamera {index}")
        if not isinstance(name, str):
            raise ValueError(f"Kamera {index} saknar namn.")
        name = name.strip()[:80] or f"Kamera {index}"
        cameras.append(
            Camera(
                name=name,
                page=_location(item.get("page", 1), "Sida"),
                row=_location(item.get("row", 0), "Rad"),
                column=_location(item.get("column", index - 1), "Kolumn"),
                enabled=_flag(item.get("enabled", True), f"Kamera {index}"),
            )
        )
    return cameras


def _host(value) -> str:
    if not isinstance(value, str) or not _HOST_RE.fullmatch(value):
        raise ValueError("Companion-adressen ska vara ett värdnamn eller en IP-adress.")
    return value


def _port(value) -> int:
    number = _number(value, 1, 65535, "Companion-port")
    return int(number)


def _location(value, label: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label} måste vara ett heltal.")
    if isinstance(value, str):
        if not re.fullmatch(r"\d+", value.strip()):
            raise ValueError(f"{label} måste vara ett heltal.")
        value = int(value.strip())
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise ValueError(f"{label} måste vara ett heltal.")
        value = int(value)
    if not isinstance(value, int):
        raise ValueError(f"{label} måste vara ett heltal.")
    number = _number(value, 0, 999, label)
    return int(number)


def _flag(value, label: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{label} ska vara ja eller nej.")
    return value


def _migrate_sensitivity(old: int) -> int:
    """Map a 1.0/1.0.1 sensitivity onto the 1.6–8.0 dB threshold scale."""
    scaled = max(0.0, min(1.0, float(old) / 100.0))
    old_db = 20.0 * math.log10(1.6 - 0.4 * scaled)
    fresh = (MAX_PEAK_DB - old_db) / (MAX_PEAK_DB - MIN_PEAK_DB)
    return int(max(0, min(100, round(fresh * 100.0))))


def _number(value, low: float, high: float, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label} är ogiltigt.")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} är ogiltigt.") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} är ogiltigt.")
    if number < low or number > high:
        raise ValueError(f"{label} måste vara mellan {low:g} och {high:g}.")
    return number
