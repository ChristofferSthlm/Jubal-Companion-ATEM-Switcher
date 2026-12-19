# Kameraklipp 1.0 — GPL-3.0-or-later. See LICENSE.

"""Start Kameraklipp from the terminal: python -m kameraklipp"""

from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path

from kameraklipp.app import App
from kameraklipp.companion import MockCompanion


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="kameraklipp",
        description="Kameraklipp – Auto Pilot. Lyssnar på ljud och trycker på knappar i Companion.",
    )
    parser.add_argument("--wav", type=Path, help="Läs en WAV-fil i stället för en ljudkälla")
    parser.add_argument("--wav-channel", type=int, default=1, help="Kanal i ljudfilen, räknat från 1")
    parser.add_argument("--mock-companion", action="store_true", help="Starta en låtsas-Companion för test")
    parser.add_argument("--fast", action="store_true", help="Spela ljudfilen så fort det går")
    parser.add_argument("--port", type=int, default=8080, help="Port för kontrollrummet (standard 8080)")
    parser.add_argument("--seed", type=int, default=None, help="Frö för slumpen, bara för test")
    parser.add_argument("--data-dir", type=Path, default=None, help="Mapp för inställningar och logg")
    return parser.parse_args(argv)


def install_signals(app: App) -> None:
    signal.signal(signal.SIGINT, lambda *_args: app.note_sigint())
    signal.signal(signal.SIGTERM, lambda *_args: app.note_sigterm())
    # Closing the Terminal window sends SIGHUP. Stop the same way as SIGTERM.
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, lambda *_args: app.note_sigterm())


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.wav_channel < 1:
        print("Kanalen räknas från 1.", file=sys.stderr)
        return 2
    if args.data_dir is not None:
        os.environ["KAMERAKLIPP_DATA"] = str(args.data_dir)
    mock = None
    override = None
    if args.mock_companion:
        mock = MockCompanion()
        override = ("127.0.0.1", mock.start())
    app = App(
        wav_path=args.wav,
        wav_channel=args.wav_channel - 1,
        companion_override=override,
        fast_wav=args.fast,
        seed=args.seed,
        port=args.port,
    )
    install_signals(app)
    try:
        app.start()
        app.print_banner()
        app.wait_until_stopped()
    finally:
        app.shutdown()
        if mock is not None:
            mock.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
