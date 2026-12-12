#!/bin/bash
# Double-click on a Mac to open Terminal and start Kameraklipp.
cd "$(dirname "$0")" || exit 1

pause() {
  echo "Tryck på retur för att stänga."
  read -r _
}

echo "Kameraklipp startar…"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 hittades inte."
  echo "Installera Python 3.12 eller nyare från https://www.python.org/downloads/"
  pause
  exit 1
fi

PY_OK=$(python3 -c 'import sys; print("ok" if sys.version_info >= (3, 12) else "old")')
if [ "$PY_OK" != "ok" ]; then
  echo "Python är för gammalt. Installera 3.12 eller nyare från python.org."
  pause
  exit 1
fi

install_deps() {
  .venv/bin/python -m pip install --upgrade pip &&
    .venv/bin/python -m pip install -r requirements.txt
}

if [ ! -x ".venv/bin/python" ]; then
  echo "Första starten: skapar en verktygslåda och hämtar tilläggen. Det kan ta en stund."
  python3 -m venv .venv || {
    echo "Kunde inte skapa verktygslådan."
    pause
    exit 1
  }
  install_deps || {
    echo "Kunde inte installera tilläggen. Kontrollera nätverket och försök igen."
    pause
    exit 1
  }
fi

if ! .venv/bin/python -c "import kameraklipp" >/dev/null 2>&1; then
  echo "Verktygslådan är ofullständig. Hämtar tilläggen igen."
  install_deps || {
    echo "Kunde inte installera tilläggen. Kontrollera nätverket och försök igen."
    pause
    exit 1
  }
fi

if ! .venv/bin/python -c "import kameraklipp" >/dev/null 2>&1; then
  echo "Kameraklipp kan inte starta. Verktygslådan är fortfarande trasig."
  pause
  exit 1
fi

.venv/bin/python -m kameraklipp
status=$?
if [ "$status" -ne 0 ]; then
  echo "Kameraklipp avslutades med ett fel (kod ${status})."
  pause
  exit "$status"
fi
exit 0
