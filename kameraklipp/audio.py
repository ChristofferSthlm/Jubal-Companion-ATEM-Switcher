# Kameraklipp 1.0 — GPL-3.0-or-later. See LICENSE.

"""Live input and WAV input, both reduced to a level the cutter already understands.

The live callback only stores a number. It does not log, lock the app, or call Companion.
"""

from __future__ import annotations

import threading
import time
import wave
from pathlib import Path

import numpy as np

BLOCK_SECONDS = 0.05


class AudioDeviceError(Exception):
    pass


class LiveInput:
    def __init__(self, device_name: str, channel: int):
        self.device_name = device_name
        self.channel = channel
        self.error: str | None = None
        self.finished = False
        self.meter = 0.0
        self._peak = 0.0
        self._heard = False
        self._started = 0.0
        self._lock = threading.Lock()
        self._stream = None

    def start(self) -> None:
        sounddevice = _import_sounddevice()
        info = _find_device(sounddevice, self.device_name)
        if info is None:
            raise AudioDeviceError(f"Ljudkällan finns inte: {self.device_name}")
        channels = int(info["max_input_channels"])
        if self.channel < 0 or self.channel >= channels:
            raise AudioDeviceError("Den valda kanalen finns inte på ljudkällan.")
        samplerate = float(info["default_samplerate"] or 48000)
        channel_index = self.channel

        def callback(indata, frames, time_info, status) -> None:
            # Runs on the audio thread. Keep it to a peak measurement.
            del frames, time_info, status
            try:
                if indata.shape[1] <= channel_index:
                    self.error = "Kanalen finns inte"
                    return
                block = indata[:, channel_index]
                level = float(np.max(np.abs(block))) if block.size else 0.0
            except Exception as exc:
                self.error = str(exc)
                return
            with self._lock:
                if level > self._peak:
                    self._peak = level
                self.meter = level
                self._heard = True

        def finished() -> None:
            self.finished = True

        self._stream = sounddevice.InputStream(
            device=int(info["index"]),
            channels=channels,
            samplerate=samplerate,
            dtype="float32",
            callback=callback,
            finished_callback=finished,
            blocksize=max(1, int(samplerate * BLOCK_SECONDS)),
        )
        self._started = time.monotonic()
        self._stream.start()

    def consume(self) -> tuple[float, float]:
        """Return (peak since last consume, latest meter) and start a new window."""
        with self._lock:
            peak = self._peak
            meter = self.meter
            self._peak = 0.0
            heard = self._heard
        if not heard:
            return 0.0, 0.0
        return peak, meter

    @property
    def active(self) -> bool:
        stream = self._stream
        if stream is None or self.finished or self.error:
            return False
        # PortAudio can report inactive for a moment just after start. A cable
        # pull sets finished or error; don't treat that first moment as a loss.
        if self._started and time.monotonic() - self._started < 0.4:
            return True
        try:
            return bool(stream.active)
        except Exception:
            return False

    def stop(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is None:
            return
        try:
            stream.stop()
            stream.close()
        except Exception:
            pass


def list_input_devices() -> tuple[list[dict], str | None]:
    try:
        sounddevice = _import_sounddevice()
        listed = sounddevice.query_devices()
    except Exception as exc:
        return [], f"Kunde inte läsa ljudkällor: {exc}"
    devices = []
    for index, device in enumerate(listed):
        channels = int(device["max_input_channels"])
        if channels < 1:
            continue
        devices.append(
            {
                "name": str(device["name"]),
                "index": index,
                "channels": channels,
            }
        )
    return devices, None


def read_wav(path: Path, channel: int) -> tuple[np.ndarray, int]:
    """Read one channel from a PCM WAV file. ``channel`` is 0-based."""
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        comptype = handle.getcomptype()
        frames = handle.readframes(handle.getnframes())
    if comptype not in ("NONE", "not compressed"):
        raise AudioDeviceError(f"Ljudfilen måste vara PCM WAV, inte {comptype}.")
    if channel < 0 or channel >= channels:
        raise AudioDeviceError(
            f"Ljudfilen har {channels} kanal(er). Kanal {channel + 1} finns inte."
        )
    samples = _decode_pcm(frames, width)
    if channels > 1:
        usable = (samples.size // channels) * channels
        samples = samples[:usable].reshape(-1, channels)[:, channel]
    return samples, rate


def iter_levels(samples: np.ndarray, rate: int, block_seconds: float = BLOCK_SECONDS):
    """Yield (seconds, peak_level) for each block. Same measurement as the live input."""
    if rate <= 0:
        raise AudioDeviceError("Ogiltig samplingsfrekvens.")
    size = max(1, int(rate * block_seconds))
    total = int(samples.size)
    for start in range(0, total, size):
        block = samples[start : start + size]
        if block.size == 0:
            continue
        level = float(np.max(np.abs(block)))
        yield block.size / rate, level


def write_example_wav(path: Path, *, seconds: int = 80, rate: int = 8000) -> Path:
    """A synthetic bed with a short peak twice a second. Not a real recording."""
    count = int(seconds * rate)
    audio = np.full(count, 0.02, dtype=np.float64)
    block = max(1, int(rate * BLOCK_SECONDS))
    for start in range(0, count - block, block * 10):
        audio[start : start + block] = 0.85
    _write_pcm16(path, audio, rate)
    return path


def _decode_pcm(frames: bytes, width: int) -> np.ndarray:
    if width == 2:
        return np.frombuffer(frames, dtype="<i2").astype(np.float64) / 32768.0
    if width == 1:
        return (np.frombuffer(frames, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    if width == 3:
        raw = np.frombuffer(frames, dtype=np.uint8)
        usable = (raw.size // 3) * 3
        packed = raw[:usable].reshape(-1, 3).astype(np.int32)
        values = packed[:, 0] | (packed[:, 1] << 8) | (packed[:, 2] << 16)
        values = np.where(values >= 0x800000, values - 0x1000000, values)
        return values.astype(np.float64) / 8388608.0
    if width == 4:
        return np.frombuffer(frames, dtype="<i4").astype(np.float64) / 2147483648.0
    raise AudioDeviceError(f"WAV-bredden {width} byte stöds inte. Använd 16- eller 24-bitars PCM.")


def _write_pcm16(path: Path, samples: np.ndarray, rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype("<i2")
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(pcm.tobytes())


def _import_sounddevice():
    import sounddevice as sounddevice

    return sounddevice


def _find_device(sounddevice, name: str):
    for index, device in enumerate(sounddevice.query_devices()):
        if int(device["max_input_channels"]) < 1:
            continue
        if str(device["name"]) == name:
            found = dict(device)
            found["index"] = index
            return found
    return None
