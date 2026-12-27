# Nocturne 2.15

Одна общая кодовая база для ПК и телефона:

* `core/` — поиск, история, статистика, плейлисты, источники, кэш, LAN-синхронизация, абстракция аудиобэкенда;
* `desktop/` — нативное ПК-приложение на PySide6 (mpv);
* `phone/` — мобильное приложение на Flet (`flet_audio`) + legacy-виджет `Nocturne.owl`;
* `.github/workflows/build-apk.yml` — облачная сборка APK.

## Быстрый предпросмотр мобильного интерфейса на ПК

```bash
cd /var/home/simbios/nocturne
PYTHONPATH=. /var/home/simbios/.local/share/nocturne/mobile-venv/bin/flet run phone --web
```

Открой адрес, который напечатает Flet (по умолчанию `http://127.0.0.1:8550`).
Для окна вместо браузера убери `--web` (нужен Flet desktop client).

## Сборка APK без Android SDK на ПК

Никакой тяжёлый SDK локально не нужен. Создай git-репозиторий в корне `nocturne`,
добавь remote GitHub и сделай `git push`:

```bash
cd /var/home/simbios/nocturne
git init
git add .
git commit -m "Nocturne 2.15"
git remote add origin https://github.com/<твой-логин>/nocturne.git
git push -u origin main
```

GitHub Actions (`Build Nocturne APK`) сам:
1. копирует общий `core/` в `phone/core`,
2. ставит `flet==1.2.0` и `flet-audio==1.2.0`,
3. выполняет `flet build apk phone`,
4. кладёт `Nocturne.apk` в **Artifacts** и прикрепляет к релизу **latest-apk** (Releases).

Из Releases можно скачать `Nocturne.apk` и отправить друзьям. Каждый новый пуш обновляет APK в том же релизе.

## Синхронизация ПК ↔ телефон

* На ПК: `nocturne` → вкладка «Синхронизация» → 6-значный код и IP в локальной сети.
* На телефоне: вкладка «Офлайн и Настройки» → «Найти ПК» или вручную `http://<IP-ПК>:8750` + код → «Сопрячь».
* Общие: история, статистика, плейлисты, источники. Локальные: очередь и позиция воспроизведения.
