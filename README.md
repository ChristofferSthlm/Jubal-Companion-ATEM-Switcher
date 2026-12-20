# Kameraklipp

Auto Pilot for an ATEM (or any other mixer Bitfocus Companion can press a button on). Version 1.0.2 is a Python program on the Mac. It listens to one audio channel, and it cuts by sending `POST /api/location/<page>/<row>/<column>/press` to Companion. It never talks to the mixer.

The Swedish start guide for the owner is [LÄS-MIG.md](LÄS-MIG.md).

## Develop

Python 3.12 or newer. Pinned dependencies are in `requirements.txt`.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m kameraklipp
```

File test, with a mock Companion and no live device:

```bash
.venv/bin/python -m kameraklipp --wav testljud/exempel.wav --mock-companion
```

Tests (the same command GitHub Actions runs on Ubuntu and macOS):

```bash
PYTHONPATH=. python -m unittest discover -s tester -v
```

On Linux, `sounddevice` needs PortAudio (`libportaudio2`). macOS wheels ship it.

The program is GPL-3.0-or-later. See [LICENSE](LICENSE).
