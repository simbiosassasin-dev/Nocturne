"""Экраны нативного десктопного Nocturne (широкая раскладка под ПК)."""
import json
import os
import time

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QProgressBar, QPushButton, QSlider, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from core import paths, player, store, sync as sync_mod
from desktop import themes
from desktop.workers import DiscoverWorker, SyncWorker


class ViewSignals(QObject):
    play_tracks = Signal(object, int)
    open_search = Signal()
    notify = Signal(str)
    data_changed = Signal()
    theme_changed = Signal()


def fmt_time(sec):
    sec = int(sec or 0)
    if sec <= 0:
        return "—"
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_date(ts):
    try:
        return time.strftime("%d.%m %H:%M", time.localtime(int(ts)))
    except Exception:
        return ""


def label(text, obj=None, word=False):
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    if word:
        l.setWordWrap(True)
    return l


def card(obj="card"):
    f = QFrame()
    f.setObjectName(obj)
    return f


def make_table(headers, stretch_col=1):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setAlternatingRowColors(False)
    t.verticalHeader().setVisible(False)
    h = t.horizontalHeader()
    for i in range(len(headers)):
        h.setSectionResizeMode(i, QHeaderView.Stretch if i == stretch_col else QHeaderView.ResizeToContents)
    h.setStretchLastSection(False)
    return t


def row(t, values, data=None):
    i = t.rowCount()
    t.insertRow(i)
    for c, v in enumerate(values):
        item = QTableWidgetItem(str(v))
        item.setData(Qt.UserRole, data)
        t.setItem(i, c, item)
    t.setRowHeight(i, 34)
    return i


def tracks_table(t, items, cols=("title", "artist", "source", "dur")):
    t.setRowCount(0)
    for idx, it in enumerate(items or []):
        if not isinstance(it, dict):
            continue
        vals = []
        for c in cols:
            if c == "title":
                vals.append(it.get("title") or "Без названия")
            elif c == "artist":
                vals.append(it.get("artist") or "")
            elif c == "source":
                vals.append(it.get("source") or "—")
            elif c == "dur":
                vals.append(fmt_time(it.get("dur")))
            elif c == "ts":
                vals.append(fmt_date(it.get("ts")))
            elif c == "when":
                vals.append(fmt_date(it.get("ts") or it.get("updated")))
        row(t, vals, it)


class BasePage(QWidget):
    title = ""

    def __init__(self, sig, parent=None):
        super().__init__(parent)
        self.sig = sig
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(20, 18, 20, 18)
        self.layout_.setSpacing(12)

    def header(self, text, sub=None):
        h = QHBoxLayout()
        h.addWidget(label(text, "section"))
        if sub:
            h.addWidget(label(sub, "muted"), 1, Qt.AlignRight)
        else:
            h.addStretch(1)
        self.layout_.addLayout(h)


# --- Поиск ---

