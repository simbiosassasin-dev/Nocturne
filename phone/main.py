"""Точка входа мобильного приложения Nocturne (Flet / Android APK).

Локальный предпросмотр на ПК:
    cd /var/home/simbios/nocturne
    PYTHONPATH=. .local/share/nocturne/mobile-venv/bin/flet run phone
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)

# При сборке APK ядро core/ копируется внутрь phone/core workflow'ом.
if os.path.isdir(os.path.join(_HERE, "core")):
    sys.path.insert(0, _HERE)
else:
    sys.path.insert(0, _ROOT)

os.environ.setdefault("NOCTURNE_HOME", os.path.join(os.path.expanduser("~"), ".local", "share", "nocturne"))
os.environ.setdefault("NOCTURNE_DEVICE_NAME", "Телефон Nocturne")

from core import paths  # noqa: E402
paths.ensure_dirs()

import flet as ft  # noqa: E402

try:
    from ui import NocturneApp
except ImportError:
    from phone.ui import NocturneApp


def main(page: ft.Page):
    NocturneApp(page)


if __name__ == "__main__":
    ft.run(main)
