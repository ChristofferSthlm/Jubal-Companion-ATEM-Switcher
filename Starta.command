#!/bin/bash
# Double-click on a Mac to open Terminal and start Kameraklipp.
cd "$(dirname "$0")" || exit 1

pause() {
  echo "Tryck på retur för att stänga."
  read -r _
}

install_jubal_launcher() {
  # Never fail the start if the shortcut cannot be written.
  local starta bin launcher zshrc path_line wanted current changed
  starta="$(pwd)/Starta.command"
  bin="${HOME}/.local/bin"
  launcher="${bin}/Jubal"
  zshrc="${HOME}/.zshrc"
  path_line='export PATH="$HOME/.local/bin:$PATH"'
  wanted="$(printf '#!/bin/bash\n# Start Kameraklipp from any Terminal window.\nexec %s "$@"\n' "$(printf '%q' "$starta")")"
  changed=0
  mkdir -p "$bin" 2>/dev/null || return 0
  current=""
  if [ -f "$launcher" ]; then
    current="$(cat "$launcher" 2>/dev/null || true)"
  fi
  if [ "$current" != "$wanted" ]; then
    printf '%s' "$wanted" > "$launcher" 2>/dev/null || return 0
    chmod +x "$launcher" 2>/dev/null || return 0
    changed=1
  elif [ ! -x "$launcher" ]; then
    chmod +x "$launcher" 2>/dev/null || return 0
    changed=1
  fi
  if [ ! -f "$zshrc" ] || ! grep -F "$path_line" "$zshrc" >/dev/null 2>&1; then
    printf '\n%s\n' "$path_line" >> "$zshrc" 2>/dev/null || return 0
    changed=1
  fi
  if [ "$changed" -eq 1 ]; then
    echo "Kommandot Jubal är klart. Öppna ett nytt terminalfönster så kan du starta genom att skriva Jubal."
  fi
  return 0
}

if [ "${1:-}" = "--install-launcher" ]; then
  install_jubal_launcher
  exit 0
fi

install_jubal_launcher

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