class SearchPage(BasePage):
    title = "Поиск"

    def __init__(self, sig):
        super().__init__(sig)
        self.tracks = []
        self.worker = None
        self.header("Поиск музыки", "Deezer · YouTube · прямые ссылки и страницы")
        top = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Название, исполнитель или ссылка http:// …")
        self.query.returnPressed.connect(self.do_search)
        btn = QPushButton("Найти")
        btn.setObjectName("primary")
        btn.clicked.connect(self.do_search)
        top.addWidget(self.query, 1)
        top.addWidget(btn)
        self.layout_.addLayout(top)

        self.table = make_table(["№", "Название", "Исполнитель", "Источник", "Время", ""])
        self.table.cellDoubleClicked.connect(self._dbl)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.layout_.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        bottom.addWidget(label("Двойной клик — воспроизвести и сделать очередью · ПКМ — добавить в плейлист", "muted"))
        bottom.addStretch(1)
        add = QPushButton("＋ В плейлист")
        add.clicked.connect(lambda: self._add_selected_to_playlist())
        bottom.addWidget(add)
        self.layout_.addLayout(bottom)
        self.layout_.addWidget(label(
            "Поиск Deezer отдаёт 30-секундные превью; для полных треков вставляй прямую ссылку "
            "или ссылку на страницу/плейлист — Nocturne скачает аудио через yt-dlp.", "muted", True))

    def do_search(self):
        q = self.query.text().strip()
        if not q:
            return
        if self.worker and self.worker.isRunning():
            return
        self.table.setRowCount(0)
        self.table.setHorizontalHeaderLabels(["№", "Поиск…", "Исполнитель", "Источник", "Время", ""])
        from desktop.workers import SearchWorker
        self.worker = SearchWorker(q)
        self.worker.done.connect(self.set_tracks)
        self.worker.failed.connect(lambda e: self.sig.notify.emit("Ошибка поиска: " + e))
        self.worker.start()

    def set_tracks(self, items):
        self.tracks = list(items or [])
        self.table.setHorizontalHeaderLabels(["№", "Название", "Исполнитель", "Источник", "Время", ""])
        self.table.setRowCount(0)
        for i, t in enumerate(self.tracks):
            row(self.table, [str(i + 1), t.get("title") or "Без названия", t.get("artist") or "",
                             t.get("source") or "—", fmt_time(t.get("dur")), "▶"], t)
        self.sig.notify.emit(f"Найдено треков: {len(self.tracks)}")

    def _dbl(self, r, c):
        if 0 <= r < len(self.tracks):
            self.sig.play_tracks.emit(self.tracks, r)

    def _selected(self):
        r = self.table.currentRow()
        return self.tracks[r] if 0 <= r < len(self.tracks) else None

    def _menu(self, pos):
        t = self._selected()
        if not t:
            return
        m = QMenu(self)
        a = m.addAction("▶ Воспроизвести")
        a.triggered.connect(lambda: self.sig.play_tracks.emit(self.tracks, self.table.currentRow()))
        b = m.addAction("＋ Добавить в плейлист")
        b.triggered.connect(lambda: self._add_selected_to_playlist(t))
        c = m.addAction("Скопировать ссылку")
        c.triggered.connect(lambda: self._copy(t))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _copy(self, t):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(str(t.get("url") or ""))
        self.sig.notify.emit("Ссылка скопирована")

    def _add_selected_to_playlist(self, t=None):
        t = t or self._selected()
        if not t:
            return
        pls = store.load_playlists()
        if not pls:
            pid = store.pl_create("Избранное")
            store.pl_add(pid, t)
            self.sig.notify.emit("Создан плейлист «Избранное» и добавлен трек")
            self.sig.data_changed.emit()
            return
        m = QMenu(self)
        for p in pls:
            act = m.addAction(p["name"])
            act.triggered.connect(lambda _=False, pid=p["id"]: self._do_add(pid, t))
        m.exec(self.mapToGlobal(self.rect().center()))

    def _do_add(self, pid, t):
        store.pl_add(pid, t)
        self.sig.notify.emit("Добавлено в плейлист")
        self.sig.data_changed.emit()


# --- Очередь / плеер ---

class QueuePage(BasePage):
    title = "Плеер"

    def __init__(self, sig):
        super().__init__(sig)
        self.header("Очередь воспроизведения")
        self.now = card()
        nl = QHBoxLayout(self.now)
        self.rune = label("✦", "big")
        nl.addWidget(self.rune)
        self.now_title = label("Ничего не играет", "title")
        self.now_artist = label("Выбери трек в поиске, истории или плейлисте", "muted")
        box = QVBoxLayout()
        box.addWidget(self.now_title)
        box.addWidget(self.now_artist)
        nl.addLayout(box, 1)
        self.layout_.addWidget(self.now)

        self.table = make_table(["№", "Название", "Исполнитель", "Источник", "Время", ""])
        self.table.cellDoubleClicked.connect(lambda r, c: player.playindex(r))
        self.layout_.addWidget(self.table, 1)
        bar = QHBoxLayout()
        for txt, fn in [
            ("▶ Играть", lambda: self._play()),
            ("↑ Выше", lambda: self._move(-1)),
            ("↓ Ниже", lambda: self._move(1)),
            ("✕ Убрать", lambda: self._remove()),
            ("Очистить", self._clear),
        ]:
            b = QPushButton(txt)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        self.layout_.addLayout(bar)

    def reload(self):
        q = player.load_queue()
        self.items = q.get("items") or []
        self.cur = int(q.get("index", -1))
        self.table.setRowCount(0)
        for i, t in enumerate(self.items):
            row(self.table, [str(i + 1), t.get("title") or "Без названия", t.get("artist") or "",
                             t.get("source") or "—", fmt_time(t.get("dur")),
                             "▶" if i == self.cur else ""], t)
        if 0 <= self.cur < len(self.items):
            self.table.selectRow(self.cur)

    def update_status(self, st):
        prefs = store.load_prefs()
        self.rune.setText(prefs.get("rune") or "✦")
        if st.get("title"):
            self.now_title.setText(st.get("title"))
            self.now_artist.setText((st.get("artist") or "") +
                                    ("  ·  " + st.get("state", "") if st.get("state") else ""))
        else:
            self.now_title.setText("Ничего не играет")
            self.now_artist.setText("Выбери трек в поиске, истории или плейлисте")

    def _play(self):
        r = self.table.currentRow()
        if r >= 0:
            player.playindex(r)

    def _move(self, d):
        q = player.load_queue()
        items = q.get("items") or []
        i = self.table.currentRow()
        j = i + d
        if 0 <= i < len(items) and 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
            q["items"] = items
            q["index"] = j if q.get("index") == i else (i if q.get("index") == j else q.get("index"))
            player.save_queue(q)
            self.reload()

    def _remove(self):
        q = player.load_queue()
        items = q.get("items") or []
        i = self.table.currentRow()
        if 0 <= i < len(items):
            items.pop(i)
            if items:
                q["index"] = max(0, min(int(q.get("index", 0)), len(items) - 1))
            else:
                q["index"] = -1
            q["items"] = items
            player.save_queue(q)
            self.reload()

    def _clear(self):
        player.save_queue({"index": -1, "items": []})
        self.reload()


