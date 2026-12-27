"""Мобильный интерфейс Nocturne на Flet (вертикальный экран смартфона).

Повторяет классический интерфейс Nocturne 2.12: соборная палитра по умолчанию,
вкладки Плеер / Поиск / История / Вкусы / Плейлисты / Профиль / Синхронизация,
плеер с очередью и сохранёнными ссылками, поиск с рекомендациями, плейлисты,
анализ прослушивания и синхронизация с ПК. Данные и воспроизведение идут через
общее ядро core/ и FletAudioBackend (flet_audio).
"""
import asyncio
import json
import os
import threading
import time

import flet as ft

from core import paths, player, search as search_mod, store, sync as sync_mod, themes

try:
    from audio import FletAudioBackend
except ImportError:
    from phone.audio import FletAudioBackend


TABS = [
    ("player", "Плеер", "♱"),
    ("search", "Поиск", "⌕"),
    ("history", "История", "☾"),
    ("prefs", "Вкусы", "⚙"),
    ("playlists", "Плейлисты", "≡"),
    ("profile", "Профиль", "☥"),
    ("sync", "Синхронизация", "⇄"),
]

PROFILE_SECTIONS = [
    ("profile", "Профиль", "☥"),
    ("playlists", "Плейлисты", "≡"),
    ("analysis", "Анализ", "◈"),
    ("music", "Моя музыка", "♫"),
]

THEME_META = {
    "gothic": ("Готика", "♱", "Тёмный бордовый, золото, классический Nocturne."),
    "cathedral": ("Собор", "✠", "Холодный камень, сталь и лунный свет."),
    "velvet": ("Бархат", "☾", "Фиолетовый неон, мистический клубный вайб."),
    "emerald": ("Изумруд", "⚔", "Тёмно-зелёный, алхимия и спокойная глубина."),
}

DEFAULT_FAV_GENRES = (
    "фонк, дарквейв, рок, поп, джаз, хип-хоп, металл, электроника, рэп, инди"
)
DEFAULT_FAV_ARTISTS = "The Weeknd, Miyagi, Скриптонит"
PROFILE_RUNES = ["☥", "♱", "☾", "✦", "⚔", "🜏", "✠", "☠"]
DANGER = "#E07A7A"

DEMO_TRACKS = [
    {
        "id": "demo:soundhelix-1",
        "title": "Nocturne Demo — I",
        "artist": "SoundHelix",
        "dur": 372,
        "url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3",
        "source": "url",
        "thumb": "",
    },
    {
        "id": "demo:soundhelix-2",
        "title": "Nocturne Demo — II",
        "artist": "SoundHelix",
        "dur": 425,
        "url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-2.mp3",
        "source": "url",
        "thumb": "",
    },
    {
        "id": "demo:soundhelix-3",
        "title": "Nocturne Demo — III",
        "artist": "SoundHelix",
        "dur": 343,
        "url": "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-3.mp3",
        "source": "url",
        "thumb": "",
    },
]


def fmt_time(sec):
    sec = max(0, int(sec or 0))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def fmt_dur(sec):
    sec = max(0, int(sec or 0))
    if sec < 3600:
        return f"{sec // 60} мин"
    return f"{sec // 3600} ч {sec % 3600 // 60} мин"


def hexrgba(color, alpha=1.0):
    c = (color or "#C9D6E5").lstrip("#")
    return ft.Colors.with_opacity(alpha, "#" + c)


def parse_csv(text):
    out = []
    seen = set()
    for part in str(text or "").split(","):
        val = part.strip()
        if val and val.lower() not in seen:
            seen.add(val.lower())
            out.append(val)
    return out


def track_active(st, item):
    if not st or st.get("state") == "stopped":
        return False
    if not item:
        return False
    sid = str(st.get("id") or "")
    surl = str(st.get("url") or "")
    iid = str(item.get("id") or "")
    iurl = str(item.get("url") or "")
    return bool((sid and iid and sid == iid) or (surl and iurl and surl == iurl))


def source_name(url):
    u = str(url or "")
    if "dzcdn.net" in u:
        return "Deezer превью"
    if "soundhelix.com" in u:
        return "Демо трек"
    if not u:
        return "—"
    return "Прямая ссылка/браузер"


def source_domain(url):
    u = str(url or "")
    if not u:
        return "—"
    try:
        return u.split("/")[2]
    except Exception:
        return u


