# Kameraklipp 1.0 — GPL-3.0-or-later. See LICENSE.

"""Wires the cutter to audio, the log, and Companion.

Presses happen on the decision thread, never in the audio callback.
A press is attempted only when autopilot is on and the mode is Live,
and that is checked again immediately before the HTTP call.
"""

from __future__ import annotations

import random
import socket
import threading
import time
from pathlib import Path

from kameraklipp.audio import (
    AudioDeviceError,
    LiveInput,
    iter_levels,
    read_wav,
)
from kameraklipp.companion import DEFAULT_TIMEOUT, press_button, test_connection
from kameraklipp.engine import SILENCE_THRESHOLD, Engine, cut_phrase, linear_to_db
from kameraklipp.logbook import LogBook
from kameraklipp.settings import Settings, load_settings, log_dir, save_settings, settings_from_dict, settings_path

_YES = {"j", "ja", "y", "yes"}


class App:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        settings_file: Path | None = None,
        log_directory: Path | None = None,
        wav_path: Path | None = None,
        wav_channel: int = 0,
        companion_override: tuple[str, int] | None = None,
        fast_wav: bool = False,
        seed: int | None = None,
        port: int = 8080,
        press_timeout: float = DEFAULT_TIMEOUT,
    ):
        self.settings_file = settings_file if settings_file is not None else settings_path()
        warning = None
        if settings is None:
            settings, warning = load_settings(self.settings_file)
        self.settings = settings
        self.log = LogBook(log_directory if log_directory is not None else log_dir())
        if warning:
            self.log.event("fel", warning)
        self.engine = Engine(self.settings, random.Random(seed) if seed is not None else random.Random())
        self.wav_path = wav_path
        self.wav_channel = wav_channel
        self.fast_wav = fast_wav
        self.companion_override = companion_override
        self.press_timeout = press_timeout
        self.port = port
        self.bind_host = "0.0.0.0"
        self.now = 0.0
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self.file_done = threading.Event()
        self._httpd = None
        self._http_thread: threading.Thread | None = None
        self._audio_thread: threading.Thread | None = None
        self._live: LiveInput | None = None
        self._opened_key: tuple[str, int] | None = None
        self.device_error: str | None = None
        self.before_press = None
        self._session = 0
        self._press_inflight = False
        self._press_thread: threading.Thread | None = None
        self._settings_lock = threading.Lock()
        self._settings_generation = 0
        self._sigint_count = 0
        self._handled_sigint = 0
        self._sigterm = False
        self._links_cache: dict | None = None
        self._links_at = 0.0
        self._meter_clients = 0
        self._meter_lock = threading.Lock()
        if wav_path is not None:
            self.source_label = f"Ljudfil: {wav_path.name}"
        elif settings.audio_device:
            self.source_label = settings.audio_device
        else:
            self.source_label = "Ingen ljudkälla vald"

    def start(self) -> None:
        from kameraklipp.web import QuietHTTPServer, make_handler

        try:
            self._httpd = QuietHTTPServer((self.bind_host, self.port), make_handler(self))
        except OSError as exc:
            raise SystemExit(f"Port {self.port} är upptagen. Stäng det andra programmet eller välj --port. ({exc})") from exc
        self.port = self._httpd.server_address[1]
        self._http_thread = threading.Thread(target=self._httpd.serve_forever, name="kameraklipp-http", daemon=True)
        self._http_thread.start()
        target = self._run_wav if self.wav_path is not None else self._run_live
        self._audio_thread = threading.Thread(target=target, name="kameraklipp-audio", daemon=True)
        self._audio_thread.start()

    def wait_until_stopped(self) -> None:
        while not self._stopped.is_set():
            if self._sigterm:
                self.shutdown()
                return
            count = self._sigint_count
            if count != self._handled_sigint:
                self._handled_sigint = count
                self._on_ctrl_c()
                continue
            self._stopped.wait(0.1)

    def note_sigint(self) -> None:
        self._sigint_count += 1

    def note_sigterm(self) -> None:
        self._sigterm = True

    def _on_ctrl_c(self, *, stdin=None, interactive: bool | None = None) -> None:
        import sys

        stream = sys.stdin if stdin is None else stdin
        with self._lock:
            live = self.engine.mode == "live"
            running = self.engine.autopilot
        if not live:
            self.shutdown()
            return
        if live and running:
            question = "Autopiloten är på och läget är Live. Vill du verkligen avsluta?"
        else:
            question = "Läget är Live. Vill du verkligen avsluta?"
        if interactive is None:
            try:
                interactive = bool(stream) and stream.isatty()
            except Exception:
                interactive = False
        if not interactive:
            if self._sigint_count >= 2:
                self.shutdown()
                return
            print(f"\n{question} Tryck Ctrl+C en gång till för att avsluta.", flush=True)
            return
        print(f"\n{question} [j/N] ", end="", flush=True)
        try:
            answer = "" if stream is None else stream.readline()
        except (EOFError, KeyboardInterrupt):
            print("\nAvslutar.", flush=True)
            self.shutdown()
            return
        if answer.strip().lower() in _YES:
            self.shutdown()
        else:
            print("Fortsätter.", flush=True)

    def request_shutdown(self) -> dict:
        """Log the web stop, then shut down on a background thread."""
        if not self._stopped.is_set():
            self.log.event("info", "Avslutas från webbsidan.")
            threading.Thread(target=self.shutdown, name="kameraklipp-stop", daemon=True).start()
        return {"ok": True, "stopping": True}

    def shutdown(self) -> None:
        with self._lock:
            self._session += 1
            self.engine.autopilot = False
            self.engine.wait_until = None
            self.engine.armed_at = None
        already = self._stopped.is_set()
        self._stopped.set()
        live = self._live
        self._live = None
        if live is not None:
            live.stop()
        server = self._httpd
        if server is not None and not already:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        thread = self._audio_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)
        press = self._press_thread
        if press is not None and press is not threading.current_thread():
            press.join(timeout=2)

    def set_autopilot(self, on: bool) -> dict:
        message = ""
        with self._lock:
            if on:
                allowed, message = self._arm_check_locked()
                if not allowed:
                    self.engine.input_warning = message
                    state = False
                else:
                    self._session += 1
                    self.engine.set_autopilot(True, self.now)
                    state = True
            else:
                self._session += 1
                self.engine.set_autopilot(False, self.now)
                state = False
            autopilot = self.engine.autopilot
        if not on:
            self.log.event("info", "Autopiloten är av. Inga fler knapptryck.")
        elif state:
            self.log.event("info", "Autopiloten är på.")
        return {"ok": (not on) or state, "autopilot": autopilot, "error": message or None}

    def _arm_check_locked(self) -> tuple[bool, str]:
        """Start only when a source is actually open. Tests that drive advance() have no audio thread."""
        if self.wav_path is not None or self._audio_thread is None:
            return True, ""
        if self._device_is_open_locked():
            return True, ""
        if self.settings.audio_device:
            # Ask the listen loop to try the open again. Do not arm while that is outstanding.
            self._opened_key = None
            return False, "Ljudkällan är inte öppen. Appen försöker igen. Starta när den är igång."
        return False, "Välj en ljudkälla i inställningarna innan du startar."

    def _device_is_open_locked(self) -> bool:
        live = self._live
        if live is None or live.error or live.finished:
            return False
        return bool(live.active)

    def set_mode(self, mode: str, confirm: bool = False) -> dict:
        if mode == "live" and not confirm:
            return {
                "ok": False,
                "need_confirm": True,
                "message": "Live trycker på dina knappar i Companion. Bytet sker i sändningen.",
            }
        with self._lock:
            if mode == "live":
                self.engine.set_mode("live")
            elif mode == "repetition":
                self.engine.set_mode("repetition")
            else:
                raise ValueError("Okänt läge.")
            current = self.engine.mode
        if current == "live":
            self.log.event("info", "Läget är Live. Knapptryck går till Companion.")
        else:
            self.log.event("info", "Läget är Repetition. Inget skickas till Companion.")
        return {"ok": True, "mode": current}

    def update_settings(self, data: dict) -> Settings:
        if not isinstance(data, dict):
            raise ValueError("Inställningarna måste vara ett objekt.")
        patch = dict(data)
        camera_enabled = patch.pop("camera_enabled", None)
        with self._lock:
            merged = self.settings.to_dict()
            merged.update(patch)
            if camera_enabled is not None:
                _apply_camera_enabled(merged, camera_enabled)
            fresh = settings_from_dict(merged)
            previous = (self.settings.audio_device, self.settings.audio_channel)
            self.settings = fresh
            self.engine.settings = fresh
            if self.wav_path is None:
                self.source_label = fresh.audio_device or "Ingen ljudkälla vald"
                if (fresh.audio_device, fresh.audio_channel) != previous:
                    self._opened_key = None
                    self.engine.stopped_by_device = False
                    self.engine.device_warning = None
            self._settings_generation += 1
            generation = self._settings_generation
        with self._settings_lock:
            with self._lock:
                current = generation == self._settings_generation
            if current:
                save_settings(fresh, self.settings_file)
        return fresh

    def test_companion(self, host: str, port: int) -> dict:
        result = test_connection(host, port, timeout=self.press_timeout)
        with self._lock:
            self.engine.companion_ok = result.ok
            self.engine.companion_detail = result.detail
        if result.ok:
            self.log.event("info", "Companion svarade på testet.")
        else:
            self.log.event("fel", f"Test av Companion misslyckades: {result.detail}")
        return {"ok": result.ok, "detail": result.detail, "status": result.status}

    def advance(self, dt: float, level: float, *, async_press: bool = False) -> None:
        """Feed one block of audio. At most one Companion press, and only in Live.

        The live listen loop passes async_press so the POST does not stall the lamp
        or device-loss detection. A second cut while a press is in flight is dropped,
        not retried.
        """
        records: list[tuple] = []
        job = None
        with self._lock:
            self.now += dt
            cut = self.engine.update_audio(self.now, level, dt)
            records.extend(self._lamp_records())
            if cut is not None:
                if self.engine.mode != "live" or not self.engine.autopilot:
                    records.append(_would_record(cut))
                elif self._press_inflight:
                    records.append(
                        ("fel", "Ett tryck pågår redan. Det här klippet skickas inte och görs inte om.", "")
                    )
                else:
                    host, port = self._target_locked()
                    self._press_inflight = True
                    job = (cut, host, port, cut.page, cut.row, cut.column, self.press_timeout, self._session)
        self._write_logs(records)
        if job is None:
            return
        if async_press:
            thread = threading.Thread(
                target=self._press_job,
                args=job,
                name="kameraklipp-press",
                daemon=True,
            )
            self._press_thread = thread
            thread.start()
            return
        self._press_job(*job)

    def _press_job(self, cut, host, port, page, row, column, timeout, session) -> None:
        try:
            hook = self.before_press
            if hook is not None:
                hook(self)
            records: list[tuple] = []
            send = True
            with self._lock:
                if session != self._session or not self.engine.autopilot:
                    records.append(("fel", "Inget knapptryck: autopiloten slogs av innan trycket.", ""))
                    send = False
                elif self.engine.mode != "live":
                    records.append(_would_record(cut))
                    send = False
            self._write_logs(records)
            if not send:
                return
            result = press_button(host, port, page, row, column, timeout=timeout)
            records = []
            with self._lock:
                if session != self._session:
                    records.append(
                        (
                            "fel",
                            "Ett tryck hann iväg efter att autopiloten startats om. Det räknas inte in i den nya omgången.",
                            "",
                        )
                    )
                elif result.ok:
                    self.engine.note_companion(True, result.detail)
                    records.append(_cut_record(cut))
                else:
                    self.engine.note_companion(False, result.detail)
                    records.extend(_failure_records(cut, result.detail, self.engine.stopped_by_companion))
            self._write_logs(records)
        finally:
            with self._lock:
                self._press_inflight = False

    def status(self) -> dict:
        with self._lock:
            engine = self.engine
            current = None
            if engine.current is not None:
                current = {
                    "number": engine.current.number,
                    "name": engine.current.name,
                    "label": f"{engine.current.number:02d} – {engine.current.name}",
                }
            cameras = []
            for index, camera in enumerate(self.settings.cameras, start=1):
                cameras.append(
                    {
                        "number": index,
                        "name": camera.name,
                        "enabled": camera.enabled,
                        "page": camera.page,
                        "row": camera.row,
                        "column": camera.column,
                        "active": engine.current is not None and engine.current.number == index,
                    }
                )
            latest, window_peak, flashed = engine.take_meter_window()
            threshold = engine.peak_threshold()
            companion_text = "ej testad"
            if engine.companion_ok is True:
                companion_text = "ansluten"
            elif engine.companion_ok is False:
                companion_text = "tappad"
            payload = {
                "version": "1.0.2",
                "autopilot": engine.autopilot,
                "mode": engine.mode,
                "lamp": engine.lamp,
                "lamp_text": engine.lamp_text,
                "warning": engine.banner(),
                "level": latest,
                "meter": {
                    "db": round(linear_to_db(latest), 1),
                    "peak_db": round(linear_to_db(window_peak), 1),
                    "baseline_db": round(linear_to_db(engine.baseline), 1),
                    "threshold_db": round(linear_to_db(threshold), 1),
                    "margin_db": round(engine.peak_margin_db(), 1),
                    "ratio_db": round(engine.peak_ratio_db(), 1),
                    "baseline_silent": engine.baseline <= SILENCE_THRESHOLD,
                    "is_peak": flashed,
                },
                "companion_ok": engine.companion_ok,
                "companion_text": companion_text,
                "companion_detail": engine.companion_detail,
                "current_camera": current,
                "cameras": cameras,
                "log": [entry["display"] for entry in self.log.recent()],
                "settings": self.settings.to_dict(),
                "source_label": self.source_label,
                "file_done": self.file_done.is_set(),
                "mixer_label": "ATEM" if self.settings.mixer == "atem" else "Annan mixer via Companion",
                "mock_companion": self.companion_override is not None,
                "wav": self.wav_path is not None,
            }
        payload["links"] = self.links()
        return payload

    def meter_frame(self) -> dict:
        """Compact live meter. Does not consume the status peak window."""
        with self._lock:
            latest, window_peak, flashed = self.engine.display_meter()
            threshold = self.engine.peak_threshold()
            return {
                "db": round(linear_to_db(latest), 1),
                "peak_db": round(linear_to_db(window_peak), 1),
                "baseline_db": round(linear_to_db(self.engine.baseline), 1),
                "threshold_db": round(linear_to_db(threshold), 1),
                "margin_db": round(self.engine.peak_margin_db(), 1),
                "ratio_db": round(self.engine.peak_ratio_db(), 1),
                "baseline_silent": self.engine.baseline <= SILENCE_THRESHOLD,
                "is_peak": flashed,
            }

    def open_meter_client(self, limit: int = 4) -> bool:
        with self._meter_lock:
            if self._meter_clients >= limit:
                return False
            self._meter_clients += 1
            return True

    def close_meter_client(self) -> None:
        with self._meter_lock:
            if self._meter_clients > 0:
                self._meter_clients -= 1

    def links(self) -> dict:
        now = time.monotonic()
        cached = self._links_cache
        if cached is not None and now - self._links_at < 30 and cached.get("local", "").endswith(f":{self.port}"):
            return cached
        local = f"http://localhost:{self.port}"
        ip = lan_ip()
        ip_url = f"http://{ip}:{self.port}" if ip else None
        name = local_hostname()
        name_url = f"http://{name}:{self.port}" if name else None
        qr_target = ip_url or name_url or local
        cached = {"local": local, "ip": ip_url, "name": name_url, "qr": qr_target}
        self._links_cache = cached
        self._links_at = now
        return cached

    def print_banner(self) -> None:
        links = self.links()
        print()
        print("Kameraklipp – Auto Pilot")
        print(f"På den här datorn:     {links['local']}")
        if links["ip"]:
            print(f"På iPad och nätverket: {links['ip']}")
        if links["name"]:
            print(f"Namn på nätverket:     {links['name']}")
        if not links["ip"] and not links["name"]:
            print("Ingen nätverksadress hittades. iPaden når inte localhost.")
        print("QR-koden för iPad-länken visas i kontrollrummet.")
        if self.wav_path is not None:
            print(f"Testläge: ljudfil {self.wav_path}")
        if self.companion_override is not None:
            host, port = self.companion_override
            print(f"Testläge: låtsas-Companion på {host}:{port}. Inget går till en riktig Companion.")
        print("Avsluta med Ctrl+C.")
        print()

    def _run_wav(self) -> None:
        try:
            self._play_wav()
        except Exception as exc:
            self._audio_thread_failed(exc)
        finally:
            self.file_done.set()

    def _play_wav(self) -> None:
        try:
            samples, rate = read_wav(self.wav_path, self.wav_channel)
            blocks = list(iter_levels(samples, rate))
        except (OSError, AudioDeviceError, ValueError) as exc:
            self.log.event("fel", f"Kunde inte läsa ljudfilen: {exc}")
            return
        while not self._stopped.is_set():
            with self._lock:
                running = self.engine.autopilot
            if running:
                break
            if self._stopped.wait(0.02):
                self.file_done.set()
                return
        for dt, level in blocks:
            if self._stopped.is_set():
                break
            if not self.fast_wav:
                self._sleep_unless_stopped(dt)
                if self._stopped.is_set():
                    break
                while not self._stopped.is_set():
                    with self._lock:
                        running = self.engine.autopilot
                    if running:
                        break
                    if self._stopped.wait(0.05):
                        break
            if self._stopped.is_set():
                break
            self.advance(dt, level)

    def _run_live(self) -> None:
        try:
            self._listen_live()
        except Exception as exc:
            self._audio_thread_failed(exc)
        finally:
            self._close_live()

    def _listen_live(self) -> None:
        last = time.monotonic()
        while not self._stopped.is_set():
            with self._lock:
                device = self.settings.audio_device
                channel = self.settings.audio_channel
                self.engine.input_warning = None if device else "Ingen ljudkälla är vald."
            key = (device, channel) if device else None
            if key is None:
                self._close_live()
                self._opened_key = None
            elif key != self._opened_key:
                self._close_live()
                try:
                    live = LiveInput(device, channel)
                    live.start()
                except Exception as exc:
                    self._mark_device_lost(str(exc), key)
                    self._sleep_unless_stopped(0.5)
                    continue
                with self._lock:
                    if (self.settings.audio_device, self.settings.audio_channel) != key:
                        live.stop()
                        self._opened_key = None
                        continue
                    self._live = live
                    self._opened_key = key
                    self.device_error = None
                    self.engine.stopped_by_device = False
                    self.engine.device_warning = None
            live = self._live
            if live is not None and (live.error or live.finished or not live.active):
                detail = live.error or "Ljudkällan försvann"
                self._close_live()
                self._mark_device_lost(detail, key)
                self._sleep_unless_stopped(0.5)
                continue
            now = time.monotonic()
            dt = now - last
            last = now
            if live is None:
                with self._lock:
                    armed = self.engine.autopilot
                if armed:
                    self._mark_device_lost(self.device_error or "Ingen ljudkälla är öppen.", key)
                level = 0.0
            else:
                level, _meter = live.consume()
            if dt > 0:
                self.advance(dt, level, async_press=True)
            self._sleep_unless_stopped(0.05)

    def _audio_thread_failed(self, exc: Exception) -> None:
        with self._lock:
            self._session += 1
            self.engine.autopilot = False
            self.engine.wait_until = None
            self.engine.armed_at = None
        self.log.event("fel", f"Ljudtråden stannade: {exc}. Inga fler knapptryck.")

    def _mark_device_lost(self, detail: str, key) -> None:
        self.device_error = detail
        with self._lock:
            already = self.engine.stopped_by_device and self.engine.device_warning
            self.engine.note_device_lost(detail)
            # Set the key in this same section. Nothing after the log may assign it again,
            # or a Start during the log would be overwritten and leave autopilot pressing.
            self._opened_key = key
        if not already:
            self.log.event("fel", f"Appen har stannat: ljudet saknas. {detail}")

    def _close_live(self) -> None:
        live = self._live
        self._live = None
        if live is not None:
            live.stop()

    def _sleep_unless_stopped(self, seconds: float) -> None:
        if seconds > 0:
            self._stopped.wait(seconds)

    def _lamp_records(self) -> list[tuple]:
        event = self.engine.lamp_event
        self.engine.lamp_event = None
        if event is None:
            return []
        previous, lamp = event
        if lamp == "orange":
            text = "Signallampa orange: signalen har varit noll."
        elif lamp == "red":
            text = "Signallampa röd: Ingen signal."
        elif lamp == "green" and previous in ("orange", "red"):
            text = "Signallampa grön: signalen är tillbaka."
        elif lamp == "green":
            text = "Signallampa grön: signal aktiv."
        else:
            return []
        return [("signal", text, "")]

    def _write_logs(self, records: list[tuple]) -> None:
        for kind, display, extra in records:
            self.log.event(kind, display, extra)

    def _target_locked(self) -> tuple[str, int]:
        if self.companion_override is not None:
            return self.companion_override
        return self.settings.companion_host, self.settings.companion_port