# --- История и статистика ---

class HistoryPage(BasePage):
    title = "История"

    def __init__(self, sig):
        super().__init__(sig)
        self.header("История и статистика", "Общая для ПК и телефона при синхронизации")
        stats = QHBoxLayout()
        self.cards = {}
        for key, name in [("total", "ПРОСЛУШИВАНИЙ"), ("hours", "ЧАСОВ"),
                          ("artists", "АРТИСТОВ"), ("today", "ЗА СУТКИ"), ("week", "ЗА НЕДЕЛЮ")]:
            c = card()
            v = QVBoxLayout(c)
            big = label("0", "big")
            cap = label(name, "muted")
            v.addWidget(big)
            v.addWidget(cap)
            stats.addWidget(c, 1)
            self.cards[key] = big
        self.layout_.addLayout(stats)

        mid = QHBoxLayout()
        top = card()
        tl = QVBoxLayout(top)
        tl.addWidget(label("ЛЮБИМЫЕ АРТИСТЫ", "gold"))
        self.bars = QVBoxLayout()
        tl.addLayout(self.bars)
        tl.addStretch(1)
        mid.addWidget(top, 1)

        src = card()
        sl = QVBoxLayout(src)
        sl.addWidget(label("ИСТОЧНИКИ", "gold"))
        self.src_bars = QVBoxLayout()
        sl.addLayout(self.src_bars)
        sl.addStretch(1)
        mid.addWidget(src, 1)
        self.layout_.addLayout(mid)

        bar = QHBoxLayout()
        bar.addWidget(label("История прослушиваний", "section"))
        bar.addStretch(1)
        imp = QPushButton("Импорт старой истории…")
        imp.clicked.connect(self.import_legacy)
        clr = QPushButton("Очистить")
        clr.clicked.connect(self.clear)
        bar.addWidget(imp)
        bar.addWidget(clr)
        self.layout_.addLayout(bar)

        self.table = make_table(["№", "Название", "Исполнитель", "Источник", "Время", "Когда", ""])
        self.table.cellDoubleClicked.connect(self._dbl)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.layout_.addWidget(self.table, 1)

    def reload(self):
        a = store.compute_analysis()
        self.cards["total"].setText(str(a.get("total", 0)))
        self.cards["hours"].setText(f"{a.get('totalSeconds', 0) / 3600:.1f}")
        self.cards["artists"].setText(str(a.get("uniqueArtists", 0)))
        self.cards["today"].setText(str(a.get("today", 0)))
        self.cards["week"].setText(str(a.get("week", 0)))

        while self.bars.count():
            w = self.bars.takeAt(0).widget()
            if w:
                w.deleteLater()
        top = a.get("topArtists") or []
        mx = max([x.get("count", 0) for x in top] or [1])
        for x in top[:6]:
            h = QHBoxLayout()
            h.addWidget(label(x.get("name") or "—", "muted"), 1)
            pb = QProgressBar()
            pb.setRange(0, mx)
            pb.setValue(x.get("count", 0))
            pb.setTextVisible(False)
            pb.setFixedWidth(160)
            h.addWidget(pb)
            h.addWidget(label(str(x.get("count", 0)), "gold"))
            w = QWidget()
            w.setLayout(h)
            self.bars.addWidget(w)

        while self.src_bars.count():
            w = self.src_bars.takeAt(0).widget()
            if w:
                w.deleteLater()
        for x in (a.get("topSources") or [])[:6]:
            h = QHBoxLayout()
            h.addWidget(label(x.get("name") or "—", "muted"))
            h.addStretch(1)
            h.addWidget(label(str(x.get("count", 0)), "gold"))
            w = QWidget()
            w.setLayout(h)
            self.src_bars.addWidget(w)

        self.items = store.load_history()
        tracks_table(self.table, self.items, ("title", "artist", "source", "dur", "ts"))
        self.table.setHorizontalHeaderLabels(["№", "Название", "Исполнитель", "Источник", "Время", "Когда", ""])

    def _dbl(self, r, c):
        if 0 <= r < len(self.items):
            self.sig.play_tracks.emit([self.items[r]], 0)

    def _menu(self, pos):
        r = self.table.currentRow()
        if not (0 <= r < len(self.items)):
            return
        m = QMenu(self)
        a = m.addAction("▶ Воспроизвести")
        a.triggered.connect(lambda: self.sig.play_tracks.emit([self.items[r]], 0))
        b = m.addAction("✕ Удалить из истории")
        b.triggered.connect(lambda: (store.del_history_item(self.items[r]["uid"]), self.reload(),
                                     self.sig.data_changed.emit()))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def clear(self):
        store.clear_history()
        self.reload()
        self.sig.data_changed.emit()
        self.sig.notify.emit("История очищена")

    def import_legacy(self):
        d = QFileDialog.getExistingDirectory(self, "Папка со старыми данными Nocturne",
                                             os.path.expanduser("~"))
        if not d:
            return
        res = store.import_legacy_dir(d)
        self.reload()
        self.sig.data_changed.emit()
        self.sig.notify.emit(f"Импорт: история {res['history']}, плейлисты {res['playlists']}, источники {res['sources']}")


