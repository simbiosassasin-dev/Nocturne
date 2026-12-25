#!/usr/bin/env bash
# Установка нативного Nocturne на ПК (Linux, Wayland/X11).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
VENV="${NOCTURNE_VENV:-$HOME/.local/share/nocturne/venv}"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" \
         "$HOME/.local/share/icons/hicolor/scalable/apps" \
         "$HOME/.local/share/nocturne"

echo "== Nocturne: установка на ПК =="
if [ ! -x "$VENV/bin/python" ]; then
  echo "-> Создаю venv: $VENV"
  python3 -m venv "$VENV"
fi
if ! "$VENV/bin/python" -c "import PySide6" >/dev/null 2>&1; then
  echo "-> Ставлю PySide6 в venv..."
  "$VENV/bin/pip" install --upgrade pip PySide6
fi

ln -sf "$HERE/bin/nocturne" "$HOME/.local/bin/nocturne"
cp -f "$HERE/desktop/nocturne.desktop" "$HOME/.local/share/applications/nocturne.desktop"
sed -i "s|^Exec=nocturne$|Exec=$HOME/.local/bin/nocturne|" \
  "$HOME/.local/share/applications/nocturne.desktop"
cp -f "$HERE/desktop/nocturne.svg" \
  "$HOME/.local/share/icons/hicolor/scalable/apps/nocturne.svg"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

# Перенос старых данных, если они ещё не импортированы
PYTHONPATH="$HERE" "$VENV/bin/python" -m core.cli migrate \
  "$HOME/.local/share/omusic" "/root/.local/share/omusic" >/dev/null 2>&1 || true

echo "-> Готово. Запуск: nocturne  (или выбери Nocturne в меню приложений)"
