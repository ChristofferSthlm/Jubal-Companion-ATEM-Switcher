"""Run the example WAV through the app and a mock Companion, then print the cut log.

Usage (from the repo root):

    python tester/provkorning.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from kameraklipp.audio import write_example_wav
from kameraklipp.settings import Settings

from test_sample import _run
from support import AppCase


class _Printer(AppCase):
    def runTest(self) -> None:  # noqa: N802 - unittest hook, not used
        return


def main() -> int:
    case = _Printer()
    case.setUp()
    try:
        _app, lines, posts = _run(case, Settings(), "live")
        print("=== klipplogg ===")
        for line in lines:
            if "klipp till kamera" in line or "fel  " in line or "signal" in line:
                print(line)
        print("=== låtsas-Companion ===")
        for press in posts:
            print(f"POST {press['path']} -> ok")
    finally:
        case.doCleanups()
    return 0


if __name__ == "__main__":
    sys.exit(main())