# --- Плейлисты ---

class PlaylistsPage(BasePage):
    title = "Плейлисты"

    def __init__(self, sig):
        super().__init__(sig)
        self.header("Плейлисты", "Синхронизируются между устройствами")
        body = QHBoxLayout()
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._select)
        left.addWidget(self.list, 1)
        lb = QHBoxLayout()
        for txt, fn in [("＋", self.create), ("✎", self.rename), ("✕", self.delete)]:
            b = QPushButton(txt)
            b.setFixedWidth(36)
            b.clicked.connect(fn)
            lb.addWidget(b)
        left.addLayout(lb)
        wleft = QWidget()
        wleft.setLayout(left)
        wleft.setFixedWidth(250)
        body.addWidget(wleft)

        right = QVBoxLayout()
        rb = QHBoxLayout()
        self.name = label("Плейлист", "section")
        rb.addWidget(self.name, 1)
        for txt, fn in [("▶ Играть", self.play), ("✕ Убрать трек", self.remove_track),
                        ("✦ Микс", self.smart_mix), ("✧ Рекомендации", self.smart_suggest)]:
            b = QPushButton(txt)
            b.clicked.connect(fn)
            rb.addWidget(b)
        right.addLayout(rb)
        self.table = make_table(["№", "Название", "Исполнитель", "Источник", "Время", ""])
        self.table.cellDoubleClicked.connect(lambda r, c: self._play_at(r))
        right.addWidget(self.table, 1)
        wright = QWidget()
        wright.setLayout(right)
        body.addWidget(wright, 1)
        self.layout_.addLayout(body, 1)

    def reload(self):
        self.playlists = store.load_playlists()
        cur = self.list.currentRow()
        self.list.clear()
        for p in self.playlists:
            self.list.addItem(QListWidgetItem(f"{p['name']}  ({len(p['items'])})"))
        if self.playlists:
            self.list.setCurrentRow(min(max(0, cur), len(self.playlists) - 1))
        else:
            self.name.setText("Плейлистов пока нет")
            self.table.setRowCount(0)

    def _select(self, row):
        if not (0 <= row < len(self.playlists)):
            return
        p = self.playlists[row]
        self.name.setText(p["name"])
        tracks_table(self.table, p["items"], ("title", "artist", "source", "dur"))
        self.table.setHorizontalHeaderLabels(["№", "Название", "Исполнитель", "Источник", "Время", ""])

    def _current(self):
        r = self.list.currentRow()
        return self.playlists[r] if 0 <= r < len(self.playlists) else None

    def create(self):
        name, ok = QInputDialog.getText(self, "Новый плейлист", "Название:")
        if ok and name.strip():
            store.pl_create(name.strip())
            self.reload()
            self.sig.data_changed.emit()
            self.sig.notify.emit("Плейлист создан")

    def rename(self):
        p = self._current()
        if not p:
            return
        name, ok = QInputDialog.getText(self, "Переименовать", "Название:", text=p["name"])
        if ok and name.strip():
            store.pl_rename(p["id"], name.strip())
            self.reload()
            self.sig.data_changed.emit()

    def delete(self):
        p = self._current()
        if not p:
            return
        store.pl_delete(p["id"])
        self.reload()
        self.sig.data_changed.emit()

    def play(self):
        p = self._current()
        if p and p["items"]:
            self.sig.play_tracks.emit(p["items"], 0)

    def _play_at(self, r):
        p = self._current()
        if p and 0 <= r < len(p["items"]):
            self.sig.play_tracks.emit(p["items"], r)

    def remove_track(self):
        p = self._current()
        r = self.table.currentRow()
        if p and 0 <= r < len(p["items"]):
            store.pl_remove(p["id"], p["items"][r]["uid"])
            self.reload()
            self.sig.data_changed.emit()

    def smart_mix(self):
        n = player.smart_mix()
        self.reload()
        self.sig.notify.emit(f"Микс по артистам: {n} треков")

    def smart_suggest(self):
        prefs = store.load_prefs()
        self.sig.notify.emit("Подбираем рекомендации…")
        n = player.smart_suggest(prefs.get("favGenres", ""))
        self.reload()
        self.sig.notify.emit(f"Рекомендаций: {n} треков")


