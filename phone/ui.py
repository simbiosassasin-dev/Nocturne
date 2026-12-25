"""Мобильный интерфейс Nocturne на Flet (вертикальный экран смартфона).

Использует напрямую общее ядро: core.store, core.search, core.sync, core.player.
Нижняя панель: Плеер / Поиск и ВК / Статистика / Офлайн и Настройки.
"""
import os
import threading
import time

import flet as ft

from core import paths, player, search as search_mod, store, sync as sync_mod, themes

try:
    from audio import FletAudioBackend
except ImportError:
    from phone.audio import FletAudioBackend

QUICK_GENRES = ["рок", "поп", "электроника", "хип-хоп", "джаз", "классика", "эмбиент", "метал", "инди", "лоу-фай"]


def fmt_time(sec):
    sec = max(0, int(sec or 0))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def fmt_dur(sec):
    sec = max(0, int(sec or 0))
    if sec < 3600:
        return f"{sec // 60} мин"
    return f"{sec // 3600} ч {sec % 3600 // 60} мин"


def hexrgba(color, alpha=1.0):
    c = (color or "#D4B06A").lstrip("#")
    return ft.Colors.with_opacity(alpha, "#" + c)


class NocturneApp:
    TABS = [
        ("player", "Плеер", ft.Icons.PLAY_ARROW),
        ("search", "Поиск и ВК", ft.Icons.SEARCH),
        ("stats", "Статистика", ft.Icons.BAR_CHART),
        ("offline", "Офлайн и Настройки", ft.Icons.CLOUD_OFF),
    ]

    def __init__(self, page: ft.Page):
        self.page = page
        self.tab = "player"
        self.query = ""
        self.results = []
        self.searching = False
        self.search_msg = ""
        self.selected_genres = set()
        self.sync_msg = ""
        self.discovered = []
        self.sync_cfg = sync_mod.load_config()
        self.sync_url = ft.TextField(
            value=self.sync_cfg.get("server_url", ""),
            label="Адрес ПК", hint_text="http://192.168.0.15:8750",
            height=52, text_size=15, keyboard_type=ft.KeyboardType.URL,
        )
        self.sync_code = ft.TextField(
            label="Код с ПК (6 цифр)", hint_text="123456",
            height=52, text_size=16, keyboard_type=ft.KeyboardType.NUMBER,
            max_length=6,
        )
        self._seeking = False
        self._volume = int(store.load_prefs().get("volume", 85))
        self._sync_client = None
        self._busy = False
        self._theme_id = store.load_prefs().get("theme") or "gothic"
        self._palette = themes.theme(self._theme_id)

        page.title = "Nocturne"
        page.padding = 0
        page.spacing = 0
        page.bgcolor = self._palette["ink"]
        page.theme_mode = ft.ThemeMode.DARK
        try:
            page.theme = ft.Theme(color_scheme_seed=self._palette["gold"])
        except Exception:
            pass

        self.backend = FletAudioBackend(page, on_ui_change=self.request_redraw)
        player.set_backend(self.backend)
        player.set_sync_hook(self._data_changed)

        self.title_text = ft.Text("NOCTURNE", size=19, weight=ft.FontWeight.W_700,
                                  color=self._palette["gold"])
        self.sync_dot = ft.Text("⇄", size=16, color=self._palette["ash"])
        self.header = ft.Container(
            content=ft.Row([
                self.title_text,
                ft.Container(expand=True),
                ft.GestureDetector(
                    content=ft.Container(
                        content=self.sync_dot,
                        padding=ft.Padding(10, 6, 10, 6),
                        border_radius=12,
                        bgcolor=hexrgba(self._palette["gold"], 0.09),
                    ),
                    on_tap=lambda e: self.switch_tab("offline"),
                ),
            ]),
            padding=ft.Padding(16, 12, 16, 8),
            bgcolor=self._palette["panel"],
        )
        self.body = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10)
        self.body_box = ft.Container(
            content=self.body, expand=True,
            padding=ft.Padding(12, 10, 12, 14),
        )
        self.nav = ft.NavigationBar(
            selected_index=0,
            destinations=[
                ft.NavigationBarDestination(icon=ic, label=lbl)
                for _, lbl, ic in self.TABS
            ],
            on_change=self._nav_change,
            bgcolor=self._palette["panel"],
            indicator_color=hexrgba(self._palette["gold"], 0.18),
            height=72,
        )
        page.add(ft.Column([self.header, self.body_box, self.nav], expand=True, spacing=0))

        self.redraw()
        self._start_sync_client()

    # --- общая инфраструктура ---

    def _colors(self):
        return self._palette

    def request_redraw(self):
        """Безопасный вызов перерисовки из фонового потока / события аудио."""
        try:
            self.page.run_task(self.redraw)
        except Exception:
            try:
                self.redraw()
            except Exception:
                pass

    def _data_changed(self):
        """Вызывается core.player при изменении истории/плейлистов/источников."""
        self.request_redraw()

    def _nav_change(self, e):
        try:
            idx = int(e.control.selected_index if hasattr(e.control, "selected_index") else e.data)
        except Exception:
            idx = 0
        if 0 <= idx < len(self.TABS):
            self.switch_tab(self.TABS[idx][0])

    def switch_tab(self, tab):
        self.tab = tab
        idx = next((i for i, t in enumerate(self.TABS) if t[0] == tab), 0)
        self.nav.selected_index = idx
        try:
            self.nav.update()
        except Exception:
            pass
        self.redraw()

    def toast(self, text):
        self.sync_msg = str(text)[:180]
        try:
            self.page.show_snack_bar(ft.SnackBar(
                content=ft.Text(self.sync_msg, color=self._colors()["bone"]),
                bgcolor=self._colors()["panel2"],
            ))
        except Exception:
            pass
        self.request_redraw()

    def _card(self, content, highlight=False, pad=12, on_tap=None):
        t = self._colors()
        c = ft.Container(
            content=content,
            padding=pad,
            border_radius=14,
            bgcolor=t["panel2"] if highlight else hexrgba(t["panel"], 0.92),
            border=ft.Border.all(1, hexrgba(t["gold"], 0.45 if highlight else 0.18)),
        )
        if on_tap:
            return ft.GestureDetector(content=c, on_tap=on_tap)
        return c

    def _button(self, text, on_click, primary=False, height=48, icon=None, expand=False):
        t = self._colors()
        return ft.FilledButton(
            content=ft.Row([
                ft.Icon(icon, size=18) if icon else ft.Container(width=0),
                ft.Text(text, size=14, weight=ft.FontWeight.W_600),
            ], spacing=6, alignment=ft.MainAxisAlignment.CENTER),
            height=height,
            on_click=on_click,
            bgcolor=t["blood"] if primary else t["panel2"],
            color=t["bone"],
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=12),
                side=ft.BorderSide(1, t["gold"] if primary else hexrgba(t["gold"], 0.25)),
                padding=ft.Padding(12, 8, 12, 8),
            ),
            expand=expand,
        )

    def _section(self, text, trailing=None):
        t = self._colors()
        row = [ft.Text(text, size=15, weight=ft.FontWeight.W_700, color=t["gold"])]
        if trailing:
            row += [ft.Container(expand=True), trailing]
        return ft.Row(row, vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def _muted(self, text, size=12):
        return ft.Text(text, size=size, color=self._colors()["ash"], max_lines=2)

    # --- перерисовка ---

    def redraw(self):
        t = self._colors()
        self.page.bgcolor = t["ink"]
        self.header.bgcolor = t["panel"]
        self.title_text.color = t["gold"]
        self.sync_dot.color = t["gold"] if (self._sync_client and self._sync_client.running) else t["ash"]
        self.nav.bgcolor = t["panel"]
        try:
            self.nav.indicator_color = hexrgba(t["gold"], 0.18)
        except Exception:
            pass
        if self.tab == "player":
            content = self._tab_player()
        elif self.tab == "search":
            content = self._tab_search()
        elif self.tab == "stats":
            content = self._tab_stats()
        else:
            content = self._tab_offline()
        self.body.controls = content
        try:
            self.body.update()
            self.header.update()
        except Exception:
            pass

    # --- Вкладка 1: Плеер ---

    def _tab_player(self):
        t = self._colors()
        st = player.status()
        q = player.load_queue()
        items = q.get("items") or []
        idx = int(q.get("index", -1))
        out = []

        playing = st.get("state") == "playing"
        out.append(self._card(ft.Column([
            ft.Row([
                ft.Text("✦", size=28, color=t["gold"]),
                ft.Column([
                    ft.Text(st.get("title") or "Ничего не играет", size=18,
                            weight=ft.FontWeight.W_700, color=t["bone"], max_lines=2),
                    self._muted((st.get("artist") or "Nocturne") +
                                ("  ·  офлайн" if st.get("cached") else "")),
                ], expand=True, spacing=3),
            ], spacing=10),
            ft.Container(height=8),
            # Крупные кнопки под палец
            ft.Row([
                self._button("", self._on_prev, height=56, icon=ft.Icons.SKIP_PREVIOUS, expand=True),
                self._button("", self._on_toggle, primary=True, height=64,
                             icon=ft.Icons.PAUSE if playing else ft.Icons.PLAY_ARROW, expand=True),
                self._button("", self._on_next, height=56, icon=ft.Icons.SKIP_NEXT, expand=True),
                self._button("", self._on_stop, height=56, icon=ft.Icons.STOP, expand=True),
            ], spacing=8),
            ft.Container(height=6),
            ft.Slider(
                min=0,
                max=max(1, int(st.get("dur") or 0)),
                value=min(max(0, int(st.get("pos") or 0)), max(1, int(st.get("dur") or 0))),
                active_color=t["gold"], inactive_color=hexrgba(t["ash"], 0.3),
                on_change_start=lambda e: setattr(self, "_seeking", True),
                on_change_end=self._on_seek,
            ),
            ft.Row([
                self._muted(fmt_time(st.get("pos"))),
                self._muted(f"{idx + 1} / {len(items)}" if items else "очередь пуста"),
                self._muted(fmt_time(st.get("dur"))),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            ft.Row([
                ft.Icon(ft.Icons.VOLUME_UP, size=18, color=t["ash"]),
                ft.Slider(
                    min=0, max=100, value=self._volume, expand=True,
                    active_color=t["gold"], inactive_color=hexrgba(t["ash"], 0.3),
                    on_change_end=self._on_volume,
                ),
            ], spacing=8),
        ], spacing=4), pad=14))

        # Компактная полоса топ-исполнителей
        an = store.analysis()
        top_artists = (an.get("topArtists") or [])[:5]
        if top_artists:
            chips = [
                ft.Container(
                    content=ft.Column([
                        ft.Text(a["name"][:18], size=12, color=t["bone"], max_lines=1),
                        ft.Text(f"{a['count']} трек.", size=10, color=t["gold"]),
                    ], spacing=2),
                    padding=ft.Padding(10, 8, 10, 8),
                    border_radius=10,
                    bgcolor=hexrgba(t["gold"], 0.08),
                    border=ft.Border.all(1, hexrgba(t["gold"], 0.2)),
                )
                for a in top_artists
            ]
            out.append(self._section("Топ исполнителей"))
            out.append(ft.Row(chips, scroll=ft.ScrollMode.AUTO, spacing=8))

        out.append(self._section("Очередь", trailing=self._muted(f"{len(items)} трек.")))
        if not items:
            out.append(self._card(self._muted("Найди музыку во вкладке «Поиск и ВК» — и она заиграет подряд.")))
        else:
            start = max(0, idx - 1)
            for i in range(start, min(len(items), start + 30)):
                it = items[i]
                out.append(self._queue_card(it, i, active=(i == idx)))
            if items:
                out.append(self._button("▶ Играть очередь с начала", self._on_play_queue,
                                        icon=ft.Icons.PLAY_ARROW, expand=True))
        return out

    def _queue_card(self, it, i, active=False, source_items=None):
        t = self._colors()
        return self._card(ft.Row([
            ft.Container(
                content=ft.Text(str(i + 1), size=13, weight=ft.FontWeight.W_700,
                                color=t["ink"] if active else t["gold"]),
                width=30, height=30, border_radius=8,
                bgcolor=t["gold"] if active else hexrgba(t["gold"], 0.12),
                alignment=ft.Alignment(0, 0),
            ),
            ft.Column([
                ft.Text(it.get("title") or it.get("url") or "?", size=14,
                        weight=ft.FontWeight.W_600 if active else ft.FontWeight.NORMAL,
                        color=t["gold"] if active else t["bone"], max_lines=1),
                self._muted((it.get("artist") or "Неизвестный") +
                            (" · офлайн" if it.get("cached") else ""), size=11),
            ], expand=True, spacing=2),
            ft.Icon(ft.Icons.PLAY_ARROW if active else ft.Icons.CHEVRON_RIGHT,
                    size=18, color=t["gold"] if active else t["ash"]),
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            highlight=active, pad=8,
            on_tap=lambda e, n=i, src=source_items: self._start_play(
                items=src if src is not None else (player.load_queue().get("items") or []), index=n))

    # --- Вкладка 2: Поиск и ВК ---

    def _tab_search(self):
        t = self._colors()
        out = []
        search_field = ft.TextField(
            value=self.query,
            label="Трек, исполнитель или ссылка ВК / YouTube",
            hint_text="Например: moonlight sonata или https://vk.com/...",
            height=54, text_size=15,
            on_submit=self._on_search_submit,
            suffix_icon=ft.Icons.SEARCH,
        )
        out.append(self._card(ft.Column([
            search_field,
            ft.Row([
                self._button("Найти", self._on_search_submit, primary=True,
                             icon=ft.Icons.SEARCH, expand=True),
                self._button("Случать всё", self._on_play_results,
                             icon=ft.Icons.PLAY_ARROW, expand=True),
            ], spacing=8),
        ], spacing=8)))

        out.append(self._section("Жанры и подборки"))
        chips = []
        for g in QUICK_GENRES:
            sel = g in self.selected_genres
            chips.append(ft.Container(
                content=ft.Text(g, size=12, color=t["ink"] if sel else t["bone"]),
                padding=ft.Padding(12, 8, 12, 8),
                border_radius=18,
                bgcolor=t["gold"] if sel else hexrgba(t["panel2"], 0.9),
                border=ft.Border.all(1, hexrgba(t["gold"], 0.35)),
            ))
        # делаем кликабельными через GestureDetector
        out.append(ft.Row([
            ft.GestureDetector(
                content=chips[k],
                on_tap=lambda e, genre=QUICK_GENRES[k]: self._toggle_genre(genre),
            )
            for k in range(len(QUICK_GENRES))
        ], scroll=ft.ScrollMode.AUTO, spacing=6))

        if self.selected_genres:
            out.append(self._button("▶ Подборка по жанрам", self._on_genre_mix,
                                    primary=True, icon=ft.Icons.AUTO_AWESOME, expand=True))

        an = store.analysis()
        top_artists = (an.get("topArtists") or [])[:6]
        if top_artists:
            out.append(self._section("Твои исполнители"))
            out.append(ft.Row([
                ft.GestureDetector(
                    content=ft.Container(
                        content=ft.Column([
                            ft.Text(a["name"][:16], size=12, color=t["bone"], max_lines=1),
                            self._muted(str(a["count"]) + " трек.", size=10),
                        ], spacing=2),
                        padding=ft.Padding(10, 8, 10, 8), border_radius=10,
                        bgcolor=hexrgba(t["blood"], 0.25),
                        border=ft.Border.all(1, hexrgba(t["gold"], 0.2)),
                    ),
                    on_tap=lambda e, name=a["name"]: self._search_text(name),
                )
                for a in top_artists
            ], scroll=ft.ScrollMode.AUTO, spacing=8))

        if self.searching:
            out.append(self._card(ft.Row([
                ft.ProgressBar(width=22, color=t["gold"]),
                ft.Text("Ищу музыку…", size=14, color=t["gold"]),
            ], spacing=10)))
        elif self.search_msg:
            out.append(self._card(self._muted(self.search_msg)))

        out.append(self._section("Результаты", trailing=self._muted(f"{len(self.results)}")))
        for it in self.results[:40]:
            out.append(self._result_card(it))
        if not self.results and not self.searching:
            hist = store.load_history()
            if hist:
                out.append(self._section("Недавно слушал"))
                for it in reversed(hist[-10:]):
                    out.append(self._queue_card(it, 0, active=False, source_items=[it]))
        return out

    def _result_card(self, it):
        t = self._colors()
        title = it.get("title") or it.get("url") or "?"
        artist = it.get("artist") or "Неизвестный"
        dur = fmt_time(it.get("dur"))
        return self._card(ft.Row([
            ft.Column([
                ft.Text(title, size=14, weight=ft.FontWeight.W_600, color=t["bone"], max_lines=1),
                self._muted(f"{artist} · {dur}" + (" · офлайн" if it.get("cached") else ""), size=11),
            ], expand=True, spacing=2),
            ft.GestureDetector(
                content=ft.Container(
                    content=ft.Text("+", size=20, color=t["gold"]),
                    width=44, height=44, border_radius=12,
                    bgcolor=hexrgba(t["gold"], 0.10),
                    alignment=ft.Alignment(0, 0),
                ),
                on_tap=lambda e, item=it: self._add_to_queue(item),
            ),
            ft.GestureDetector(
                content=ft.Container(
                    content=ft.Icon(ft.Icons.PLAY_ARROW, size=22, color=t["ink"]),
                    width=48, height=48, border_radius=12, bgcolor=t["gold"],
                    alignment=ft.Alignment(0, 0),
                ),
                on_tap=lambda e, item=it: self._start_play(items=[item], index=0),
            ),
        ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER), pad=8)

    # --- Вкладка 3: Статистика ---

    def _tab_stats(self):
        t = self._colors()
        an = store.analysis()
        out = [self._section("Статистика прослушивания")]

        def metric(label, value):
            return ft.Container(
                content=ft.Column([
                    ft.Text(value, size=20, weight=ft.FontWeight.W_700, color=t["gold"]),
                    self._muted(label, size=11),
                ], spacing=2),
                padding=ft.Padding(12, 10, 12, 10),
                border_radius=12,
                bgcolor=hexrgba(t["panel"], 0.9),
                border=ft.Border.all(1, hexrgba(t["gold"], 0.18)),
                expand=True,
            )

        out.append(ft.Row([
            metric("треков", str(an.get("total", 0))),
            metric("времени", fmt_dur(an.get("totalSeconds", 0))),
        ], spacing=8))
        out.append(ft.Row([
            metric("сегодня", str(an.get("today", 0))),
            metric("за неделю", str(an.get("week", 0))),
            metric("артистов", str(an.get("uniqueArtists", 0))),
        ], spacing=8))
        out.append(self._muted(f"Офлайн в кэше: {an.get('cached', 0)} трек."))

        top = (an.get("topArtists") or [])[:10]
        out.append(self._section("Топ исполнителей"))
        if not top:
            out.append(self._card(self._muted("Слушай музыку — здесь появятся твои исполнители.")))
        max_c = max([a["count"] for a in top] or [1])
        for a in top:
            frac = a["count"] / max_c
            out.append(self._card(ft.Column([
                ft.Row([
                    ft.Text(a["name"], size=14, color=t["bone"], max_lines=1, expand=True),
                    ft.Text(f"{a['count']} · {fmt_dur(a.get('seconds', 0))}", size=12, color=t["gold"]),
                ]),
                ft.Container(
                    height=4, border_radius=2,
                    bgcolor=hexrgba(t["gold"], 0.12 * frac + 0.04),
                    width=int(240 * frac + 20),
                ),
            ], spacing=5), pad=8))

        hist = store.load_history()
        out.append(self._section("Топ треков", trailing=self._muted(f"{len(hist)} в истории")))
        counts = {}
        for it in hist:
            k = store.track_key(it)
            if k not in counts:
                counts[k] = {"item": it, "count": 0}
            counts[k]["count"] += 1
        for row in sorted(counts.values(), key=lambda x: -x["count"])[:10]:
            it = row["item"]
            out.append(self._card(ft.Row([
                ft.Column([
                    ft.Text(it.get("title") or it.get("url") or "?", size=13, color=t["bone"], max_lines=1),
                    self._muted(it.get("artist") or "Неизвестный", size=11),
                ], expand=True, spacing=2),
                ft.Text("×" + str(row["count"]), size=13, color=t["gold"]),
            ]), pad=8,
                on_tap=lambda e, item=it: self._start_play(items=[item], index=0)))
        return out

    # --- Вкладка 4: Офлайн и Настройки ---

    def _tab_offline(self):
        t = self._colors()
        out = [self._section("Офлайн-кэш")]
        files = []
        try:
            files = [os.path.join(paths.cache_dir(), n) for n in os.listdir(paths.cache_dir())]
            files = [p for p in files if os.path.isfile(p) and not p.endswith(".part")]
        except Exception:
            pass
        size = sum(os.path.getsize(p) for p in files) / 1024 / 1024
        out.append(self._card(ft.Column([
            ft.Text(f"{len(files)} файлов · {size:.1f} МБ", size=16, color=t["gold"]),
            self._muted("Треки сохраняются в offline_cache/ и играют без интернета."),
            ft.Row([
                self._button("Очистить кэш", self._on_clear_cache, height=44, expand=True),
                self._button("Очистить историю", self._on_clear_history, height=44, expand=True),
            ], spacing=8),
        ], spacing=8)))

        out.append(self._section("Синхронизация с ПК"))
        out.append(self._card(ft.Column([
            self._muted("Телефон и ПК должны быть в одной Wi-Fi. На ПК открой «Синхронизация» и возьми 6-значный код."),
            self._button("Найти ПК в сети", self._on_discover, height=48,
                         icon=ft.Icons.WIFI_FIND, expand=True),
        ] + [
            self._card(ft.Row([
                ft.Column([ft.Text(d["device"], size=13, color=t["bone"]),
                           self._muted(d["url"], size=11)], expand=True, spacing=2),
                self._button("Выбрать", lambda e, u=d["url"]: self._pick_server(u), height=40),
            ]), pad=8)
            for d in self.discovered[:4]
        ] + [
            self.sync_url,
            self.sync_code,
            ft.Row([
                self._button("Сопрячь", self._on_pair, primary=True, height=50,
                             icon=ft.Icons.LINK, expand=True),
                self._button("⟳ Синхр.", self._on_sync_now, height=50,
                             icon=ft.Icons.SYNC, expand=True),
            ], spacing=8),
            self._muted(self.sync_msg or (
                "Подключено к " + self.sync_cfg.get("server_url", "")
                if self._sync_client and self._sync_client.running
                else "Не подключено"), size=12),
            self._muted("История, плейлисты, источники и статистика сливаются автоматически каждые 12 с. Очередь остаётся на устройстве."),
        ], spacing=8)))

        out.append(self._section("Оформление"))
        out.append(ft.Row([
            ft.GestureDetector(
                content=ft.Container(
                    content=ft.Column([
                        ft.Container(width=26, height=26, border_radius=8, bgcolor=pal["gold"]),
                        ft.Text(pal["name"], size=11, color=t["bone"], max_lines=1),
                    ], spacing=4, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                    padding=ft.Padding(10, 8, 10, 8), border_radius=12,
                    bgcolor=hexrgba(t["gold"], 0.14 if key == self._theme_id else 0.04),
                    border=ft.Border.all(1, t["gold"] if key == self._theme_id else hexrgba(t["gold"], 0.18)),
                    width=88,
                ),
                on_tap=lambda e, k=key: self._set_theme(k),
            )
            for key, pal in themes.THEMES.items()
        ], scroll=ft.ScrollMode.AUTO, spacing=8))
        out.append(self._muted("Nocturne 3.0 · общее ядро core/ с ПК"))
        return out

    # --- действия ---

    def _start_play(self, items, index):
        if not items:
            return
        payload = {"items": list(items), "index": int(index)}
        import base64, json
        b = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode()).decode().rstrip("=")
        try:
            player.playqueue(b)
            self.request_redraw()
        except Exception as e:
            self.toast("Ошибка запуска: " + str(e)[:100])

    def _on_toggle(self, e):
        st = player.status()
        if not player.is_running():
            q = player.load_queue()
            if (q.get("items")):
                self._start_play(q["items"], max(0, int(q.get("index", 0))))
            return
        player.toggle()
        self.redraw()

    def _on_prev(self, e):
        player.prev_track()
        self.redraw()

    def _on_next(self, e):
        player.next_track()
        self.redraw()

    def _on_stop(self, e):
        player.stop()
        self.redraw()

    def _on_seek(self, e):
        self._seeking = False
        try:
            dur = player.read_status().get("dur") or 0
            val = float(e.control.value if hasattr(e.control, "value") else e.data)
            if dur > 0:
                player.seek_abs(val / 1000.0 * dur)
        except Exception:
            pass
        self.redraw()

    def _on_volume(self, e):
        try:
            self._volume = max(0, min(100, int(float(e.control.value if hasattr(e.control, "value") else e.data))))
            player.set_volume(self._volume)
        except Exception:
            pass

    def _on_play_queue(self, e):
        q = player.load_queue()
        items = q.get("items") or []
        if items:
            self._start_play(items, 0)

    def _add_to_queue(self, item):
        q = player.load_queue()
        items = list(q.get("items") or [])
        items.append(item)
        q["items"] = items
        if q.get("index", -1) < 0:
            q["index"] = 0
        player.save_queue(q)
        self.toast("Добавлено в очередь: " + (item.get("title") or "?")[:40])

    def _toggle_genre(self, genre):
        if genre in self.selected_genres:
            self.selected_genres.discard(genre)
        else:
            self.selected_genres.add(genre)
        self.redraw()

    def _on_genre_mix(self, e):
        q = ", ".join(sorted(self.selected_genres))
        self._search_text(q, play=True)

    def _search_text(self, text, play=False):
        self.query = text or ""
        self.searching = True
        self.search_msg = ""
        self.redraw()

        def worker():
            try:
                res = search_mod.search(self.query)
            except Exception as exc:
                res, err = [], str(exc)[:120]
                self.search_msg = err
            else:
                self.search_msg = "" if res else "Ничего не найдено"
            self.results = res or []
            self.searching = False
            if play and self.results:
                self._start_play(self.results, 0)
            self.request_redraw()

        self.page.run_thread(worker)

    def _on_search_submit(self, e):
        try:
            self.query = (e.control.value or "").strip()
        except Exception:
            pass
        if self.query:
            self._search_text(self.query)

    def _on_play_results(self, e):
        if self.results:
            self._start_play(self.results, 0)
        else:
            self.toast("Сначала найди треки")

    def _on_clear_cache(self, e):
        try:
            for n in os.listdir(paths.cache_dir()):
                p = os.path.join(paths.cache_dir(), n)
                if os.path.isfile(p):
                    os.unlink(p)
            store.save_json(paths.CACHE_MAP, {})
            self.toast("Кэш очищен")
        except Exception as exc:
            self.toast("Ошибка: " + str(exc)[:100])

    def _on_clear_history(self, e):
        store.clear_history()
        self.toast("История очищена")

    def _set_theme(self, key):
        self._theme_id = key
        self._palette = themes.theme(key)
        store.save_prefs({"theme": key})
        self.redraw()

    # --- синхронизация ---

    def _start_sync_client(self):
        cfg = sync_mod.load_config()
        self.sync_cfg = cfg
        if cfg.get("client_enabled") and cfg.get("server_url") and cfg.get("token"):
            self._sync_client = sync_mod.SyncClient(
                cfg["server_url"], cfg["token"], on_update=self._data_changed)
            self._sync_client.start()

    def _on_discover(self, e):
        def worker():
            self.discovered = sync_mod.discover(timeout=2.0)
            self.sync_msg = f"Найдено ПК: {len(self.discovered)}" if self.discovered else "ПК не найден — введи адрес вручную"
            self.request_redraw()
        self.page.run_thread(worker)

    def _pick_server(self, url):
        self.sync_url.value = url
        try:
            self.sync_url.update()
        except Exception:
            pass
        self.toast("Выбран " + url)

    def _on_pair(self, e):
        url = (self.sync_url.value or "").strip()
        code = (self.sync_code.value or "").strip()
        if not url or not code:
            self.toast("Введи адрес ПК и код")
            return

        def worker():
            try:
                client = sync_mod.SyncClient(url)
                res = client.pair(code, device_name=os.environ.get("NOCTURNE_DEVICE_NAME", "Телефон Nocturne"))
                client.on_update = self._data_changed
                client.start()
                self._sync_client = client
                self.sync_cfg = sync_mod.load_config()
                self.sync_msg = "Сопряжено с " + str(res.get("device") or url) + " ✓"
                self.request_redraw()
            except Exception as exc:
                self.sync_msg = "Не удалось сопрячь: " + str(exc)[:100]
                self.request_redraw()

        self.page.run_thread(worker)

    def _on_sync_now(self, e):
        def worker():
            if not self._sync_client:
                self._start_sync_client()
            if not self._sync_client:
                self.sync_msg = "Сначала сопряги телефон с ПК"
            else:
                try:
                    self._sync_client.sync_once()
                    self.sync_msg = "Синхронизировано ✓"
                except Exception as exc:
                    self.sync_msg = "Ошибка синхронизации: " + str(exc)[:100]
            self.request_redraw()
        self.page.run_thread(worker)
