"""Точка входа мобильного приложения Nocturne (Flet / Android APK)."""
import os
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)

if os.path.isdir(os.path.join(_HERE, "core")):
    sys.path.insert(0, _HERE)
else:
    sys.path.insert(0, _ROOT)

# На Android Flet выделяет безопасную директорию приложения через FLET_APP_STORAGE_DATA
_ANDROID_DATA = os.environ.get("FLET_APP_STORAGE_DATA")
if _ANDROID_DATA:
    os.environ.setdefault("NOCTURNE_HOME", os.path.join(_ANDROID_DATA, "nocturne"))
else:
    os.environ.setdefault("NOCTURNE_HOME", os.path.join(os.path.expanduser("~"), ".local", "share", "nocturne"))

os.environ.setdefault("NOCTURNE_DEVICE_NAME", "Телефон Nocturne")

import flet as ft  # noqa: E402


def main(page: ft.Page):
    try:
        from core import paths
        paths.ensure_dirs()
        try:
            from ui import NocturneApp
        except ImportError:
            from phone.ui import NocturneApp
        NocturneApp(page)
    except Exception:
        err = traceback.format_exc()
        page.bgcolor = "#121212"
        page.add(
            ft.SafeArea(
                content=ft.Column(
                    [
                        ft.Text("Ошибка запуска Nocturne:", color="red", size=18, weight=ft.FontWeight.BOLD),
                        ft.Text(err, color="white", size=12, selectable=True),
                    ],
                    scroll=ft.ScrollMode.AUTO,
                ),
                expand=True,
            )
        )


if __name__ == "__main__":
    ft.run(main)