# --- Источники ---

class SourcesPage(BasePage):
    title = "Источники"

    def __init__(self, sig):
        super().__init__(sig)
        self.header("Сохранённые ссылки и коллекции", "До 15 источников")
        top = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…  (страница, плейлист или аудио)")
        self.label_ = QLineEdit()
        self.label_.setPlaceholderText("Название (необязательно)")
        self.label_.setFixedWidth(200)
        add = QPushButton("Добавить")
        add.setObjectName("primary")
        add.clicked.connect(self.add)
        top.addWidget(self.url, 1)
        top.addWidget(self.label_)
        top.addWidget(add)
        self.layout_.addLayout(top)

        self.table = make_table(["Название", "Ссылка", "Треков", "Обновлено", ""])
        self.table.cellDoubleClicked.connect(lambda r, c: self.load())
        self.layout_.addWidget(self.table, 1)
        self.msg = label("", "muted")
        self.layout_.addWidget(self.msg)

        bar = QHBoxLayout()
        for txt, fn in [("▶ Загрузить", self.load), ("⟳ Обновить", self.refresh), ("✕ Удалить", self.delete)]:
            b = QPushButton(txt)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        self.layout_.addLayout(bar)

    def reload(self):
        self.items = store.load_sources()
        self.table.setRowCount(0)
        for s in self.items:
            row(self.table, [s.get("label") or s.get("url"), s.get("url"),
                             str(s.get("count", 0)), fmt_date(s.get("updated") or s.get("ts")), "⤵"], s)
        try:
            self.msg.setText(open(paths.SRC_MSG, encoding="utf-8").read())
        except Exception:
            pass

    def _current(self):
        r = self.table.currentRow()
        return self.items[r] if 0 <= r < len(self.items) else None

    def add(self):
        s = self.url.text().strip()
        if not s:
            return
        self.sig.notify.emit("Читаем ссылку…")
        res = player.src_add(store.b64e(json.dumps({"url": s, "label": self.label_.text().strip()}, ensure_ascii=False)))
        if res.get("ok"):
            self.url.clear()
            self.label_.clear()
            self.sig.data_changed.emit()
        self.reload()
        self.sig.notify.emit(res.get("error") or "Источник сохранён")

    def load(self):
        p = self._current()
        if p:
            n = player.src_load(p["id"])
            if n:
                self.sig.play_tracks.emit(player.load_queue().get("items") or [], 0)

    def refresh(self):
        p = self._current()
        if p:
            res = player.src_refresh(p["id"])
            self.reload()
            self.sig.notify.emit(res.get("error") or "Источник обновлён")

    def delete(self):
        p = self._current()
        if p:
            player.src_del(p["id"])
            self.reload()
            self.sig.data_changed.emit()


