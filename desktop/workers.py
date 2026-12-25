"""Фоновые потоки для поиска и синхронизации (не блокируют GUI)."""
from PySide6.QtCore import QThread, Signal

from core import search as search_mod, sync as sync_mod


class SearchWorker(QThread):
    done = Signal(list)
    failed = Signal(str)

    def __init__(self, query, parent=None):
        super().__init__(parent)
        self.query = query

    def run(self):
        try:
            self.done.emit(search_mod.search(self.query))
        except Exception as e:
            self.failed.emit(str(e))


class SyncWorker(QThread):
    done = Signal(bool, str)

    def __init__(self, url="", code="", device_name="", parent=None):
        super().__init__(parent)
        self.url, self.code, self.device_name = url, code, device_name

    def run(self):
        try:
            if self.code:
                client = sync_mod.SyncClient(self.url, "")
                res = client.pair(self.code, self.device_name)
                client.sync_once()
                self.done.emit(True, "Сопряжено: " + str(res.get("device") or self.url))
            else:
                cfg = sync_mod.load_config()
                client = sync_mod.SyncClient(cfg.get("server_url", ""), cfg.get("token", ""))
                client.sync_once()
                self.done.emit(True, "Синхронизировано")
        except Exception as e:
            self.done.emit(False, str(e)[:160])


class DiscoverWorker(QThread):
    done = Signal(list)

    def run(self):
        self.done.emit(sync_mod.discover(1.5))
