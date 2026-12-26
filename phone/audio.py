"""Аудиобэкенд Flet для Android (flet_audio) на базе общего core.player.

Файлы берутся из локального offline_cache/; если трека там ещё нет,
он скачивается в кэш и afterwards воспроизводится с диска.
Статистика, очередь и синхронизация ведутся общим кодом в core/.
"""
import asyncio
import threading

from core import player
from flet_audio import Audio, AudioState, ReleaseMode


class FletAudioBackend(player.AudioBackend):
    name = "flet_audio"

    def __init__(self, page, on_ui_change=None):
        self.page = page
        self._on_ui_change = on_ui_change
        self._active = False
        self._paused = False
        self._pos_ms = 0
        self._dur_ms = 0
        self._load_seq = 0
        self._tasks = set()
        self.audio = Audio(
            release_mode=ReleaseMode.STOP,
            on_state_change=self._handle_state,
            on_position_change=self._handle_position,
            on_duration_change=self._handle_duration,
        )
        try:
            page.register_service(self.audio)
        except Exception:
            try:
                page.services.append(self.audio)
            except Exception:
                pass

    # --- запуск задач Flet из синхронного core.player ---

    def _spawn(self, coro):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            coro.close()
            return
        try:
            task = asyncio.create_task(coro)
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        except RuntimeError:
            coro.close()

    def _ui(self):
        if self._on_ui_change:
            try:
                self._on_ui_change()
            except Exception:
                pass

    # --- интерфейс core.player.AudioBackend ---

    def start(self, track, play_url, paused=False):
        self._load_seq += 1
        seq = self._load_seq
        self._active = True
        self._paused = bool(paused)
        self._pos_ms = 0
        self._dur_ms = int(track.get("dur") or 0) * 1000
        cached = player.find_cached(track)
        if cached:
            self._spawn(self._load(seq, cached, paused))
        else:
            # Скачиваем в offline_cache в фоновом потоке, затем играем локальный файл.
            def prepare():
                resolved = player.resolve_play_url(track)
                got = player.download_to_cache(track, resolved)
                if got:
                    player.update_history_cache(track, got)
                return got or resolved

            self._spawn(self._prepare(seq, prepare, paused))
        return {"backend": "flet_audio", "seq": seq}

    async def _prepare(self, seq, prepare_fn, paused):
        src = await asyncio.to_thread(prepare_fn)
        if seq == self._load_seq:
            await self._load(seq, src, paused)

    async def _load(self, seq, src, paused):
        try:
            if seq != self._load_seq:
                return
            self.audio.src = src
            await self.audio.play()
            if paused:
                await self.audio.pause()
            self._paused = bool(paused)
        except Exception:
            self._active = False
        self._ui()

    def running(self):
        return self._active

    def poll(self):
        return {
            "pos": int(self._pos_ms / 1000),
            "dur": int(self._dur_ms / 1000),
            "paused": self._paused,
            "state": "paused" if self._paused else ("playing" if self._active else "stopped"),
        }

    def stop(self):
        self._load_seq += 1
        self._active = False
        self._paused = False
        self._pos_ms = 0
        self._spawn(self._do_stop())

    async def _do_stop(self):
        try:
            await self.audio.stop()
        except Exception:
            pass
        try:
            await self.audio.release()
        except Exception:
            pass

    def toggle(self):
        self.set_pause(not self._paused)

    def set_pause(self, paused):
        if not self._active:
            return
        self._paused = bool(paused)
        self._spawn(self._do_pause(self._paused))
        self._ui()

    async def _do_pause(self, paused):
        try:
            if paused:
                await self.audio.pause()
            else:
                await self.audio.resume()
        except Exception:
            try:
                await self.audio.play()
            except Exception:
                pass

    def seek_rel(self, sec):
        self.seek_abs(self._pos_ms / 1000.0 + float(sec))

    def seek_abs(self, sec):
        if not self._active:
            return
        ms = max(0, int(float(sec) * 1000))
        self._pos_ms = ms
        self._spawn(self._do_seek(ms))
        self._ui()

    async def _do_seek(self, ms):
        try:
            await self.audio.seek(ms)
        except Exception:
            pass

    def set_volume(self, vol):
        try:
            self.audio.volume = max(0, min(100, int(vol))) / 100.0
            self.audio.update()
        except Exception:
            pass

    # --- события flet_audio ---

    def _handle_state(self, e):
        st = getattr(e, "state", None)
        if st == AudioState.PLAYING:
            self._paused = False
            self._active = True
        elif st == AudioState.PAUSED:
            self._paused = True
        elif st == AudioState.COMPLETED:
            if self._active:
                player.note_ended()
        self._ui()

    def _handle_position(self, e):
        pos = getattr(e, "position", 0) or 0
        if hasattr(pos, "in_milliseconds"):
            pos = pos.in_milliseconds
        try:
            self._pos_ms = int(pos)
        except Exception:
            self._pos_ms = 0
        self._ui()

    def _handle_duration(self, e):
        dur = getattr(e, "duration", 0) or 0
        if hasattr(dur, "in_milliseconds"):
            dur = dur.in_milliseconds
        try:
            self._dur_ms = max(0, int(dur))
        except Exception:
            self._dur_ms = 0
        self._ui()