# --- Настройки ---

class SettingsPage(BasePage):
    title = "Настройки"

    def __init__(self, sig):
        super().__init__(sig)
        self.header("Оформление и предпочтения")
        self.layout_.addWidget(label("ТЕМА", "gold"))
        th = QHBoxLayout()
        self.theme_cards = {}
        for tid, t in themes.THEMES.items():
            c = card()
            vl = QVBoxLayout(c)
            sw = QHBoxLayout()
            for key in ("ink", "panel", "blood", "gold"):
                swatch = QLabel()
                swatch.setFixedSize(22, 22)
                swatch.setStyleSheet(f"background:{t[key]};border:1px solid {t['ash']};border-radius:4px;")
                sw.addWidget(swatch)
            vl.addLayout(sw)
            vl.addWidget(label(t["name"], "title"))
            vl.addWidget(label(t["desc"], "muted", True))
            b = QPushButton("Выбрать")
            b.clicked.connect(lambda _=False, k=tid: self.set_theme(k))
            vl.addWidget(b)
            th.addWidget(c, 1)
            self.theme_cards[tid] = c
        self.layout_.addLayout(th)

        self.layout_.addWidget(label("РУНА ПРИЛОЖЕНИЯ", "gold"))
        rl = QHBoxLayout()
        for rune in themes.RUNES:
            b = QPushButton(rune)
            b.setFixedWidth(44)
            b.clicked.connect(lambda _=False, r=rune: self.set_rune(r))
            rl.addWidget(b)
        rl.addStretch(1)
        self.layout_.addLayout(rl)

        form = QHBoxLayout()
        v1 = QVBoxLayout()
        v1.addWidget(label("ЛЮБИМЫЕ ЖАНРЫ (через запятую)", "gold"))
        self.genres = QLineEdit()
        v1.addWidget(self.genres)
        v1.addWidget(label("ЛЮБИМЫЕ АРТИСТЫ (через запятую)", "gold"))
        self.artists = QLineEdit()
        v1.addWidget(self.artists)
        form.addLayout(v1, 1)
        v2 = QVBoxLayout()
        v2.addWidget(label("ГРОМКОСТЬ", "gold"))
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.valueChanged.connect(lambda v: player.set_volume(v))
        v2.addWidget(self.vol)
        save = QPushButton("Сохранить предпочтения")
        save.setObjectName("primary")
        save.clicked.connect(self.save)
        v2.addWidget(save)
        v2.addStretch(1)
        form.addLayout(v2, 1)
        self.layout_.addLayout(form)
        self.layout_.addStretch(1)

    def reload(self):
        p = store.load_prefs()
        self.genres.setText(p.get("favGenres", ""))
        self.artists.setText(p.get("favArtists", ""))
        self.vol.setValue(int(p.get("volume", 100)))
        for tid, c in self.theme_cards.items():
            c.setObjectName("cardHi" if tid == p.get("theme") else "card")
            c.style().unpolish(c)
            c.style().polish(c)

    def set_theme(self, tid):
        store.save_prefs({"theme": tid})
        self.reload()
        self.sig.theme_changed.emit()

    def set_rune(self, rune):
        store.save_prefs({"rune": rune})
        self.sig.notify.emit("Руна обновлена")

    def save(self):
        store.save_prefs({"favGenres": self.genres.text().strip(),
                          "favArtists": self.artists.text().strip(),
                          "volume": self.vol.value()})
        self.sig.data_changed.emit()
        self.sig.notify.emit("Настройки сохранены")


# --- Синхронизация ---