class NocturneApp:
    def __init__(self, page: ft.Page):
        self.page = page
        paths.ensure_dirs()

        raw_prefs = store.load_json(paths.PREFS, {})
        if not isinstance(raw_prefs, dict):
            raw_prefs = {}
        prefs = store.load_prefs()

        theme_id = raw_prefs.get("theme")
        if theme_id not in themes.THEMES:
            theme_id = "cathedral"
            store.save_prefs({"theme": theme_id})
        self._theme_id = theme_id
        self._palette = themes.theme(theme_id)

        self.fav_genres = str(raw_prefs["favGenres"]) if "favGenres" in raw_prefs else DEFAULT_FAV_GENRES
        self.fav_artists = str(raw_prefs["favArtists"]) if "favArtists" in raw_prefs else DEFAULT_FAV_ARTISTS
        if "favGenres" not in raw_prefs:
            store.save_prefs({"favGenres": self.fav_genres})
        if "favArtists" not in raw_prefs:
            store.save_prefs({"favArtists": self.fav_artists})

        self.profile_name = str(raw_prefs.get("profileName") or "Мой профиль")
        self.profile_bio = str(raw_prefs.get("profileBio") or "Слушаю музыку в Nocturne")
        self.profile_rune = str(raw_prefs.get("rune") or "☥")
        if "rune" not in raw_prefs:
            store.save_prefs({"rune": self.profile_rune})

        try:
            self._volume = max(0, min(100, int(prefs.get("volume", 100))))
        except Exception:
            self._volume = 100
        try:
            self.queue_limit = int(raw_prefs["queueLimit"]) if "queueLimit" in raw_prefs else 50
        except Exception:
            self.queue_limit = 50
        if self.queue_limit < 10:
            self.queue_limit = 50

        self.tab = "player"
        self.profile_section = str(raw_prefs.get("profileSection") or "profile")
        if self.profile_section not in [x[0] for x in PROFILE_SECTIONS]:
            self.profile_section = "profile"
        self.selected_playlist = str(raw_prefs.get("selectedPlaylist") or "")

        self.query = ""
        self.last_query = ""
        results = store.load_json(paths.RESULTS, [])
        self.results = results if isinstance(results, list) else []
        self.shown_query = store.text_read(paths.QUERY, "") or ""
        self.searching = False
        self.search_msg = ""
        self._search_seq = 0
        self.selected_genres = []
        self.selected_artist = ""

        self.source_label = ""
        self.source_url = ""
        self.src_msg = ""
        self.preview_id = ""
        self.new_playlist_name = ""

        self.sync_cfg = sync_mod.load_config()
        self.sync_url_value = str(self.sync_cfg.get("server_url") or "")
        self.sync_code_value = ""
        self.sync_msg = ""
        self.discovered = []
        self._sync_client = None

        self._seeking = False
        self._clipboard = None
        self._busy = False
        self._last_sig = None
        self._pending = False
        self._pending_force = False
        self._redraw_lock = threading.Lock()
        self._live_slider = None
        self._live_pos = None
        self._live_dur = None
        self._live_progress = None
        self._live_cover_text = None
        self._live_cover_box = None
        self._st = {}
        self._queue = {"items": [], "index": -1}

        t = self._palette
        page.title = "Nocturne"
        page.padding = 0
        page.spacing = 0
        page.bgcolor = t["ink"]
        page.theme_mode = ft.ThemeMode.DARK
        try:
            page.theme = ft.Theme(color_scheme_seed=t["gold"])
        except Exception:
            pass

        self.backend = FletAudioBackend(page, on_ui_change=self.request_redraw)
        player.set_backend(self.backend)
        player.set_sync_hook(self._data_changed)
        try:
            self.backend.set_volume(self._volume)
        except Exception:
            pass

        # Постоянный заголовок: обновляется без пересборки поля ввода.
        self.header_rune_text = ft.Text(self.profile_rune, size=24, color=t["gold"])
        self.header_title_text = ft.Text("NOCTURNE", size=18, weight=ft.FontWeight.W_700,
                                         color=t["bone"], no_wrap=True)
        self.header_sub_text = ft.Text("", size=11, color=t["ash"], max_lines=1,
                                       no_wrap=True, overflow=ft.TextOverflow.ELLIPSIS)
        self.header_status_text = ft.Text("тишина", size=11, color=t["gold"],
                                          no_wrap=True, text_align=ft.TextAlign.CENTER)
        self.header_status_box = ft.Container(
            content=self.header_status_text,
            padding=ft.Padding.symmetric(horizontal=9, vertical=5),
            border_radius=14,
            alignment=ft.Alignment(0, 0),
        )
        self.header_identity = ft.Container(
            content=ft.Row([
                self.header_rune_text,
                ft.Column([
                    self.header_title_text,
                    self.header_sub_text,
                ], spacing=0, expand=True),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            expand=True,
            on_click=lambda e: self.switch_tab("profile"),
            padding=ft.Padding(0, 0, 6, 0),
        )
        self.header = ft.Container(
            content=ft.Row([
                self.header_identity,
                self.header_status_box,
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding(14, 12, 14, 12),
            border_radius=16,
            border=ft.Border.all(1, hexrgba(t["gold"], 0.28)),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(-1, -1), end=ft.Alignment(1, 1),
                colors=[t["glow"], t["panel"], t["ink"]],
            ),
        )

        self.tabs_row = ft.Row(controls=[], scroll=ft.ScrollMode.AUTO, spacing=6)
        self.tabs_box = ft.Container(
            content=self.tabs_row,
            padding=ft.Padding(12, 8, 12, 6),
        )

        self.body = ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10)
        self.body_box = ft.Container(
            content=self.body,
            expand=True,
            padding=ft.Padding(12, 6, 12, 14),
        )

        self.root = ft.SafeArea(
            content=ft.Column([self.header, self.tabs_box, self.body_box],
                              expand=True, spacing=0),
            expand=True,
            avoid_intrusions_top=True,
            avoid_intrusions_bottom=True,
            avoid_intrusions_left=True,
            avoid_intrusions_right=True,
            maintain_bottom_view_padding=False,
        )
        page.add(self.root)

        self._start_sync_client()
        self.redraw()

    # --- общая инфраструктура ---

    def _colors(self):
        return self._palette

    def _theme_name(self):
        return themes.THEMES.get(self._theme_id, themes.THEMES["cathedral"]).get("name", "Собор")

    def _active_tab(self):
        if self.tab == "profile" and self.profile_section == "playlists":
            return "playlists"
        return self.tab

    def _genres(self):
        return parse_csv(self.fav_genres)

    def _artists(self):
        return parse_csv(self.fav_artists)

    def _quick_query(self):
        genres = []
        selected_lower = {x.lower() for x in self.selected_genres}
        for g in self._genres():
            if g.lower() in selected_lower:
                genres.append(g)
        parts = [self.selected_artist] if self.selected_artist else []
        parts.extend(genres)
        return " ".join(x for x in parts if x).strip()

    def _persist_ui_state(self, **vals):
        try:
            store.save_prefs(vals)
        except Exception:
            pass

    # --- безопасная перерисовка ---

    def request_redraw(self, force=False):
        """Планирует перерисовку из любого потока, объединяя частые события."""
        with self._redraw_lock:
            if force:
                self._pending_force = True
            if self._pending:
                return
            self._pending = True
        try:
            self.page.run_task(self._async_redraw)
        except Exception:
            with self._redraw_lock:
                self._pending = False
            try:
                self._redraw_impl(force)
            except Exception:
                pass

    async def _async_redraw(self):
        try:
            await asyncio.sleep(0.04)
            with self._redraw_lock:
                force = self._pending_force
                self._pending_force = False
                self._pending = False
            self._redraw_impl(force)
        except Exception:
            with self._redraw_lock:
                self._pending = False

    def _data_changed(self):
        """Вызывается core.player / синхронизацией при изменении данных."""
        self.request_redraw(force=True)

    def redraw(self):
        self._redraw_impl(True)

    def _status_signature(self, st, q):
        return (
            st.get("state"), st.get("id"), st.get("url"), st.get("title"),
            int(st.get("dur") or 0), bool(st.get("cached")),
            len(q.get("items") or []), int(q.get("index", -1)),
        )

    def _redraw_impl(self, force=False):
        st = player.status()
        q = player.load_queue()
        sig = self._status_signature(st, q)
        if not force and sig == self._last_sig:
            if self.tab == "player":
                self._update_live(st)
            return
        self._last_sig = sig
        self._st = st
        self._queue = q
        t = self._colors()
        try:
            self.page.bgcolor = t["ink"]
        except Exception:
            pass
        self._update_header(st)
        self.tabs_row.controls = self._build_tabs()
        self._live_slider = None
        self._live_pos = None
        self._live_dur = None
        self._live_progress = None
        self._live_cover_text = None
        self._live_cover_box = None
        self.body.controls = self._build_tab_content(st, q)
        try:
            self.body.update()
        except Exception:
            pass
        try:
            self.tabs_row.update()
        except Exception:
            pass
        try:
            self.header.update()
        except Exception:
            pass

    def _update_header(self, st):
        t = self._colors()
        state = st.get("state")
        status = "играет" if state == "playing" else ("пауза" if state == "paused" else "тишина")
        self.header_rune_text.value = self.profile_rune
        self.header_rune_text.color = t["gold"]
        self.header_title_text.color = t["bone"]
        self.header_sub_text.value = f"{self._profile_display_name()} • тема: {self._theme_name()}"
        self.header_sub_text.color = t["ash"]
        self.header_status_text.value = status
        self.header_status_text.color = t["gold"]
        self.header_status_box.bgcolor = hexrgba(t["gold"], 0.08)
        self.header_status_box.border = ft.Border.all(1, hexrgba(t["gold"], 0.30))
        self.header.border = ft.Border.all(1, hexrgba(t["gold"], 0.28))
        self.header.gradient = ft.LinearGradient(
            begin=ft.Alignment(-1, -1), end=ft.Alignment(1, 1),
            colors=[t["glow"], t["panel"], t["ink"]],
        )

    def _update_live(self, st):
        if self._seeking:
            return
        pos = max(0, int(st.get("pos") or 0))
        dur = max(0, int(st.get("dur") or 0))
        changed = []
        if self._live_slider is not None and dur > 0:
            try:
                self._live_slider.max = max(1, dur)
                self._live_slider.value = min(pos, max(1, dur))
                self._live_slider.update()
            except Exception:
                pass
        if self._live_progress is not None and dur > 0:
            try:
                self._live_progress.value = max(0.0, min(1.0, pos / dur))
                self._live_progress.update()
            except Exception:
                pass
        if self._live_pos is not None:
            self._live_pos.value = fmt_time(pos) if dur > 0 else "--:--"
            changed.append(self._live_pos)
        if self._live_dur is not None:
            self._live_dur.value = fmt_time(dur) if dur > 0 else "--:--"
            changed.append(self._live_dur)
        for c in changed:
            try:
                c.update()
            except Exception:
                pass

    def _build_tabs(self):
        t = self._colors()
        active = self._active_tab()
        chips = []
        for tid, label, mark in TABS:
            on = tid == active
            chips.append(ft.Container(
                content=ft.Row([
                    ft.Text(mark, size=12, color=t["gold"] if on else t["ash"], no_wrap=True),
                    ft.Text(label, size=12, color=t["bone"] if on else t["ash"],
                            weight=ft.FontWeight.W_600 if on else ft.FontWeight.NORMAL,
                            no_wrap=True, max_lines=1),
                ], spacing=5, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                border_radius=10,
                bgcolor=hexrgba(t["blood"], 0.24) if on else hexrgba(t["panel"], 0.72),
                border=ft.Border.all(1, hexrgba(t["gold"], 0.55) if on else hexrgba(t["ash"], 0.18)),
                on_click=lambda e, key=tid: self.switch_tab(key),
            ))
        return chips

    def switch_tab(self, tab):
        if tab == "playlists":
            self.tab = "profile"
            self.profile_section = "playlists"
        elif tab == "profile":
            self.tab = "profile"
            if self.profile_section == "playlists":
                self.profile_section = "profile"
        else:
            self.tab = tab
        try:
            self.page.run_task(self.body.scroll_to, offset=0, duration=120)
        except Exception:
            pass
        self.redraw()

    def _build_tab_content(self, st, q):
        if self.tab == "player":
            return self._tab_player(st, q)
        if self.tab == "search":
            return self._tab_search(st)
        if self.tab == "history":
            return self._tab_history(st)
        if self.tab == "prefs":
            return self._tab_prefs()
        if self.tab == "profile":
            return self._tab_profile(st, q)
        return self._tab_sync()

    # --- общие виджеты ---

    def toast(self, text):
        t = self._colors()
        try:
            self.page.show_dialog(ft.SnackBar(
                content=ft.Text(str(text)[:180], color=t["bone"]),
                bgcolor=t["panel2"],
                duration=2200,
            ))
        except Exception:
            pass

    def _section(self, text, trailing=None):
        t = self._colors()
        row = [
            ft.Text("✦", size=12, color=t["gold"], no_wrap=True),
            ft.Text(str(text).upper(), size=11, weight=ft.FontWeight.W_700,
                    color=t["gold"], no_wrap=True, max_lines=1),
            ft.Container(expand=True, height=1, bgcolor=hexrgba(t["gold"], 0.22)),
        ]
        if trailing is not None:
            row.append(trailing)
        return ft.Row(row, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def _muted(self, text, size=12, color=None, max_lines=2, align=None):
        return ft.Text(str(text or ""), size=size, color=color or self._colors()["ash"],
                       max_lines=max_lines, text_align=align)

    def _card(self, content, pad=14, highlight=False, gradient=False, on_tap=None,
              border_color=None, bgcolor=None):
        t = self._colors()
        kwargs = {
            "content": content,
            "padding": pad,
            "border_radius": 14,
            "border": ft.Border.all(1, border_color or hexrgba(t["gold"], 0.28 if highlight else 0.18)),
        }
        if gradient:
            kwargs["gradient"] = ft.LinearGradient(
                begin=ft.Alignment(-1, -1), end=ft.Alignment(1, 1),
                colors=[t["glow"], t["panel"], t["ink"]],
            )
            kwargs["bgcolor"] = None
        else:
            kwargs["bgcolor"] = bgcolor or (hexrgba(t["panel2"], 0.78) if highlight else hexrgba(t["panel"], 0.88))
        if on_tap is not None:
            kwargs["on_click"] = on_tap
        return ft.Container(**kwargs)

    def _btn(self, label, on_click, tone="plain", height=38, expand=False, width=None,
             text_size=12, icon=None, bold=False, radius=10):
        t = self._colors()
        if tone == "primary":
            bg, border, fg = hexrgba(t["blood"], 0.55), hexrgba(t["gold"], 0.45), t["bone"]
        elif tone == "gold":
            bg, border, fg = hexrgba(t["gold"], 0.10), hexrgba(t["gold"], 0.30), t["gold"]
        elif tone == "muted":
            bg, border, fg = hexrgba(t["panel2"], 0.50), hexrgba(t["ash"], 0.18), t["ash"]
        elif tone == "danger":
            bg, border, fg = hexrgba(DANGER, 0.10), hexrgba(DANGER, 0.30), DANGER
        elif tone == "solid":
            bg, border, fg = t["gold"], t["gold"], t["ink"]
        else:
            bg, border, fg = hexrgba(t["panel2"], 0.76), hexrgba(t["ash"], 0.22), t["bone"]
        items = []
        if icon is not None:
            items.append(ft.Icon(icon, size=16, color=fg))
        items.append(ft.Text(label, size=text_size, color=fg,
                             weight=ft.FontWeight.W_700 if bold else ft.FontWeight.W_500,
                             no_wrap=True, max_lines=1, text_align=ft.TextAlign.CENTER))
        kwargs = {
            "content": ft.Row(items, spacing=5, tight=True, alignment=ft.MainAxisAlignment.CENTER,
                              vertical_alignment=ft.CrossAxisAlignment.CENTER),
            "height": height,
            "padding": ft.Padding.symmetric(horizontal=8, vertical=0),
            "alignment": ft.Alignment(0, 0),
            "border_radius": radius,
            "bgcolor": bg,
            "border": ft.Border.all(1, border),
            "on_click": on_click,
        }
        if expand:
            kwargs["expand"] = True
        if width is not None:
            kwargs["width"] = width
        return ft.Container(**kwargs)

    def _icon_btn(self, icon, on_click, tone="plain", size=48, icon_size=22, radius=14):
        t = self._colors()
        if tone == "primary":
            bg, border, fg = hexrgba(t["blood"], 0.55), hexrgba(t["gold"], 0.50), t["gold"]
        elif tone == "danger":
            bg, border, fg = hexrgba(DANGER, 0.08), hexrgba(DANGER, 0.28), DANGER
        elif tone == "gold":
            bg, border, fg = hexrgba(t["gold"], 0.08), hexrgba(t["gold"], 0.22), t["gold"]
        else:
            bg, border, fg = hexrgba(t["panel2"], 0.80), hexrgba(t["ash"], 0.22), t["bone"]
        return ft.Container(
            content=ft.Icon(icon, size=icon_size, color=fg),
            width=size, height=size,
            alignment=ft.Alignment(0, 0),
            border_radius=radius,
            bgcolor=bg,
            border=ft.Border.all(1, border),
            on_click=on_click,
        )

    def _input(self, value="", placeholder="", on_change=None, on_submit=None,
               height=44, expand=False, keyboard_type=None, max_length=None,
               text_size=14, autofocus=False):
        t = self._colors()
        kw = {
            "value": str(value or ""),
            "hint_text": placeholder,
            "hint_style": ft.TextStyle(color=hexrgba(t["ash"], 0.72), size=12),
            "height": height,
            "text_size": text_size,
            "color": t["bone"],
            "cursor_color": t["gold"],
            "filled": True,
            "fill_color": hexrgba(t["panel2"], 0.72),
            "border": {
                ft.ControlState.DEFAULT: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, hexrgba(t["gold"], 0.22)),
                    border_radius=10,
                ),
                ft.ControlState.FOCUSED: ft.OutlineInputBorder(
                    side=ft.BorderSide(1, t["gold"]),
                    border_radius=10,
                ),
            },
            "content_padding": ft.Padding.symmetric(horizontal=10, vertical=8),
            "dense": True,
            "on_change": on_change,
            "on_submit": on_submit,
            "expand": expand,
            "autofocus": autofocus,
        }
        if keyboard_type is not None:
            kw["keyboard_type"] = keyboard_type
        if max_length is not None:
            kw["max_length"] = max_length
        return ft.TextField(**kw)

    def _flow(self, controls, spacing=8):
        return ft.Row(controls, wrap=True, spacing=spacing, run_spacing=spacing,
                      vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def _empty(self, glyph, title, subtitle):
        t = self._colors()
        return self._card(ft.Column([
            ft.Text(glyph, size=28, color=t["gold"], text_align=ft.TextAlign.CENTER),
            ft.Text(title, size=15, weight=ft.FontWeight.W_700, color=t["bone"],
                    text_align=ft.TextAlign.CENTER),
            self._muted(subtitle, size=12, align=ft.TextAlign.CENTER, max_lines=4),
        ], spacing=7, horizontal_alignment=ft.CrossAxisAlignment.CENTER), pad=18)

    def _metric(self, label, value, value_size=19):
        t = self._colors()
        return ft.Container(
            content=ft.Column([
                ft.Text(str(value), size=value_size, weight=ft.FontWeight.W_700,
                        color=t["gold"], max_lines=1, no_wrap=True),
                self._muted(label, size=10, max_lines=1),
            ], spacing=2),
            padding=ft.Padding(9, 9, 9, 9),
            border_radius=12,
            bgcolor=hexrgba(t["panel2"], 0.65),
            border=ft.Border.all(1, hexrgba(t["ash"], 0.14)),
            expand=True,
        )

    def _active_playlist(self, playlists=None):
        pls = playlists if playlists is not None else store.load_playlists()
        if not pls:
            return None
        for p in pls:
            if str(p.get("id")) == self.selected_playlist:
                return p
        return pls[0]

    def _selected_or_pref_playlist(self):
        pls = store.load_playlists()
        active = self._active_playlist(pls)
        if active and self.selected_playlist != active.get("id"):
            self.selected_playlist = str(active.get("id") or "")
            self._persist_ui_state(selectedPlaylist=self.selected_playlist)
        return pls, active

    def _start_play(self, items, index, paused=False, go_player=True):
        items = [x for x in (items or []) if isinstance(x, dict)]
        if not items:
            return
        index = max(0, min(int(index or 0), len(items) - 1))
        payload = {"items": items, "index": index}
        b64 = store.b64e(json.dumps(payload, ensure_ascii=False))
        try:
            if paused:
                q = {"items": items, "index": index}
                player.save_queue(q)
                ok = player.play_track(items[index], q, index, paused=True)
            else:
                ok = player.playqueue(b64)
            if ok is False:
                self.toast("Не удалось запустить трек")
                return
            if go_player:
                self.tab = "player"
            self.redraw()
            self.request_redraw(force=True)
        except Exception as exc:
            self.toast("Ошибка запуска: " + str(exc)[:100])

    def _add_to_active_playlist(self, item):
        pls, active = self._selected_or_pref_playlist()
        if not active:
            self.tab = "profile"
            self.profile_section = "playlists"
            self.toast("Сначала создай плейлист")
            self.redraw()
            return False
        pid = str(active.get("id") or "")
        name = active.get("name") or "Плейлист"
        try:
            added = store.pl_add(pid, item)
        except Exception as exc:
            self.toast("Ошибка плейлиста: " + str(exc)[:100])
            return False
        if added:
            self.toast("Добавлено в «" + str(name) + "»")
        else:
            self.toast("Уже есть в «" + str(name) + "»")
        self.request_redraw(force=True)
        return bool(added)

    # --- общие элементы списков ---

    def _track_row(self, item, items, index, st, mode="result", on_delete=None):
        t = self._colors()
        active = track_active(st, item)
        playing = st.get("state") == "playing"
        title = item.get("title") or item.get("url") or "Без названия"
        artist = item.get("artist") or "Неизвестный исполнитель"
        dur = int(item.get("dur") or 0)
        sub = artist + (f"  ·  {fmt_time(dur)}" if dur > 0 else "")

        if mode in ("queue", "playlist", "library"):
            mark = "♫" if active and playing else str(index + 1)
        elif mode == "history":
            mark = "♫" if active and playing else "↺"
        else:
            mark = "♫" if active and playing else "♪"

        left = ft.Container(
            content=ft.Text(mark, size=12, color=t["gold"] if active else t["ash"],
                            weight=ft.FontWeight.W_700, text_align=ft.TextAlign.CENTER),
            width=40, height=40,
            border_radius=9,
            alignment=ft.Alignment(0, 0),
            bgcolor=hexrgba(t["blood"], 0.28) if active else hexrgba(t["gold"], 0.08),
            border=ft.Border.all(1, hexrgba(t["gold"], 0.45) if active else hexrgba(t["gold"], 0.18)),
        )

        info_controls = [
            ft.Text(title, size=13, weight=ft.FontWeight.W_600 if active else ft.FontWeight.W_500,
                    color=t["gold"] if active else t["bone"], max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS),
            self._muted(sub, size=11, max_lines=1),
        ]
        if mode == "history":
            tags = []
            tags.append(ft.Text("офлайн" if item.get("cached") else "онлайн", size=10,
                                color=t["gold"] if item.get("cached") else t["ash"]))
            if item.get("source"):
                tags.append(ft.Text(str(item.get("source"))[:18], size=10,
                                    color=hexrgba(t["ash"], 0.85)))
            info_controls.append(ft.Row(tags, spacing=8))
        elif item.get("cached"):
            info_controls[1] = self._muted(sub + "  ·  офлайн", size=11, max_lines=1)

        if mode == "playlist" and on_delete is not None:
            right = self._btn("✕", on_delete, tone="danger", width=32, height=32,
                              text_size=13, radius=8)
        else:
            label = ("Играет" if playing else "Пауза") if active else "Играть"
            plus_btn = ft.Container(
                content=ft.Text("+", size=17, color=t["gold"], text_align=ft.TextAlign.CENTER),
                width=30, height=30,
                alignment=ft.Alignment(0, 0),
                border_radius=8,
                bgcolor=hexrgba(t["panel2"], 0.65),
                border=ft.Border.all(1, hexrgba(t["gold"], 0.22)),
                on_click=lambda e, it=item: self._add_to_active_playlist(it),
            )
            right = ft.Column([
                ft.Text(label, size=10, color=t["gold"] if active else hexrgba(t["ash"], 0.9),
                        max_lines=1, no_wrap=True),
                plus_btn,
            ], spacing=5, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True)

        row = ft.Row([
            left,
            ft.Column(info_controls, spacing=2, expand=True),
            right,
        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        return self._card(
            row,
            pad=ft.Padding(10, 8, 8, 8),
            highlight=active,
            border_color=hexrgba(t["gold"], 0.52 if active else 0.14),
            bgcolor=hexrgba(t["blood"], 0.20) if active else hexrgba(t["panel"], 0.74),
            on_tap=lambda e, arr=list(items or []), idx=index: self._start_play(arr, idx),
        )

    def _url_btn(self, label, url, expand=True, height=34):
        t = self._colors()
        c = ft.Container(
            content=ft.Text(label, size=11, color=t["ash"], text_align=ft.TextAlign.CENTER,
                            no_wrap=True, max_lines=1),
            height=height,
            padding=ft.Padding.symmetric(horizontal=8, vertical=0),
            alignment=ft.Alignment(0, 0),
            border_radius=10,
            bgcolor=hexrgba(t["panel2"], 0.50),
            border=ft.Border.all(1, hexrgba(t["ash"], 0.18)),
            url=url,
        )
        if expand:
            c.expand = True
        return c

    def _status_pill_text(self, active):
        if not active:
            return "Играть"
        return "Играет" if self._st.get("state") == "playing" else "Пауза"

    # --- вкладка Плеер ---

    def _tab_player(self, st, q):
        t = self._colors()
        state = st.get("state") or "stopped"
        playing = state == "playing"
        paused = state == "paused"
        stopped = not playing and not paused
        items = q.get("items") or []
        idx = int(q.get("index", -1))
        has_queue = len(items) > 0
        has_track = (not stopped) or bool(st.get("url"))
        dur = int(st.get("dur") or 0)
        pos = max(0, min(int(st.get("pos") or 0), dur if dur > 0 else 0))
        out = []

        cover_text = ft.Text(self.profile_rune if has_track else "☾", size=34,
                             color=t["gold"], text_align=ft.TextAlign.CENTER)
        cover_status = ft.Text("звучит" if playing else ("пауза" if paused else "тишина"),
                               size=10, color=t["ash"], text_align=ft.TextAlign.CENTER)
        self._live_cover_text = cover_status
        cover = ft.Container(
            content=ft.Column([cover_text, cover_status], spacing=4,
                              alignment=ft.MainAxisAlignment.CENTER,
                              horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            width=112, height=112,
            alignment=ft.Alignment(0, 0),
            border_radius=18,
            border=ft.Border.all(1, hexrgba(t["gold"], 0.28)),
            gradient=ft.RadialGradient(
                center=ft.Alignment(-0.35, -0.30), radius=0.90,
                colors=[t["glow"], t["panel2"], t["ink"]],
            ),
        )

        queue_line = (
            f"Очередь готова • {len(items)} трек(ов)" if has_queue
            else "Отдельный плеер внутри приложения"
        )
        hero_children = [
            ft.Row([
                self._muted("Сейчас играет", size=11, max_lines=1),
                ft.Container(expand=True),
                ft.Text(f"{idx + 1 if idx >= 0 else 0}/{len(items)}", size=11,
                        color=t["gold"], no_wrap=True),
            ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([
                cover,
                ft.Column([
                    ft.Text(st.get("title") if has_track and st.get("title") else "Трек не выбран",
                            size=16, weight=ft.FontWeight.W_700, color=t["bone"],
                            max_lines=3, overflow=ft.TextOverflow.ELLIPSIS),
                    self._muted(
                        (st.get("artist") or "Неизвестный исполнитель") if has_track
                        else "Открой вкладку «Поиск» и нажми на трек.",
                        size=12, max_lines=2,
                    ),
                    ft.Text(queue_line, size=11, color=hexrgba(t["gold"], 0.85), max_lines=2),
                ], spacing=5, expand=True),
            ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ]

        # Прогресс и время
        slider_enabled = has_track and dur > 0
        slider = ft.Slider(
            min=0, max=max(1, dur), value=min(pos, max(1, dur)),
            active_color=t["gold"], inactive_color=hexrgba(t["ash"], 0.20),
            thumb_color=t["gold"],
            disabled=not slider_enabled,
            on_change_start=self._on_seek_start,
            on_change=self._on_slider_drag,
            on_change_end=self._on_seek_end,
        )
        self._live_slider = slider
        progress = slider

        self._live_pos = ft.Text(fmt_time(pos) if dur > 0 else "--:--", size=11,
                                 color=t["ash"], no_wrap=True)
        self._live_dur = ft.Text(fmt_time(dur) if dur > 0 else "--:--", size=11,
                                 color=t["ash"], no_wrap=True)
        hero_children.append(ft.Column([
            progress,
            ft.Row([self._live_pos, ft.Container(expand=True), self._live_dur]),
            ft.Row([
                self._btn("-15с", lambda e: self._seek_rel(-15), tone="plain",
                          height=34, expand=True, text_size=11),
                self._btn("+15с", lambda e: self._seek_rel(15), tone="plain",
                          height=34, expand=True, text_size=11),
                self._btn("В начало", lambda e: self._seek_abs(0), tone="gold",
                          height=34, expand=True, text_size=11),
            ], spacing=7),
        ], spacing=3))

        # Главные кнопки управления
        hero_children.append(ft.Row([
            self._icon_btn(ft.Icons.SKIP_PREVIOUS, self._on_prev, size=48, icon_size=22),
            self._icon_btn(ft.Icons.PAUSE if playing else ft.Icons.PLAY_ARROW,
                           self._on_toggle, tone="primary", size=58, icon_size=28, radius=18),
            self._icon_btn(ft.Icons.SKIP_NEXT, self._on_next, size=48, icon_size=22),
            self._icon_btn(ft.Icons.STOP, self._on_stop, tone="danger", size=48, icon_size=21),
        ], spacing=10, alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER))

        hero_children.append(ft.Row([
            self._btn("+ Трек", self._on_add_current, tone="gold", height=40,
                      expand=True, text_size=12),
            self._btn("К поиску", lambda e: self.switch_tab("search"), tone="gold",
                      height=40, expand=True, text_size=12),
        ], spacing=8))

        # Громкость
        vol_slider = ft.Slider(
            min=0, max=100, value=self._volume,
            active_color=t["gold"], inactive_color=hexrgba(t["ash"], 0.20),
            thumb_color=t["gold"], on_change_end=self._on_volume,
        )
        hero_children.append(ft.Row([
            ft.Icon(ft.Icons.VOLUME_UP, size=18, color=t["ash"]),
            ft.Container(content=vol_slider, expand=True),
        ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER))

        out.append(self._card(ft.Column(hero_children, spacing=12), pad=16,
                              gradient=True, border_color=hexrgba(t["gold"], 0.22)))

        # Сохранённые ссылки на музыку
        sources = store.load_sources()
        full = len(sources) >= paths.MAX_SOURCES
        out.append(self._section("Ссылки на музыку"))
        label_input = self._input(
            value=self.source_label, placeholder="напр. Мой фонк-микс",
            on_change=self._on_source_label_change, height=40, text_size=13,
        )
        url_input = self._input(
            value=self.source_url, placeholder="https://...",
            on_change=self._on_source_url_change, height=40, text_size=13,
            keyboard_type=ft.KeyboardType.URL,
        )
        src_children = [
            self._muted("Сохрани ссылку и подпись — потом переключайся между ними. До 15 ссылок.", size=12),
            ft.Row([
                ft.Text("Подпись", size=11, color=t["gold"], no_wrap=True),
                ft.Container(content=label_input, expand=True),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([
                ft.Text("Ссылка", size=11, color=t["gold"], no_wrap=True),
                ft.Container(content=url_input, expand=True),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([
                self._btn("Лимит 15" if full else "Добавить ссылку",
                          self._on_source_add, tone="primary" if not full else "muted",
                          height=38, expand=True, text_size=12),
                ft.Text(f"{len(sources)} / {paths.MAX_SOURCES}", size=11,
                        color=t["ash"], no_wrap=True),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ]
        msg = str(self.src_msg or store.text_read(paths.SRC_MSG, "") or "").strip()
        if msg:
            src_children.append(ft.Text(msg, size=11, color=t["gold"], max_lines=2))
        out.append(self._card(ft.Column(src_children, spacing=8), pad=14,
                              border_color=hexrgba(t["gold"], 0.22)))

        if not sources:
            out.append(self._card(self._muted(
                "Сохранённых ссылок пока нет. Добавь одну — она появится здесь с подписью.", size=12), pad=14))
        else:
            for sc in sources:
                out.append(self._source_card(sc))

        # Очередь
        out.append(self._section(
            "Очередь",
            trailing=self._btn("+ Трек", self._on_add_current, tone="gold",
                               height=28, text_size=10, radius=8),
        ))
        if not has_queue:
            out.append(self._card(ft.Column([
                ft.Text("Очередь пуста", size=14, weight=ft.FontWeight.W_600, color=t["bone"]),
                self._muted("Открой «Поиск», найди треки и тапни по нужному — он включится, а список станет очередью.", size=12),
            ], spacing=5), pad=14))
        else:
            out.append(ft.Row([
                self._muted(f"В очереди {len(items)} трек(ов) • сейчас {idx + 1 if idx >= 0 else '—'}", size=11, max_lines=1),
                ft.Container(expand=True),
                self._btn("С начала", self._on_play_queue, tone="primary",
                          height=28, text_size=10, radius=8),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER))
            for i, item in enumerate(items):
                out.append(self._track_row(item, items, i, st, mode="queue"))

        out.append(self._muted(
            "Плеер внутри приложения (flet_audio). Поиск: Deezer (обычно доступны превью 30с) + прямые ссылки. Если поиск пустой — нажми «Загрузить тестовые треки».",
            size=11, max_lines=4))
        return out

    def _source_card(self, sc):
        t = self._colors()
        sid = str(sc.get("id") or "")
        label = sc.get("label") or "Ссылка"
        count = int(sc.get("count") or 0)
        children = [
            ft.Row([
                ft.Text(label, size=14, weight=ft.FontWeight.W_600, color=t["bone"],
                        max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, expand=True),
                ft.Text(f"{count} трек.", size=11, color=t["gold"], no_wrap=True),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self._muted(sc.get("url") or "", size=11, max_lines=1),
            ft.Row([
                self._btn("Играть", lambda e, s=sid: self._on_source_load(s, True),
                          tone="primary", height=34, expand=True, text_size=11, radius=9),
                self._btn("Скрыть" if self.preview_id == sid else "Песни",
                          lambda e, s=sid: self._toggle_preview(s),
                          tone="plain", height=34, expand=True, text_size=11, radius=9),
                self._btn("Обновить", lambda e, s=sid: self._on_source_refresh(s),
                          tone="plain", height=34, expand=True, text_size=11, radius=9),
                self._btn("✕", lambda e, s=sid: self._on_source_delete(s),
                          tone="danger", width=34, height=34, text_size=12, radius=9),
            ], spacing=7),
        ]
        if self.preview_id == sid:
            preview = list(sc.get("preview") or [])
            preview_controls = []
            for p in preview[:12]:
                title = p.get("title") or "Без названия"
                artist = p.get("artist") or ""
                preview_controls.append(self._muted(
                    title + (f" · {artist}" if artist else ""), size=11, max_lines=1))
            if count > len(preview):
                preview_controls.append(self._muted(
                    f"…и ещё {count - len(preview)}", size=10, max_lines=1))
            if not preview_controls:
                preview_controls.append(self._muted("Превью пока недоступно.", size=11))
            preview_controls.append(self._btn(
                "Взять в плеер", lambda e, s=sid: self._on_source_load(s, False),
                tone="gold", height=32, expand=True, text_size=11, radius=9))
            children.append(ft.Container(
                content=ft.Column(preview_controls, spacing=4),
                padding=ft.Padding(10, 8, 10, 8),
                border_radius=10,
                bgcolor=hexrgba(t["panel2"], 0.65),
                border=ft.Border.all(1, hexrgba(t["gold"], 0.20)),
            ))
        return self._card(ft.Column(children, spacing=8), pad=12,
                          border_color=hexrgba(t["gold"], 0.20))

    # --- вкладка Поиск ---

    def _tab_search(self, st):
        t = self._colors()
        out = []
        search_field = self._input(
            value=self.query,
            placeholder="Трек, исполнитель или ссылка...",
            on_change=self._on_query_change,
            on_submit=self._on_search_submit,
            height=44, expand=True, text_size=13,
        )
        genre_chips = []
        selected_lower = {x.lower() for x in self.selected_genres}
        genres = self._genres()
        for g in genres:
            active = g.lower() in selected_lower
            genre_chips.append(ft.Container(
                content=ft.Text(g, size=11, color=t["gold"] if active else t["bone"],
                                no_wrap=True, max_lines=1),
                padding=ft.Padding.symmetric(horizontal=11, vertical=8),
                border_radius=17,
                border=ft.Border.all(1, hexrgba(t["gold"], 0.55) if active else hexrgba(t["ash"], 0.20)),
                bgcolor=hexrgba(t["blood"], 0.28) if active else hexrgba(t["panel2"], 0.80),
                on_click=lambda e, genre=g.lower(): self._toggle_genre(genre),
            ))
        artist_chips = []
        for a in self._artists():
            active = self.selected_artist.lower() == a.lower()
            artist_chips.append(ft.Container(
                content=ft.Text(a, size=11, color=t["gold"] if active else t["bone"],
                                no_wrap=True, max_lines=1),
                padding=ft.Padding.symmetric(horizontal=11, vertical=8),
                border_radius=17,
                border=ft.Border.all(1, hexrgba(t["gold"], 0.55) if active else hexrgba(t["ash"], 0.20)),
                bgcolor=hexrgba(t["blood"], 0.28) if active else hexrgba(t["panel2"], 0.80),
                on_click=lambda e, artist=a: self._toggle_artist(artist),
            ))

        search_children = [
            self._section("Поиск музыки"),
            ft.Row([
                search_field,
                self._btn("Найти", self._on_search_button, tone="primary",
                          width=78, height=44, text_size=12, bold=True),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([
                self._btn("Вставить ссылку", self._on_paste_search, tone="plain",
                          height=36, expand=True, text_size=11),
                self._btn("Сброс", self._on_reset_search, tone="muted",
                          width=78, height=36, text_size=11),
            ], spacing=8),
            ft.Row([
                self._url_btn("Открыть YouTube", "https://m.youtube.com/"),
                self._url_btn("Открыть YT Music", "https://music.youtube.com/"),
            ], spacing=8),
            self._muted(
                "Можно слушать из обычного браузера: скопируй ссылку на песню или на страницу со списком песен (например muzofond.fm/collections/...) и нажми «Вставить ссылку».",
                size=11, max_lines=3),
        ]
        quick = self._quick_query()
        if quick:
            selected_parts = []
            if self.selected_artist:
                selected_parts.append(self.selected_artist)
            active_genres = [g for g in genres if g.lower() in selected_lower]
            selected_parts.extend(active_genres)
            search_children.append(ft.Row([
                self._muted("Выбрано:", size=11, max_lines=1),
                ft.Text(", ".join(selected_parts), size=11, color=t["gold"], max_lines=1, expand=True),
                ft.Text("сбросить", size=11, color=t["ash"],
                        on_tap=lambda e: self._clear_selection()),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER))

        search_children.append(self._section("Жанры (можно выбрать несколько)"))
        if genre_chips:
            search_children.append(self._flow(genre_chips))
        else:
            search_children.append(self._muted("Добавь любимые жанры во вкладке «Вкусы».", size=11))
        search_children.append(self._section("Исполнители"))
        if artist_chips:
            search_children.append(self._flow(artist_chips))
        else:
            search_children.append(self._muted("Добавь любимых исполнителей во вкладке «Вкусы».", size=11))
        out.append(self._card(ft.Column(search_children, spacing=9), pad=13,
                              border_color=hexrgba(t["gold"], 0.18)))

        # Результаты
        shown = (self.shown_query or self.query or "").strip()
        header_row = ft.Row([
            ft.Text(("РЕЗУЛЬТАТЫ: " + shown) if shown else "РЕЗУЛЬТАТЫ", size=11,
                    weight=ft.FontWeight.W_700, color=t["gold"], no_wrap=True,
                    overflow=ft.TextOverflow.ELLIPSIS, expand=True),
            self._btn("очистить", self._on_clear_results, tone="muted",
                      height=26, text_size=10, radius=8) if self.results else ft.Container(width=0),
        ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        out.append(header_row)

        if self.searching:
            out.append(self._card(ft.Row([
                ft.ProgressBar(width=24, color=t["gold"], bgcolor=hexrgba(t["ash"], 0.18)),
                ft.Text("Ищу музыку…", size=13, color=t["gold"]),
            ], spacing=10), pad=12))
        elif self.search_msg:
            out.append(self._card(self._muted(self.search_msg, size=12), pad=12))

        if not self.results and not self.searching:
            demo_btn = self._btn("Загрузить тестовые треки", self._load_demo_tracks,
                                 tone="gold", height=38, text_size=12)
            out.append(self._card(ft.Column([
                ft.Text("☾", size=28, color=t["gold"], text_align=ft.TextAlign.CENTER),
                ft.Text("Пока ничего не найдено", size=15, weight=ft.FontWeight.W_700,
                        color=t["bone"], text_align=ft.TextAlign.CENTER),
                self._muted(
                    "Нажми на жанр/исполнителя выше или введи запрос и нажми «Найти». Потом тапни по треку, чтобы включить.",
                    size=12, align=ft.TextAlign.CENTER, max_lines=4),
                demo_btn,
            ], spacing=8, horizontal_alignment=ft.CrossAxisAlignment.CENTER), pad=18))
        else:
            for i, item in enumerate(self.results):
                out.append(self._track_row(item, self.results, i, st, mode="result"))

        # Рекомендации
        an = store.analysis()
        top_names = [str(a.get("name") or "") for a in (an.get("topArtists") or [])[:4]]
        suggest_queries = []
        for qv in top_names + genres:
            if qv and qv not in suggest_queries:
                suggest_queries.append(qv)
        can_recommend = int(an.get("total") or 0) > 0
        rec_children = [
            self._section("Для вас"),
            ft.Text("Похоже на то, что слушаете", size=12, color=t["bone"]),
        ]
        if not can_recommend:
            rec_children.append(self._muted(
                "Включи пару треков — здесь появятся подсказки по твоим артистам и жанрам.", size=12))
        elif suggest_queries:
            rec_children.append(self._flow([
                ft.Container(
                    content=ft.Text(qv, size=11, color=t["bone"], no_wrap=True, max_lines=1),
                    padding=ft.Padding.symmetric(horizontal=11, vertical=8),
                    border_radius=17,
                    border=ft.Border.all(1, hexrgba(t["gold"], 0.28)),
                    bgcolor=hexrgba(t["panel2"], 0.80),
                    on_click=lambda e, qq=qv: self._search_text(qq),
                )
                for qv in suggest_queries[:14]
            ]))
        rec_children.append(ft.Row([
            self._btn("Микс по артистам", self._on_smart_mix, tone="primary",
                      height=42, expand=True, text_size=11),
            self._btn("Вам может понравиться", self._on_smart_suggest, tone="primary",
                      height=42, expand=True, text_size=11),
        ], spacing=8))
        rec_children.append(self._muted(
            "Подборки учитывают историю и не включают треки, которые ты уже слушал.", size=11, max_lines=2))
        out.append(self._card(ft.Column(rec_children, spacing=9), pad=14,
                              border_color=hexrgba(t["gold"], 0.20)))
        return out

    # --- вкладка История ---

    def _tab_history(self, st):
        t = self._colors()
        hist = store.load_history()
        out = [self._card(ft.Column([
            ft.Row([
                ft.Text("✦", size=12, color=t["gold"]),
                ft.Text("ИСТОРИЯ ПРОСЛУШИВАНИЯ", size=11, weight=ft.FontWeight.W_700,
                        color=t["gold"], no_wrap=True, expand=True),
                self._btn("очистить", self._on_clear_history, tone="muted",
                          height=28, text_size=10, radius=8) if hist else ft.Container(width=0),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self._muted(
                "Здесь треки, которые ты слушал. Если трек уже сохранён локально — он помечен как «офлайн» и запустится без интернета.",
                size=12, max_lines=4),
        ], spacing=8), pad=14)]
        if not hist:
            out.append(self._empty("☾", "История пока пустая",
                                   "Включи любой трек во вкладке «Поиск» или «Плеер», и он появится здесь."))
        else:
            for i, item in enumerate(hist):
                out.append(self._track_row(item, hist, i, st, mode="history"))
        return out

    # --- вкладка Вкусы ---

    def _tab_prefs(self):
        t = self._colors()
        genres_field = self._input(
            value=self.fav_genres, placeholder="фонк, рок, джаз...",
            on_change=self._on_fav_genres_change, height=44, text_size=13,
        )
        artists_field = self._input(
            value=self.fav_artists, placeholder="Исполнитель 1, Исполнитель 2...",
            on_change=self._on_fav_artists_change, height=44, text_size=13,
        )
        out = [self._card(ft.Column([
            self._section("Предпочтения"),
            self._muted(
                "Укажи любимые жанры и исполнителей. Они появятся как быстрые кнопки на вкладке Поиск.",
                size=12, max_lines=3),
            ft.Text("Любимые жанры (через запятую)", size=11, color=t["bone"]),
            genres_field,
            ft.Text("Любимые исполнители (через запятую)", size=11, color=t["bone"]),
            artists_field,
            ft.Container(height=1, bgcolor=hexrgba(t["gold"], 0.14)),
            ft.Text("Как пользоваться", size=12, color=t["gold"]),
            self._muted(
                "1) Открой «Поиск». 2) Нажми на жанр/исполнителя или введи запрос. 3) Нажми «Найти». 4) Тапни по треку — он начнёт играть.",
                size=12, max_lines=4),
            self._muted("Можно вставить прямую ссылку на аудио/видео в поиск.", size=12, max_lines=2),
            ft.Row([
                self._btn("Сохранить", self._on_save_prefs, tone="primary",
                          height=40, expand=True, text_size=12),
                self._btn("К поиску", lambda e: self.switch_tab("search"), tone="gold",
                          height=40, expand=True, text_size=12),
            ], spacing=8),
        ], spacing=9), pad=14, border_color=hexrgba(t["gold"], 0.20))]
        return out

    # --- вкладка Профиль / Плейлисты / Анализ / Моя музыка ---

    def _profile_display_name(self):
        return (self.profile_name or "").strip() or "Мой профиль"

    def _profile_display_bio(self):
        return (self.profile_bio or "").strip() or "Добавь описание профиля"

    def _tab_profile(self, st, q):
        t = self._colors()
        sub_buttons = []
        for sid, label, mark in PROFILE_SECTIONS:
            on = self.profile_section == sid
            sub_buttons.append(ft.Container(
                content=ft.Row([
                    ft.Text(mark, size=11, color=t["gold"] if on else t["ash"], no_wrap=True),
                    ft.Text(label, size=11, color=t["bone"] if on else t["ash"],
                            no_wrap=True, max_lines=1),
                ], spacing=4, tight=True, alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER),
                height=38,
                padding=ft.Padding.symmetric(horizontal=9, vertical=0),
                alignment=ft.Alignment(0, 0),
                border_radius=10,
                border=ft.Border.all(1, hexrgba(t["gold"], 0.55) if on else hexrgba(t["ash"], 0.18)),
                bgcolor=hexrgba(t["blood"], 0.24) if on else hexrgba(t["panel"], 0.72),
                on_click=lambda e, key=sid: self._select_profile_section(key),
            ))
        out = [ft.Row(sub_buttons, spacing=6, scroll=ft.ScrollMode.AUTO)]
        if self.profile_section == "profile":
            out.extend(self._profile_main(st, q))
        elif self.profile_section == "playlists":
            out.extend(self._profile_playlists(st))
        elif self.profile_section == "analysis":
            out.extend(self._profile_analysis())
        else:
            out.extend(self._profile_music(st))
        return out

    def _profile_main(self, st, q):
        t = self._colors()
        out = []
        genres = self._genres()
        artists = self._artists()
        queue_len = len(q.get("items") or [])
        hero = self._card(ft.Column([
            self._section("Профиль"),
            ft.Row([
                ft.Container(
                    content=ft.Text(self.profile_rune, size=32, color=t["gold"],
                                    text_align=ft.TextAlign.CENTER),
                    width=68, height=68,
                    alignment=ft.Alignment(0, 0),
                    border_radius=22,
                    border=ft.Border.all(1, hexrgba(t["gold"], 0.35)),
                    gradient=ft.RadialGradient(
                        center=ft.Alignment(0.35, 0.30), radius=0.90,
                        colors=[t["glow"], t["panel2"], t["ink"]],
                    ),
                ),
                ft.Column([
                    ft.Text(self._profile_display_name(), size=17, weight=ft.FontWeight.W_700,
                            color=t["bone"], max_lines=1),
                    self._muted(self._profile_display_bio(), size=12, max_lines=2),
                    ft.Text(f"Тема: {self._theme_name()} • Nocturne", size=11,
                            color=hexrgba(t["gold"], 0.9), max_lines=1),
                ], spacing=4, expand=True),
            ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([
                self._metric("Жанры", str(len(genres))),
                self._metric("Исполнители", str(len(artists))),
                self._metric("В очереди", str(queue_len)),
            ], spacing=8),
        ], spacing=12), pad=16, gradient=True, border_color=hexrgba(t["gold"], 0.22))
        out.append(hero)

        rune_picker = []
        for r in PROFILE_RUNES:
            active = r == self.profile_rune
            rune_picker.append(ft.Container(
                content=ft.Text(r, size=19, color=t["gold"] if active else t["bone"],
                                text_align=ft.TextAlign.CENTER),
                width=42, height=42,
                alignment=ft.Alignment(0, 0),
                border_radius=10,
                border=ft.Border.all(1, hexrgba(t["gold"], 0.60) if active else hexrgba(t["ash"], 0.18)),
                bgcolor=hexrgba(t["blood"], 0.28) if active else hexrgba(t["panel2"], 0.70),
                on_click=lambda e, rr=r: self._on_rune_change(rr),
            ))
        out.append(self._card(ft.Column([
            self._section("Оформление профиля"),
            ft.Text("Имя", size=11, color=t["bone"]),
            self._input(value=self.profile_name, placeholder="Как тебя назвать?",
                        on_change=self._on_profile_name_change, height=42, text_size=13),
            ft.Text("Описание", size=11, color=t["bone"]),
            self._input(value=self.profile_bio, placeholder="Коротко о твоём вкусе...",
                        on_change=self._on_profile_bio_change, height=42, text_size=13),
            ft.Text("Символ профиля", size=11, color=t["bone"]),
            self._flow(rune_picker, spacing=8),
        ], spacing=9), pad=14))

        theme_cards = []
        for key in ("gothic", "cathedral", "velvet", "emerald"):
            if key in themes.THEMES:
                theme_cards.append(self._theme_card(key))
        out.append(self._card(ft.Column([
            self._section("Пресеты стиля"),
            self._muted("Выбери пресет — стиль меняется во всём приложении.", size=12, max_lines=2),
        ] + theme_cards, spacing=9), pad=14))

        st_url = str(st.get("url") or "")
        now_title = st.get("title") if st.get("state") != "stopped" and st.get("title") else "Ничего не играет"
        now_artist = (st.get("artist") or "Открой «Поиск» и выбери трек") if st.get("state") != "stopped" else "Выбери трек во вкладке Поиск"
        now_children = [
            self._section("Сейчас"),
            ft.Text(now_title, size=14, weight=ft.FontWeight.W_600, color=t["bone"], max_lines=2),
            self._muted(now_artist, size=12, max_lines=2),
            self._muted(f"Источник: {source_name(st_url)}", size=11, max_lines=1),
            self._muted(f"Адрес: {source_domain(st_url)}", size=11, max_lines=1),
            self._muted(f"Ссылка: {st_url or '—'}", size=11, max_lines=3),
            ft.Row([
                self._btn("Открыть вкусы", lambda e: self.switch_tab("prefs"),
                          tone="gold", height=36, expand=True, text_size=11),
                self._btn("Копировать ссылку", self._on_copy_link,
                          tone="plain", height=36, expand=True, text_size=11),
            ], spacing=8),
        ]
        out.append(self._card(ft.Column(now_children, spacing=8), pad=14))

        fav_children = [
            self._section("Мои вкусы"),
            ft.Text(
                "Жанры: " + (", ".join(genres) if genres else "не выбраны"),
                size=12, color=t["bone"], max_lines=3),
            ft.Text(
                "Исполнители: " + (", ".join(artists) if artists else "не выбраны"),
                size=12, color=t["bone"], max_lines=3),
            self._muted(
                "Импорт из браузера: вставь ссылку на страницу с песнями во вкладке «Поиск» (например muzofond.fm/collections/...) и выбери трек в списке.",
                size=11, max_lines=4),
        ]
        out.append(self._card(ft.Column(fav_children, spacing=8), pad=14))

        # Офлайн-кэш (сохранено из мобильной версии)
        files = []
        try:
            cdir = paths.cache_dir()
            for n in os.listdir(cdir):
                p = os.path.join(cdir, n)
                if os.path.isfile(p) and not n.endswith(".part"):
                    files.append(p)
        except Exception:
            files = []
        try:
            size_mb = sum(os.path.getsize(p) for p in files) / 1048576.0
        except Exception:
            size_mb = 0.0
        out.append(self._card(ft.Column([
            self._section("Офлайн-кэш"),
            ft.Text(f"{len(files)} файлов · {size_mb:.1f} МБ", size=13, color=t["gold"]),
            self._muted("Треки сохраняются в offline_cache/ и играют без интернета.", size=11),
            self._btn("Очистить кэш", self._on_clear_cache, tone="danger",
                      height=36, expand=True, text_size=11),
        ], spacing=8), pad=14))
        out.append(self._muted("Nocturne 2.15 · общее ядро core/ с ПК", size=11))
        return out

    def _theme_card(self, key):
        t = self._colors()
        pal = themes.THEMES.get(key) or themes.THEMES["cathedral"]
        name, mark, desc = THEME_META.get(key, (pal.get("name", key), "✦", pal.get("desc", "")))
        active = key == self._theme_id
        badge = ft.Container(
            content=ft.Text("выбрано", size=9, color=t["gold"], no_wrap=True),
            padding=ft.Padding.symmetric(horizontal=7, vertical=3),
            border_radius=10,
            bgcolor=hexrgba(t["gold"], 0.14),
            border=ft.Border.all(1, hexrgba(t["gold"], 0.25)),
        ) if active else ft.Container(width=0)
        swatches = []
        for col in (pal["ink"], pal["blood"], pal["gold"], pal["bone"]):
            swatches.append(ft.Container(
                width=18, height=10, border_radius=4, bgcolor=col,
                border=ft.Border.all(1, hexrgba(pal["gold"], 0.20)),
            ))
        preview = ft.Container(
            content=ft.Text(mark, size=22, color=pal["gold"], text_align=ft.TextAlign.CENTER),
            width=54, height=54,
            alignment=ft.Alignment(0, 0),
            border_radius=12,
            border=ft.Border.all(1, hexrgba(pal["gold"], 0.50)),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(-1, -1), end=ft.Alignment(1, 1),
                colors=[pal["blood"], pal["panel"], pal["ink"]],
            ),
        )
        return ft.Container(
            content=ft.Row([
                preview,
                ft.Column([
                    ft.Row([
                        ft.Text(name, size=13, weight=ft.FontWeight.W_600,
                                color=t["gold"] if active else t["bone"], max_lines=1),
                        badge,
                    ], spacing=7, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    self._muted(desc, size=11, max_lines=2),
                    ft.Row(swatches, spacing=6),
                ], spacing=3, expand=True),
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding(10, 10, 10, 10),
            border_radius=14,
            border=ft.Border.all(1, hexrgba(t["gold"], 0.65) if active else hexrgba(t["ash"], 0.14)),
            bgcolor=hexrgba(t["blood"], 0.18) if active else hexrgba(t["panel2"], 0.55),
            on_click=lambda e, k=key: self._set_theme(k),
        )

    def _profile_playlists(self, st):
        t = self._colors()
        out = []
        out.append(self._card(ft.Column([
            self._section("Мои плейлисты"),
            self._muted(
                "Добавляй треки кнопкой «+» в поиске или истории. Плейлисты сохраняются и играются офлайн, если трек в кэше.",
                size=12, max_lines=3),
            ft.Row([
                self._input(
                    value=self.new_playlist_name,
                    placeholder="Название нового плейлиста",
                    on_change=self._on_new_playlist_change,
                    height=44, expand=True, text_size=13,
                ),
                self._btn("Создать", self._on_create_playlist, tone="primary",
                          width=90, height=44, text_size=12),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ], spacing=9), pad=14))

        pls = store.load_playlists()
        if not pls:
            out.append(self._empty("☾", "Плейлистов пока нет",
                                   "Введи название выше и нажми «Создать»."))
            return out

        active = self._active_playlist(pls)
        active_id = str(active.get("id") or "") if active else ""
        if active and self.selected_playlist != active_id:
            self.selected_playlist = active_id
            self._persist_ui_state(selectedPlaylist=active_id)
        out.append(self._section("Выбрать плейлист"))
        chips = []
        for p in pls:
            pid = str(p.get("id") or "")
            on = pid == active_id
            chips.append(ft.Container(
                content=ft.Text(f"{p.get('name') or 'Плейлист'} · {len(p.get('items') or [])}",
                                size=11, color=t["gold"] if on else t["bone"],
                                no_wrap=True, max_lines=1),
                padding=ft.Padding.symmetric(horizontal=11, vertical=8),
                border_radius=12,
                border=ft.Border.all(1, hexrgba(t["gold"], 0.55) if on else hexrgba(t["ash"], 0.20)),
                bgcolor=hexrgba(t["blood"], 0.28) if on else hexrgba(t["panel2"], 0.80),
                on_click=lambda e, key=pid: self._select_playlist(key),
            ))
        out.append(self._flow(chips))

        if active:
            items = list(active.get("items") or [])
            pid = active_id
            name = active.get("name") or "Плейлист"
            hero = self._card(ft.Column([
                ft.Row([
                    ft.Text("♱", size=20, color=t["gold"]),
                    ft.Text(name, size=15, weight=ft.FontWeight.W_700, color=t["bone"],
                            max_lines=1, expand=True),
                    ft.Text(f"{len(items)} трек.", size=11, color=t["ash"], no_wrap=True),
                ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row([
                    self._btn("▶ Играть всё", lambda e, p=pid, its=items: self._on_play_playlist(p, its),
                              tone="primary", height=38, expand=True, text_size=12),
                    self._btn("✎", lambda e, p=pid: self._on_rename_playlist(p),
                              tone="plain", width=42, height=38, text_size=14, radius=10),
                    self._btn("✕", lambda e, p=pid: self._on_delete_playlist(p),
                              tone="danger", width=42, height=38, text_size=13, radius=10),
                ], spacing=8),
                self._input(
                    value=self.new_playlist_name,
                    placeholder="Новое название для переименования",
                    on_change=self._on_new_playlist_change,
                    height=40, text_size=13,
                ),
            ], spacing=10), pad=14, gradient=True, border_color=hexrgba(t["gold"], 0.24))
            out.append(hero)

            if not items:
                out.append(self._card(self._muted(
                    "В плейлисте пока пусто. Добавь треки кнопкой «+» во вкладке «Поиск».", size=12), pad=14))
            else:
                out.append(self._section("Треки плейлиста"))
                for i, item in enumerate(items):
                    out.append(self._track_row(
                        item, items, i, st, mode="playlist",
                        on_delete=lambda e, p=pid, ii=i: self._on_remove_playlist_track(p, ii),
                    ))
        return out

    def _profile_analysis(self):
        t = self._colors()
        an = store.analysis()
        out = [self._card(ft.Column([
            self._section("Анализ прослушивания"),
            self._muted("Статистика считается по истории треков, которые ты включал.", size=12, max_lines=2),
            ft.Row([
                self._metric("Треков", str(int(an.get("total") or 0))),
                self._metric("Минут", str(int(an.get("totalSeconds") or 0) // 60)),
                self._metric("Артистов", str(int(an.get("uniqueArtists") or 0))),
            ], spacing=8),
            ft.Row([
                self._metric("За сегодня", str(int(an.get("today") or 0)), value_size=15),
                self._metric("За неделю", str(int(an.get("week") or 0)), value_size=15),
                self._metric("Офлайн", str(int(an.get("cached") or 0)), value_size=15),
            ], spacing=8),
        ], spacing=12), pad=16, gradient=True, border_color=hexrgba(t["gold"], 0.22))]

        top_artists = list(an.get("topArtists") or [])
        artist_children = [self._section("Любимые артисты")]
        if not top_artists:
            artist_children.append(self._muted(
                "Прослушай несколько треков — здесь появится статистика по артистам.", size=12))
        else:
            max_count = max([float(a.get("count") or 0) for a in top_artists] + [1.0])
            for a in top_artists:
                count = int(a.get("count") or 0)
                secs = int(a.get("seconds") or 0)
                artist_children.append(ft.Column([
                    ft.Row([
                        ft.Text(str(a.get("name") or "Неизвестный"), size=12,
                                color=t["bone"], max_lines=1, expand=True),
                        ft.Text(f"{count} трек. · {secs // 60} мин", size=10,
                                color=t["ash"], no_wrap=True),
                    ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                    ft.ProgressBar(
                        value=max(0.0, min(1.0, count / max_count)),
                        color=t["gold"], bgcolor=hexrgba(t["ash"], 0.16),
                        bar_height=5, border_radius=3,
                    ),
                ], spacing=4))
        out.append(self._card(ft.Column(artist_children, spacing=9), pad=14))

        top_sources = list(an.get("topSources") or [])
        if top_sources:
            src_children = [self._section("Источники")]
            for s0 in top_sources:
                src_children.append(ft.Row([
                    ft.Text(str(s0.get("name") or "другое"), size=12,
                            color=t["ash"], max_lines=1, expand=True),
                    ft.Text(str(int(s0.get("count") or 0)), size=12,
                            color=t["gold"], no_wrap=True),
                ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER))
            out.append(self._card(ft.Column(src_children, spacing=8), pad=14))

        out.append(self._card(ft.Column([
            self._section("Умные подборки"),
            self._muted(
                "На основе истории и твоих вкусов Nocturne соберёт плейлисты: микс по артистам и то, что ты ещё не слушал.",
                size=12, max_lines=3),
            ft.Row([
                self._btn("Микс по артистам", self._on_smart_mix, tone="primary",
                          height=42, expand=True, text_size=11),
                self._btn("Вам может понравиться", self._on_smart_suggest, tone="primary",
                          height=42, expand=True, text_size=11),
            ], spacing=8),
            self._btn("Обновить статистику", self._on_refresh_analysis, tone="plain",
                      height=34, expand=True, text_size=11),
        ], spacing=9), pad=14, border_color=hexrgba(t["gold"], 0.16)))
        return out

    def _my_library(self):
        seen = set()
        out = []
        for p in store.load_playlists():
            if str(p.get("id") or "") in ("smart_mix", "smart_suggest"):
                continue
            for item in p.get("items") or []:
                if not isinstance(item, dict) or not item.get("url"):
                    continue
                key = str(item.get("id") or "") or (
                    str(item.get("title") or "") + "|" + str(item.get("artist") or "")
                )
                if key in seen:
                    continue
                seen.add(key)
                out.append(item)
        return out

    def _profile_music(self, st):
        t = self._colors()
        library = self._my_library()
        out = [self._card(ft.Column([
            self._section("Моя музыка"),
            self._muted(
                "Только треки, которые ты сам добавил в плейлисты. Просто прослушанное и авто-подборки здесь не попадают.",
                size=12, max_lines=3),
            ft.Row([
                self._btn("Играть всё", lambda e: self._on_play_library(library),
                          tone="primary", height=36, expand=True, text_size=11),
                self._btn("Обновить", self._on_refresh_analysis, tone="plain",
                          height=36, expand=True, text_size=11),
            ], spacing=8),
            ft.Text(f"{len(library)} трек.", size=11, color=t["gold"], max_lines=1),
        ], spacing=9), pad=14, gradient=True, border_color=hexrgba(t["gold"], 0.20))]

        if not library:
            out.append(self._empty("♫", "Здесь пока пусто",
                                   "Добавь треки в любой плейлист через «+» — они появятся в «Моей музыке»."))
        else:
            for i, item in enumerate(library):
                out.append(self._track_row(item, library, i, st, mode="library"))
        return out

    # --- вкладка Синхронизация ---

    def _tab_sync(self):
        t = self._colors()
        cfg = sync_mod.load_config()
        self.sync_cfg = cfg
        connected = bool(self._sync_client and getattr(self._sync_client, "running", False))
        cfg_url = str(cfg.get("server_url") or "")
        device_name = os.environ.get("NOCTURNE_DEVICE_NAME", "Телефон Nocturne")
        state_text = "Подключено к " + (cfg_url or "ПК") if connected else "Не подключено"
        children = [
            self._section("Синхронизация с ПК"),
            self._muted(
                "Подключи телефон к той же Wi-Fi сети, что и ПК. На ПК открой вкладку «Синхронизация» и введи 6-значный код здесь.",
                size=12, max_lines=4),
            ft.Container(height=1, bgcolor=hexrgba(t["gold"], 0.14)),
            ft.Row([
                ft.Text("●", size=12, color=t["gold"] if connected else t["ash"]),
                ft.Text(state_text, size=12, color=t["gold"] if connected else t["ash"],
                        max_lines=1, expand=True),
            ], spacing=6),
            ft.Text("Адрес ПК (например http://192.168.0.15:8750)", size=11, color=t["bone"]),
            self._input(
                value=self.sync_url_value,
                placeholder="http://192.168.0.15:8750",
                on_change=self._on_sync_url_change,
                height=44, text_size=13, keyboard_type=ft.KeyboardType.URL,
            ),
            ft.Text("Код сопряжения (6 цифр с ПК)", size=11, color=t["bone"]),
            self._input(
                value=self.sync_code_value,
                placeholder="123456",
                on_change=self._on_sync_code_change,
                height=44, text_size=13, keyboard_type=ft.KeyboardType.NUMBER,
                max_length=6,
            ),
            ft.Row([
                self._btn("Сопрячь", self._on_pair, tone="primary",
                          height=46, expand=True, text_size=12),
                self._btn("⟳ Синхр.", self._on_sync_now, tone="plain",
                          height=46, expand=True, text_size=12),
            ], spacing=8),
            self._btn("Найти ПК в сети", self._on_discover, tone="gold",
                      height=44, expand=True, text_size=12),
        ]
        for d in (self.discovered or [])[:6]:
            children.append(self._card(ft.Row([
                ft.Column([
                    ft.Text(str(d.get("device") or "ПК"), size=12, color=t["bone"], max_lines=1),
                    self._muted(str(d.get("url") or ""), size=11, max_lines=1),
                ], spacing=2, expand=True),
                self._btn("Выбрать", lambda e, u=str(d.get("url") or ""): self._pick_server(u),
                          tone="gold", height=34, text_size=11),
            ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER), pad=10))
        if self.sync_msg:
            children.append(ft.Text(self.sync_msg, size=12, color=t["gold"], max_lines=3))
        children.append(self._muted(
            "История, плейлисты, источники и статистика сливаются автоматически каждые 12 с. Очередь остаётся на устройстве.",
            size=11, max_lines=4))
        out = [self._card(ft.Column(children, spacing=9), pad=14, gradient=True,
                          border_color=hexrgba(t["gold"], 0.24))]

        status_lines = [
            self._section("Состояние"),
            ft.Row([
                self._muted("Устройство", size=11),
                ft.Container(expand=True),
                ft.Text(device_name, size=11, color=t["bone"], max_lines=1),
            ], spacing=8),
            ft.Row([
                self._muted("Сервер ПК", size=11),
                ft.Container(expand=True),
                ft.Text(cfg_url or "не задан", size=11, color=t["bone"], max_lines=1),
            ], spacing=8),
            ft.Row([
                self._muted("Клиент", size=11),
                ft.Container(expand=True),
                ft.Text("работает" if connected else "выключен", size=11,
                        color=t["gold"] if connected else t["ash"], max_lines=1),
            ], spacing=8),
        ]
        last_error = getattr(self._sync_client, "last_error", "") if self._sync_client else ""
        if last_error:
            status_lines.append(self._muted("Ошибка: " + str(last_error)[:120], size=11, max_lines=2))
        out.append(self._card(ft.Column(status_lines, spacing=8), pad=14))
        return out

    # --- действия поиска ---

    def _on_query_change(self, e):
        self.query = str(getattr(e.control, "value", "") or "")

    def _handle_search_request(self, q):
        q = (q or "").strip()
        if not q:
            self.toast("Введи запрос или выбери жанр")
            return
        if q.startswith("http://") or q.startswith("https://"):
            self._import_url(q)
        else:
            self._search_text(q)

    def _on_search_submit(self, e):
        val = str(getattr(e.control, "value", "") or "").strip()
        if val:
            self.query = val
        q = (self.query or "").strip() or self._quick_query()
        self._handle_search_request(q)

    def _on_search_button(self, e):
        q = (self.query or "").strip() or self._quick_query()
        self._handle_search_request(q)

    def _search_text(self, text, play=False):
        q = (text or "").strip()
        if not q:
            return
        self.query = q
        self.last_query = q
        self._search_seq += 1
        seq = self._search_seq
        self.searching = True
        self.search_msg = ""
        self.tab = "search"
        self.redraw()

        def worker():
            err = ""
            try:
                got = search_mod.search(q)
            except Exception as exc:
                got = []
                err = str(exc)[:120]
            if seq != self._search_seq:
                return
            self.results = got or []
            self.shown_query = store.text_read(paths.QUERY, q) or q
            self.searching = False
            if err:
                self.search_msg = "Ошибка поиска: " + err
            else:
                self.search_msg = "" if self.results else "Ничего не найдено"
            if play and self.results:
                try:
                    payload = {"items": self.results, "index": 0}
                    player.playqueue(store.b64e(json.dumps(payload, ensure_ascii=False)))
                    self.tab = "player"
                except Exception:
                    pass
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    def _import_url(self, url):
        q = (url or "").strip()
        if not q:
            return
        self.query = q
        self._search_seq += 1
        seq = self._search_seq
        self.searching = True
        self.search_msg = ""
        self.tab = "search"
        self.redraw()

        def worker():
            n = 0
            err = ""
            try:
                n = player.importplay(store.b64e(q))
            except Exception as exc:
                err = str(exc)[:120]
            if seq != self._search_seq:
                return
            self.searching = False
            if n:
                self.tab = "player"
                self.shown_query = store.text_read(paths.QUERY, q) or q
                self.search_msg = ""
            else:
                self.search_msg = ("Не удалось открыть ссылку" + (": " + err if err else ""))
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    async def _on_paste_search(self, e):
        text = ""
        try:
            if self._clipboard is None:
                self._clipboard = ft.Clipboard()
            text = await self._clipboard.get() or ""
        except Exception:
            self.toast("Буфер обмена недоступен — вставь ссылку в поле вручную")
            return
        text = str(text).strip()
        if not text:
            self.toast("Буфер обмена пуст")
            return
        self.query = text
        self._handle_search_request(text)

    def _on_reset_search(self, e):
        self.query = ""
        self.selected_artist = ""
        self.selected_genres = []
        self.redraw()

    def _toggle_genre(self, genre_lower):
        genres = self._genres()
        existing = next((x for x in self.selected_genres if x.lower() == genre_lower), None)
        if existing is not None:
            self.selected_genres = [x for x in self.selected_genres if x.lower() != genre_lower]
        else:
            actual = next((g for g in genres if g.lower() == genre_lower), genre_lower)
            self.selected_genres = list(self.selected_genres) + [actual]
        q = self._quick_query()
        if q:
            self.query = q
            self._search_text(q)
        else:
            self.redraw()

    def _toggle_artist(self, artist):
        if (self.selected_artist or "").lower() == str(artist).lower():
            self.selected_artist = ""
        else:
            self.selected_artist = str(artist)
        q = self._quick_query()
        if q:
            self.query = q
            self._search_text(q)
        else:
            self.redraw()

    def _clear_selection(self):
        self.selected_artist = ""
        self.selected_genres = []
        self.redraw()

    def _on_clear_results(self, e):
        self.results = []
        self.shown_query = ""
        self.search_msg = ""
        try:
            search_mod.save_results([], "")
        except Exception:
            pass
        self.redraw()

    def _load_demo_tracks(self, e):
        self.results = list(DEMO_TRACKS)
        self.shown_query = "Тестовые треки"
        self.last_query = "Тестовые треки"
        self.search_msg = ""
        try:
            store.text_write(paths.QUERY, "Тестовые треки")
            search_mod.save_results(self.results, "Тестовые треки")
        except Exception:
            pass
        self.redraw()

    def _on_smart_mix(self, e):
        self._toast_bg("Собираю микс по артистам…")

        def worker():
            try:
                n = player.smart_mix()
            except Exception as exc:
                self._toast_bg("Ошибка подборки: " + str(exc)[:80])
                return
            if n:
                self.selected_playlist = "smart_mix"
                self.tab = "profile"
                self.profile_section = "playlists"
                self._persist_ui_state(selectedPlaylist="smart_mix", profileSection="playlists")
                self._toast_bg(f"Микс готов: {n} трек.")
            else:
                self._toast_bg("Пока мало истории для микса")
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    def _on_smart_suggest(self, e):
        self._toast_bg("Подбираю музыку по вкусам…")

        def worker():
            try:
                n = player.smart_suggest(self.fav_genres)
            except Exception as exc:
                self._toast_bg("Ошибка подборки: " + str(exc)[:80])
                return
            if n:
                self.selected_playlist = "smart_suggest"
                self.tab = "profile"
                self.profile_section = "playlists"
                self._persist_ui_state(selectedPlaylist="smart_suggest", profileSection="playlists")
                self._toast_bg(f"Подборка готова: {n} трек.")
            else:
                self._toast_bg("Новых треков не найдено")
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    # --- действия плеера ---

    def _on_seek_start(self, e):
        self._seeking = True

    def _slider_value(self, e):
        try:
            return float(getattr(e.control, "value", 0) or 0)
        except Exception:
            return 0.0

    def _on_slider_drag(self, e):
        val = self._slider_value(e)
        if self._live_pos is not None:
            try:
                self._live_pos.value = fmt_time(val)
                self._live_pos.update()
            except Exception:
                pass

    def _on_seek_end(self, e):
        self._seeking = False
        val = self._slider_value(e)
        try:
            player.seek_abs(val)
        except Exception:
            pass
        self.redraw()

    def _seek_rel(self, sec):
        try:
            player.seek_rel(sec)
        except Exception:
            pass
        self.redraw()

    def _seek_abs(self, sec):
        try:
            player.seek_abs(sec)
        except Exception:
            pass
        self.redraw()

    def _on_toggle(self, e):
        if not player.is_running():
            q = player.load_queue()
            items = q.get("items") or []
            if items:
                self._start_play(items, max(0, int(q.get("index", 0))))
            else:
                self.toast("Очередь пуста — выбери трек в поиске")
            return
        try:
            player.toggle()
        except Exception as exc:
            self.toast("Ошибка плеера: " + str(exc)[:80])
        self.redraw()

    def _on_prev(self, e):
        try:
            player.prev_track()
        except Exception:
            pass
        self.redraw()

    def _on_next(self, e):
        try:
            player.next_track()
        except Exception:
            pass
        self.redraw()

    def _on_stop(self, e):
        try:
            player.stop()
        except Exception:
            pass
        self.redraw()

    def _on_play_queue(self, e):
        q = player.load_queue()
        items = q.get("items") or []
        if items:
            self._start_play(items, 0)
        else:
            self.toast("Очередь пуста")

    def _on_add_current(self, e):
        st = player.status()
        state = st.get("state")
        has_track = state in ("playing", "paused") or bool(st.get("url"))
        if not has_track:
            self.toast("Сейчас нет активного трека")
            return
        cur = {
            "id": str(st.get("id") or ""),
            "title": str(st.get("title") or "Без названия"),
            "artist": str(st.get("artist") or ""),
            "url": str(st.get("url") or ""),
            "dur": int(st.get("dur") or 0),
            "thumb": str(st.get("thumb") or ""),
        }
        if not cur["url"] and not cur["title"]:
            self.toast("У трека нет ссылки")
            return
        self._add_to_active_playlist(cur)

    def _on_volume(self, e):
        try:
            self._volume = max(0, min(100, int(self._slider_value(e))))
        except Exception:
            self._volume = 50
        try:
            player.set_volume(self._volume)
        except Exception:
            pass
        try:
            self.backend.set_volume(self._volume)
        except Exception:
            pass
        self._persist_ui_state(volume=self._volume)

    # --- действия сохранённых ссылок ---

    def _on_source_label_change(self, e):
        self.source_label = str(getattr(e.control, "value", "") or "")

    def _on_source_url_change(self, e):
        self.source_url = str(getattr(e.control, "value", "") or "")

    def _on_source_add(self, e):
        sources = store.load_sources()
        if len(sources) >= paths.MAX_SOURCES:
            self.src_msg = "Можно сохранить не больше 15 ссылок"
            self.redraw()
            return
        url = (self.source_url or "").strip()
        label = (self.source_label or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            self.src_msg = "Нужна ссылка http:// или https://"
            self.redraw()
            return
        self.src_msg = "Добавляю ссылку…"
        self.redraw()

        def worker():
            try:
                payload = {"url": url, "label": label}
                res = player.src_add(store.b64e(json.dumps(payload, ensure_ascii=False)))
            except Exception as exc:
                res = {"ok": False, "error": str(exc)[:120]}
            if res.get("ok"):
                self.source_url = ""
                self.source_label = ""
                self.src_msg = (
                    "Сохранено: " + str(res.get("label") or "ссылка")
                    + " — " + str(int(res.get("count") or 0)) + " трек."
                )
            else:
                self.src_msg = str(res.get("error") or "Не удалось добавить ссылку")
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    def _toggle_preview(self, sid):
        self.preview_id = "" if self.preview_id == sid else str(sid)
        self.redraw()

    def _on_source_load(self, sid, autoplay):
        sid = str(sid)
        self.src_msg = "Загружаю ссылку…"
        self.redraw()

        def worker():
            n = 0
            err = ""
            try:
                n = player.src_load(sid)
                if n and autoplay:
                    player.set_pause(False)
            except Exception as exc:
                err = str(exc)[:120]
            if n:
                self.preview_id = ""
                self.src_msg = ""
                self.tab = "player"
            else:
                self.src_msg = "Не удалось прочитать треки по ссылке" + (": " + err if err else "")
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    def _on_source_refresh(self, sid):
        sid = str(sid)
        self.src_msg = "Обновляю ссылку…"
        self.redraw()

        def worker():
            try:
                res = player.src_refresh(sid)
            except Exception as exc:
                res = {"ok": False, "error": str(exc)[:120]}
            if res.get("ok"):
                self.src_msg = store.text_read(paths.SRC_MSG, "") or (
                    "Обновлено: " + str(int(res.get("count") or 0)) + " трек."
                )
            else:
                self.src_msg = str(res.get("error") or "Не удалось обновить ссылку")
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    def _on_source_delete(self, sid):
        sid = str(sid)
        try:
            player.src_del(sid)
        except Exception as exc:
            self.toast("Ошибка удаления: " + str(exc)[:80])
            return
        if self.preview_id == sid:
            self.preview_id = ""
        self.src_msg = "Ссылка удалена."
        self.request_redraw(force=True)

    # --- действия истории, вкусов, профиля и кэша ---

    def _on_clear_history(self, e):
        try:
            store.clear_history()
            player.notify_change()
        except Exception as exc:
            self.toast("Ошибка: " + str(exc)[:80])
            return
        self.toast("История очищена")
        self.request_redraw(force=True)

    def _on_fav_genres_change(self, e):
        self.fav_genres = str(getattr(e.control, "value", "") or "")
        self._persist_ui_state(favGenres=self.fav_genres)

    def _on_fav_artists_change(self, e):
        self.fav_artists = str(getattr(e.control, "value", "") or "")
        self._persist_ui_state(favArtists=self.fav_artists)

    def _on_save_prefs(self, e):
        self._persist_ui_state(favGenres=self.fav_genres, favArtists=self.fav_artists)
        self.toast("Вкусы сохранены")
        self.redraw()

    def _on_profile_name_change(self, e):
        self.profile_name = str(getattr(e.control, "value", "") or "")
        self._persist_ui_state(profileName=self.profile_name)
        self.header_sub_text.value = f"{self._profile_display_name()} • тема: {self._theme_name()}"
        try:
            self.header_sub_text.update()
        except Exception:
            pass

    def _on_profile_bio_change(self, e):
        self.profile_bio = str(getattr(e.control, "value", "") or "")
        self._persist_ui_state(profileBio=self.profile_bio)

    def _on_rune_change(self, rune):
        self.profile_rune = str(rune)
        self._persist_ui_state(rune=self.profile_rune)
        self.redraw()

    def _select_profile_section(self, section):
        self.profile_section = str(section)
        self._persist_ui_state(profileSection=self.profile_section)
        self.redraw()

    async def _on_copy_link(self, e):
        url = str((self._st or {}).get("url") or "").strip()
        if not url:
            self.toast("Сейчас ничего не играет")
            return
        try:
            if self._clipboard is None:
                self._clipboard = ft.Clipboard()
            await self._clipboard.set(url)
            self.toast("Ссылка скопирована")
        except Exception:
            self.toast("Не удалось скопировать ссылку")

    def _on_clear_cache(self, e):
        try:
            cdir = paths.cache_dir()
            for n in os.listdir(cdir):
                p = os.path.join(cdir, n)
                if os.path.isfile(p):
                    os.unlink(p)
            store.save_json(paths.CACHE_MAP, {})
        except Exception as exc:
            self.toast("Ошибка очистки: " + str(exc)[:80])
            return
        self.toast("Кэш очищен")
        self.request_redraw(force=True)

    def _set_theme(self, key):
        if key not in themes.THEMES:
            return
        self._theme_id = key
        self._palette = themes.theme(key)
        self._persist_ui_state(theme=key)
        self.redraw()

    # --- действия плейлистов и анализа ---

    def _on_new_playlist_change(self, e):
        self.new_playlist_name = str(getattr(e.control, "value", "") or "")

    def _on_create_playlist(self, e):
        name = (self.new_playlist_name or "").strip()
        if not name:
            self.toast("Введи название плейлиста")
            return
        try:
            pid = store.pl_create(name)
        except Exception as exc:
            self.toast("Ошибка создания: " + str(exc)[:80])
            return
        self.selected_playlist = str(pid)
        self._persist_ui_state(selectedPlaylist=self.selected_playlist)
        self.new_playlist_name = ""
        self.tab = "profile"
        self.profile_section = "playlists"
        self.toast("Плейлист создан")
        self.redraw()

    def _select_playlist(self, pid):
        self.selected_playlist = str(pid)
        self._persist_ui_state(selectedPlaylist=self.selected_playlist)
        self.tab = "profile"
        self.profile_section = "playlists"
        self.redraw()

    def _on_play_playlist(self, pid, items):
        if not items:
            self.toast("Плейлист пуст")
            return
        self._start_play(list(items), 0)

    def _on_rename_playlist(self, pid):
        name = (self.new_playlist_name or "").strip()
        if not name:
            self.toast("Введи новое название")
            return
        try:
            store.pl_rename(pid, name)
        except Exception as exc:
            self.toast("Ошибка переименования: " + str(exc)[:80])
            return
        self.new_playlist_name = ""
        self.toast("Плейлист переименован")
        self.redraw()

    def _on_delete_playlist(self, pid):
        try:
            store.pl_delete(pid)
        except Exception as exc:
            self.toast("Ошибка удаления: " + str(exc)[:80])
            return
        if self.selected_playlist == str(pid):
            self.selected_playlist = ""
            self._persist_ui_state(selectedPlaylist="")
        self.toast("Плейлист удалён")
        self.redraw()

    def _on_remove_playlist_track(self, pid, index):
        try:
            store.pl_remove(pid, index=index)
        except Exception as exc:
            self.toast("Ошибка: " + str(exc)[:80])
            return
        self.request_redraw(force=True)

    def _on_refresh_analysis(self, e):
        try:
            store.compute_analysis()
        except Exception as exc:
            self.toast("Ошибка анализа: " + str(exc)[:80])
            return
        self.toast("Статистика обновлена")
        self.request_redraw(force=True)

    def _on_play_library(self, library):
        if not library:
            self.toast("В «Моей музыке» пока пусто")
            return
        self._start_play(list(library), 0)

    # --- синхронизация ---

    async def _async_toast(self, text):
        try:
            self.toast(text)
        except Exception:
            pass

    def _toast_bg(self, text):
        try:
            self.page.run_task(self._async_toast, str(text))
        except Exception:
            pass

    def _start_sync_client(self):
        cfg = sync_mod.load_config()
        self.sync_cfg = cfg
        if not (cfg.get("client_enabled") and cfg.get("server_url") and cfg.get("token")):
            return
        if self._sync_client and getattr(self._sync_client, "running", False):
            return
        try:
            client = sync_mod.SyncClient(
                cfg["server_url"], cfg["token"], on_update=self._data_changed)
            client.on_update = self._data_changed
            if client.start():
                self._sync_client = client
        except Exception:
            pass

    def _on_sync_url_change(self, e):
        self.sync_url_value = str(getattr(e.control, "value", "") or "")

    def _on_sync_code_change(self, e):
        self.sync_code_value = str(getattr(e.control, "value", "") or "")[:6]

    def _on_discover(self, e):
        self.sync_msg = "Ищу ПК в сети…"
        self.redraw()

        def worker():
            try:
                found = sync_mod.discover(timeout=2.0)
            except Exception as exc:
                found = []
                self.sync_msg = "Ошибка поиска: " + str(exc)[:100]
            else:
                self.sync_msg = (
                    f"Найдено ПК: {len(found)}" if found
                    else "ПК не найден — введи адрес вручную"
                )
            self.discovered = found or []
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    def _pick_server(self, url):
        self.sync_url_value = str(url or "")
        self.sync_msg = "Выбран " + self.sync_url_value
        self.redraw()

    def _on_pair(self, e):
        url = (self.sync_url_value or "").strip().rstrip("/")
        code = (self.sync_code_value or "").strip()
        if not url or not code:
            self.toast("Введи адрес ПК и код")
            return
        self.sync_msg = "Сопрягаю с ПК…"
        self.redraw()

        def worker():
            try:
                if self._sync_client:
                    try:
                        self._sync_client.stop()
                    except Exception:
                        pass
                client = sync_mod.SyncClient(url)
                res = client.pair(
                    code,
                    device_name=os.environ.get("NOCTURNE_DEVICE_NAME", "Телефон Nocturne"),
                )
                client.on_update = self._data_changed
                client.start()
                self._sync_client = client
                self.sync_cfg = sync_mod.load_config()
                self.sync_code_value = ""
                self.sync_msg = "Сопряжено с " + str(res.get("device") or url) + " ✓"
            except Exception as exc:
                self.sync_msg = "Не удалось сопрячь: " + str(exc)[:100]
            self.request_redraw(force=True)

        self.page.run_thread(worker)

    def _on_sync_now(self, e):
        self.sync_msg = "Синхронизирую…"
        self.redraw()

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
            self.request_redraw(force=True)

        self.page.run_thread(worker)