def _would_record(cut) -> tuple:
    return ("repetition", cut_phrase(cut, would=True), f"[knapp {cut.page}/{cut.row}/{cut.column}]")


def _cut_record(cut) -> tuple:
    return ("live", cut_phrase(cut, would=False), f"[knapp {cut.page}/{cut.row}/{cut.column}]")


def _failure_records(cut, detail: str, stopped: bool) -> list[tuple]:
    seconds = int(round(cut.seconds_since_previous))
    records = [
        (
            "fel",
            f"Companion: {detail}. Klipp till kamera {cut.number} efter {seconds} s gjordes inte om.",
            f"[knapp {cut.page}/{cut.row}/{cut.column}]",
        )
    ]
    if stopped:
        records.append(("fel", "Autopiloten är avstängd efter två misslyckade tryck i rad. Inga fler tryck görs.", ""))
    return records


def _apply_camera_enabled(merged: dict, patch) -> None:
    if not isinstance(patch, dict):
        raise ValueError("Kameran är ogiltig.")
    index = patch.get("index")
    enabled = patch.get("enabled")
    if isinstance(index, bool) or not isinstance(index, int):
        raise ValueError("Kameran är ogiltig.")
    cameras = merged.get("cameras")
    if not isinstance(cameras, list) or index < 0 or index >= len(cameras):
        raise ValueError("Kameran finns inte.")
    if not isinstance(enabled, bool):
        raise ValueError("Kameran ska vara med eller inte.")
    cameras[index]["enabled"] = enabled


def lan_ip() -> str | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()
    if not ip or ip.startswith("127."):
        return None
    return ip


def local_hostname() -> str | None:
    raw = socket.gethostname().split(".")[0].replace(" ", "-").strip()
    if not raw:
        return None
    cleaned = "".join(character if character.isalnum() or character == "-" else "-" for character in raw)
    cleaned = cleaned.strip("-")
    if not cleaned:
        return None
    return f"{cleaned}.local"