class SyncPage(BasePage):
    title = "Синхронизация"

    def __init__(self, sig, manager):
        super().__init__(sig)
        self.manager = manager
        self.worker = None
        self.header("Общий аккаунт по домашней сети",
                    "История · плейлисты · источники · статистика")
        top = QHBoxLayout()
        srv = card()
        sl = QVBoxLayout(srv)
        sl.addWidget(label("ЭТОТ ПК — СЕРВЕР", "gold"))
        self.srv_state = label("Запуск…", "title")
        sl.addWidget(self.srv_state)
        self.addr = label("", "muted")
        sl.addWidget(self.addr)
        self.code_lbl = label("", "big")
        sl.addWidget(self.code_lbl)
        sl.addWidget(label("Код сопряжения: введи его на телефоне", "muted"))
        self.paired = label("", "muted")
        sl.addWidget(self.paired)
        top.addWidget(srv, 1)

        cli = card()
        cl = QVBoxLayout(cli)
        cl.addWidget(label("ПОДКЛЮЧИТЬ ДРУГОЕ УСТРОЙСТВО", "gold"))
        self.url = QLineEdit()
        self.url.setPlaceholderText("http://192.168.0.15:8750")
        cl.addWidget(label("Адрес сервера", "muted"))
        cl.addWidget(self.url)
        self.code = QLineEdit()
        self.code.setPlaceholderText("6 цифр")
        cl.addWidget(label("Код сопряжения", "muted"))
        cl.addWidget(self.code)
        bl = QHBoxLayout()
        disc = QPushButton("Найти в сети")
        disc.clicked.connect(self.discover)
        pair = QPushButton("Сопрячь и подключить")
        pair.setObjectName("primary")
        pair.clicked.connect(self.pair)
        bl.addWidget(disc)
        bl.addWidget(pair)
        cl.addLayout(bl)
        now = QPushButton("Синхронизировать сейчас")
        now.clicked.connect(self.sync_now)
        cl.addWidget(now)
        self.status = label("", "muted", True)
        cl.addWidget(self.status)
        top.addWidget(cli, 1)
        self.layout_.addLayout(top)
        self.layout_.addWidget(label(
            "Статистика пересчитывается из объединённой истории, поэтому прослушивания с ПК и телефона "
            "сразу суммируются в общий счётчик. Очередь и текущая позиция остаются на каждом устройстве.",
            "muted", True))
        self.layout_.addStretch(1)

    def reload(self):
        st = self.manager.status()
        self.srv_state.setText("Сервер работает" if st["server"] else "Сервер выключен")
        self.addr.setText(f"Адрес: {st['address']}:{st['port']}" if st["server"] else "")
        self.code_lbl.setText(st["code"] if st["server"] else "")
        self.paired.setText(f"Подключено устройств: {st['paired']}")
        cfg = sync_mod.load_config()
        if cfg.get("server_url") and not self.url.text():
            self.url.setText(cfg.get("server_url"))
        if st["client"]:
            self.status.setText(f"Подключено к {st['client_url']} · последняя синхронизация: "
                                + (fmt_date(st["last_sync"]) if st["last_sync"] else "ещё не было"))
            if st["last_error"]:
                self.status.setText(self.status.text() + " · " + st["last_error"])
        else:
            self.status.setText("Клиент не подключён")

    def discover(self):
        self.status.setText("Ищем Nocturne в локальной сети…")
        w = DiscoverWorker()
        w.done.connect(self._found)
        w.start()
        self._dw = w

    def _found(self, servers):
        if not servers:
            self.status.setText("Серверы не найдены — введи адрес вручную")
            return
        self.url.setText(servers[0]["url"])
        self.status.setText("Найдено: " + ", ".join(f"{s['device']} ({s['url']})" for s in servers))

    def pair(self):
        url = self.url.text().strip()
        code = self.code.text().strip()
        if not url or not code:
            self.sig.notify.emit("Укажи адрес и код")
            return
        self.status.setText("Сопряжение…")
        self.worker = SyncWorker(url, code, "ПК Nocturne")
        self.worker.done.connect(self._paired)
        self.worker.start()

    def _paired(self, ok, msg):
        self.status.setText(msg)
        self.manager.reload_client()
        self.reload()
        self.sig.notify.emit(msg)

    def sync_now(self):
        self.status.setText("Синхронизация…")
        self.worker = SyncWorker()
        self.worker.done.connect(self._paired)
        self.worker.start()
