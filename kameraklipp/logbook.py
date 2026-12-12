# Kameraklipp 1.0 — GPL-3.0-or-later. See LICENSE.

"""One text file per day: every cut, every error, every signal-lamp change."""

from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path


class LogBook:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.entries: list[dict] = []
        self._lock = threading.Lock()

    def event(self, kind: str, display: str, file_extra: str = "") -> str:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        clock = stamp[11:]
        extra = f"  {file_extra}" if file_extra else ""
        line = f"{stamp}  {kind}  {display}{extra}"
        shown = f"{clock}  {display}"
        path = self.directory / f"kameraklipp-{datetime.now():%Y-%m-%d}.log"
        with self._lock:
            self.entries.append({"kind": kind, "display": shown, "line": line})
            if len(self.entries) > 200:
                self.entries = self.entries[-200:]
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        if not os.environ.get("KAMERAKLIPP_QUIET"):
            print(line, flush=True)
        return line

    def recent(self, limit: int = 40) -> list[dict]:
        with self._lock:
            return list(self.entries[-limit:])

    def displays(self) -> list[str]:
        return [entry["display"] for entry in self.recent(200)]
