#!/usr/bin/env python3
"""Нативное десктопное приложение Nocturne (PySide6)."""
import base64
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from PySide6.QtCore import Qt, QTimer, QSettings, Signal, QObject
from PySide6.QtGui import QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from core import paths, player, store, sync as sync_mod
from desktop import themes
from desktop import views as v


class Bridge(QObject):
    data_changed = Signal()
    notify = Signal(str)
    theme_changed = Signal()


def app_icon():
    svg_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "nocturne.svg")
    if os.path.exists(svg_path):
        renderer = QSvgRenderer(svg_path)
        pix = QPixmap(256, 256)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        renderer.render(painter)
        painter.end()
        return QIcon(pix)
    return QIcon()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        paths.ensure_dirs()
        self.setWindowTitle("Nocturne")
        self.setWindowIcon(app_icon())
        self.resize(1240, 800)
        self.setMinimumSize(900, 620)
        self.bridge = Bridge()
        self.signals = v.ViewSignals()
        self.manager = sync_mod.SyncManager(on_update=lambda: self.bridge.data_changed.emit())
        self._seeking = False
        self._play_started = 0
        self._queue_key = None
        self._manual_stop = False
        self._auto_next_guard = 0.0

        root = QWidget()
        self.setCentralWidget(root)
        main = QHBoxLayout(root)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        # --- Боковая панель ---
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(230)
        sl = QVBoxLayout(self.sidebar)
        sl.setContentsMargins(14, 20, 14, 14)
        sl.setSpacing(5)
        brand = QHBoxLayout()
        self.brand_rune = QLabel("✦")
        self.brand_rune.setObjectName("big")
        bt = QVBoxLayout()
        bt.addWidget(v.label("NOCTURNE", "brand"))
        bt.addWidget(v.label("музыкальный ритуал · v" + paths.VERSION, "brandSub"))
        brand.addWidget(self.brand_rune)
        brand.addLayout(bt)
        sl.addLayout(brand)
        sl.addSpacing(18)
        self.nav_buttons = {}
        self.pages = {}
        self.page_order = []

        self.sync_badge = QPushButton("● Синхронизация")
        self.sync_badge.setObjectName("nav")
        self.sync_badge.clicked.connect(lambda: self.select("sync"))
        sl.addWidget(self.sync_badge)
        main.addWidget(self.sidebar)

        # --- Правая область ---
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.header = QFrame()
        self.header.setObjectName("header")
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(20, 12, 20, 12)
        self.section_title = v.label("Поиск", "section")
        hl.addWidget(self.section_title, 1)
        self.sync_dot = v.label("", "muted")
        hl.addWidget(self.sync_dot)
        right.addWidget(self.header)

        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)

        self.playerbar = QFrame()
        self.playerbar.setObjectName("playerbar")
        pl = QHBoxLayout(self.playerbar)
        pl.setContentsMargins(16, 8, 16, 8)
        pl.setSpacing(12)
        self.cover = QLabel("✦")
        self.cover.setObjectName("big")
        self.cover.setFixedWidth(44)
        self.cover.setAlignment(Qt.AlignCenter)
        pl.addWidget(self.cover)
        pt = QVBoxLayout()
        self.now_title = v.label("Ничего не играет", "title")
        self.now_artist = v.label("Nocturne", "muted")
        pt.addWidget(self.now_title)
        pt.addWidget(self.now_artist)
        ptw = QWidget()
        ptw.setLayout(pt)
        ptw.setFixedWidth(260)
        pl.addWidget(ptw)

        self.btn_prev = QPushButton("⏮")
        self.btn_prev.setObjectName("icon")
        self.btn_play = QPushButton("▶")
        self.btn_play.setObjectName("play")
        self.btn_play.setFixedWidth(46)
        self.btn_next = QPushButton("⏭")
        self.btn_next.setObjectName("icon")
        self.btn_prev.clicked.connect(self.play_prev)
        self.btn_next.clicked.connect(self.play_next)
        self.btn_play.clicked.connect(self.toggle_play)
        pl.addWidget(self.btn_prev)
        pl.addWidget(self.btn_play)
        pl.addWidget(self.btn_next)

        self.time_lbl = v.label("0:00 / 0:00", "muted")
        self.time_lbl.setFixedWidth(96)
        pl.addWidget(self.time_lbl)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek.sliderReleased.connect(self._seek_done)
        pl.addWidget(self.seek, 1)
        self.cache_lbl = v.label("", "muted")
        self.cache_lbl.setFixedWidth(48)
        pl.addWidget(self.cache_lbl)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(90)
        self.vol.valueChanged.connect(lambda x: player.set_volume(x))
        pl.addWidget(self.vol)
        right.addWidget(self.playerbar)
        main.addLayout(right, 1)

        # --- Экраны ---
        self._add_page("search", "Поиск", "⌕", v.SearchPage(self.signals))
        self._add_page("queue", "Плеер", "▶", v.QueuePage(self.signals))
        self._add_page("history", "История", "◷", v.HistoryPage(self.signals))
        self._add_page("playlists", "Плейлисты", "♫", v.PlaylistsPage(self.signals))
        self._add_page("sources", "Источники", "⚯", v.SourcesPage(self.signals))
        self._add_page("settings", "Настройки", "✧", v.SettingsPage(self.signals))
        self._add_page("sync", "Синхронизация", "⇄", v.SyncPage(self.signals, self.manager))

        for i, (key, title, mark, _) in enumerate(self.page_order):
            b = QPushButton(f"{mark}   {title}")
            b.setObjectName("nav")
            b.clicked.connect(lambda _=False, k=key: self.select(k))
            sl.insertWidget(2 + i, b)
            self.nav_buttons[key] = b
        sl.insertStretch(2 + len(self.page_order), 1)

        # --- Сигналы ---
        self.signals.play_tracks.connect(self.play_tracks)
        self.signals.notify.connect(self.toast)
        self.signals.data_changed.connect(self.reload_all)
        self.signals.theme_changed.connect(self.apply_theme)
        self.signals.open_search.connect(lambda: self.select("search"))
        self.bridge.data_changed.connect(self.reload_all)
        self.bridge.notify.connect(self.toast)
        self.bridge.theme_changed.connect(self.apply_theme)

        self._setup_shortcuts()
        self.apply_theme()
        self.select("search")
        self.reload_all()
        self.manager.start()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(400)

        s = QSettings("Nocturne", "Nocturne")
        if s.value("geometry"):
            self.restoreGeometry(s.value("geometry"))
        self.vol.blockSignals(True)
        self.vol.setValue(int(store.load_prefs().get("volume", 100)))
        self.vol.blockSignals(False)

    def _add_page(self, key, title, mark, page):
        self.pages[key] = page
        self.page_order.append((key, title, mark, page))
        self.stack.addWidget(page)

    def select(self, key):
        page = self.pages.get(key)
        if not page:
            return
        self.stack.setCurrentWidget(page)
        self.section_title.setText(page.title)
        for k, b in self.nav_buttons.items():
            b.setObjectName("navActive" if k == key else "nav")
            b.style().unpolish(b)
            b.style().polish(b)
        if hasattr(page, "reload"):
            page.reload()

    def apply_theme(self):
        tid = store.load_prefs().get("theme", "gothic")
        self.setStyleSheet(themes.qss(tid))
        rune = store.load_prefs().get("rune") or "✦"
        self.brand_rune.setText(rune)
        self.cover.setText(rune)
        if hasattr(self.pages["settings"], "reload"):
            self.pages["settings"].reload()

    def reload_all(self):
        for page in self.pages.values():
            if hasattr(page, "reload"):
                try:
                    page.reload()
                except Exception:
                    pass
        self.apply_theme()

    def play_tracks(self, items, index):
        if not items:
            return
        payload = {"items": list(items), "index": int(index)}
        b = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode()).decode().rstrip("=")
        self._manual_stop = False
        if player.playqueue(b):
            self._play_started = time.time()
            self.toast("▶ " + (items[index].get("title") or "Воспроизведение"))
        else:
            self.toast("Не удалось запустить mpv (проверь PATH)")

    def toggle_play(self):
        if not player.is_running():
            q = player.load_queue()
            if q.get("items"):
                self._manual_stop = False
                self._play_started = time.time()
                player.playindex(max(0, int(q.get("index", 0))))
            return
        player.toggle()

    def play_next(self):
        self._manual_stop = False
        self._play_started = time.time()
        player.next_track()

    def play_prev(self):
        self._manual_stop = False
        self._play_started = time.time()
        player.prev_track()

    def stop_playback(self):
        self._manual_stop = True
        player.stop()

    def _seek_done(self):
        self._seeking = False
        if player.is_running():
            dur = player.mpv_get("duration", 0) or 0
            if dur > 0:
                player.seek_abs(self.seek.value() / 1000.0 * dur)

    def tick(self):
        prev = player.read_status()
        prev_state = prev.get("state")
        was_active = prev_state in ("playing", "paused")
        st = player.status()
        running = player.is_running()
        now = time.time()
        # Автопереход на следующий трек, когда текущий закончился сам.
        # Срабатывает, когда mpv завершился естественно (статус стал stopped,
        # процесс не запущен), но пользователь не нажимал «Стоп».
        ended_naturally = (
            was_active
            and st.get("state") == "stopped"
            and not running
            and not self._manual_stop
            and (now - self._play_started) > 1.5
            and (now - self._auto_next_guard) > 1.0
        )
        if ended_naturally:
            q = player.load_queue()
            items = q.get("items") or []
            idx = int(q.get("index", -1))
            if 0 <= idx < len(items) - 1:
                self._auto_next_guard = now
                self._play_started = now
                player.playindex(idx + 1)
                st = player.status()
                running = player.is_running()
            elif items:
                # Конец очереди: фиксируем остановленное состояние.
                self._manual_stop = True
        self.now_title.setText(st.get("title") or "Ничего не играет")
        self.now_artist.setText((st.get("artist") or "Nocturne") +
                                ("  ·  пауза" if st.get("state") == "paused" else ""))
        self.btn_play.setText("❚❚" if st.get("state") == "playing" else "▶")
        dur = max(0, int(st.get("dur") or 0))
        pos = max(0, int(st.get("pos") or 0))
        self.time_lbl.setText(f"{v.fmt_time(pos)} / {v.fmt_time(dur)}")
        if not self._seeking:
            self.seek.setValue(int(pos / dur * 1000) if dur > 0 else 0)
        self.cache_lbl.setText("кэш" if st.get("cached") else "")
        self.pages["queue"].update_status(st)
        qkey = (st.get("queueIndex"), st.get("queueLen"))
        if qkey != self._queue_key:
            self.pages["queue"].reload()
            self._queue_key = qkey
        if st.get("state") in ("playing", "paused"):
            self._manual_stop = False
        mstat = self.manager.status()
        self.sync_dot.setText("⇄ синхронизация активна" if (mstat["server"] or mstat["client"]) else "⇄ автономно")

    def toast(self, text):
        self.statusBar().showMessage(str(text), 6000)

    def _setup_shortcuts(self):
        def sc(key, fn):
            s = QShortcut(QKeySequence(key), self)
            s.activated.connect(fn)
        sc("Space", self.toggle_play)
        sc("Ctrl+K", lambda: (self.select("search"), self.pages["search"].query.setFocus()))
        sc("Left", lambda: player.seek_rel(-10))
        sc("Right", lambda: player.seek_rel(10))
        sc("Ctrl+Q", self.close)
        for i, (key, _, _, _) in enumerate(self.page_order[:7], 1):
            sc(f"Ctrl+{i}", lambda _=False, k=key: self.select(k))

    def closeEvent(self, ev):
        QSettings("Nocturne", "Nocturne").setValue("geometry", self.saveGeometry())
        self.manager.stop()
        super().closeEvent(ev)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Nocturne")
    app.setOrganizationName("Nocturne")
    app.setWindowIcon(app_icon())
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
