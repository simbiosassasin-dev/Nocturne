#!/usr/bin/env bash
# Nocturne 2.15 — установка на телефон (Arch Linux под proot / Omalauncher).
# Использует то же общее ядро core/, что и десктоп на ПК.
set -eu
HERE="$(cd "$(dirname "$0")/.." && pwd)"
APP="/opt/nocturne"
DATA="/root/.local/share/nocturne"

echo "== Nocturne 2.15: установка на телефон =="

if command -v pacman >/dev/null 2>&1; then
  echo "-> Проверяю mpv, yt-dlp, python..."
  pacman -S --needed mpv yt-dlp python || echo "   pacman не смог доставить пакеты — продолжаем"
fi

echo "-> Кладу общее ядро в $APP ..."
mkdir -p "$APP" /root/.local/bin "$DATA/cache" "$DATA/run"
cp -r "$HERE/core" "$APP/"
cat > /root/.local/bin/nocturne << 'EOF'
#!/usr/bin/env bash
export NOCTURNE_HOME="${NOCTURNE_HOME:-/root/.local/share/nocturne}"
export NOCTURNE_DEVICE_NAME="${NOCTURNE_DEVICE_NAME:-Телефон Nocturne}"
export PYTHONPATH="/opt/nocturne${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m core.cli "$@"
EOF
chmod +x /root/.local/bin/nocturne

echo "-> Переношу существующие данные из старой папки omusic (если есть)..."
NOCTURNE_HOME="$DATA" PYTHONPATH="$APP" python3 -m core.cli migrate \
  /root/.local/share/omusic "$DATA" >/dev/null 2>&1 || true

echo "-> Кладу интерфейс OWL ..."
mkdir -p "$HOME/.config/omalauncher/widgets" /tmp
cp -f "$HERE/phone/Nocturne.owl" "$HOME/.config/omalauncher/widgets/Nocturne.owl"

echo "-> Готово. Открой Nocturne, вкладка «Синхр.», введи адрес ПК и код."
echo "   Проверить OWL: owl-check ~/.config/omalauncher/widgets/Nocturne.owl"
