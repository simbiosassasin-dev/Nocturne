"""Плеер, очередь, кэш, источники и умные плейлисты (общий для ПК и телефона).

Воспроизведение звука вынесено в абстрактный бэкенд:
  * на ПК используется mpv via IPC (MpvBackend);
  * на Android — flet_audio (подключается из phone/main.py через set_backend()).
Очередь, статус, кэш, история и синхронизация общие для обоих бэкендов.
"""
import base64
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
import html as htmlmod

from . import paths, store, search as search_mod
from . import sync as sync_mod

_SYNC_HOOK = None


def set_sync_hook(fn):
    """Регистрирует функцию, вызываемую после изменений синхронизируемых данных."""
    global _SYNC_HOOK
    _SYNC_HOOK = fn


def notify_change():
    if _SYNC_HOOK:
        try:
            _SYNC_HOOK()
        except Exception:
            pass


# --- Абстракция звукового бэкенда ---

class AudioBackend:
    """Интерфейс движка воспроизведения. Вся логика очереди/истории живёт в core.player."""
    name = "none"

    def start(self, track, play_url, paused=False):
        raise NotImplementedError

    def stop(self):
        pass

    def running(self):
        return False

    def poll(self):
        """Возвращает словарь с ключами pos, dur, paused, state (или {})."""
        return {}

    def toggle(self):
        pass

    def set_pause(self, paused):
        pass

    def seek_rel(self, sec):
        pass

    def seek_abs(self, sec):
        pass

    def set_volume(self, vol):
        pass


class MpvBackend(AudioBackend):
    """Нативный плеер ПК: mpv с UNIX-сокетом IPC."""
    name = "mpv"

    def start(self, track, play_url, paused=False):
        title = track.get("title", "") or play_url
        cmd = [
            "mpv", "--no-video", "--really-quiet", "--no-terminal",
            "--title=" + (title or "Nocturne"),
            "--input-ipc-server=" + paths.SOCK,
            "--ytdl-format=bestaudio/best",
            "--user-agent=Mozilla/5.0",
            "--force-window=no", "--audio-display=no",
            "--cache=yes", "--demuxer-max-bytes=120M",
        ]
        if paused:
            cmd.append("--pause=yes")
        cmd.append(play_url)
        try:
            with open(paths.LOG, "ab") as logf:
                p = subprocess.Popen(cmd, stdout=logf, stderr=logf, start_new_session=True)
        except FileNotFoundError:
            return None
        with open(paths.PIDFILE, "w", encoding="utf-8") as f:
            f.write(str(p.pid))
        return {"pid": p.pid}

    def stop(self):
        stop_player()

    def running(self):
        return _mpv_running()

    def poll(self):
        pos = mpv_get("time-pos", None)
        dur = mpv_get("duration", None)
        paused = mpv_get("pause", None)
        title = mpv_get("media-title", None)
        idle = mpv_get("idle-active", None)
        eof = mpv_get("eof-reached", None)
        d = {}
        if isinstance(pos, (int, float)):
            d["pos"] = int(pos)
        if isinstance(dur, (int, float)) and dur > 0:
            d["dur"] = int(dur)
        if paused is True:
            d["paused"] = True
        elif paused is False:
            d["paused"] = False
        if isinstance(title, str) and title:
            d["title"] = title
        if idle is True or eof is True:
            d["ended"] = True
        # mpv может остаться живым после EOF, но IPC-сокет перестаёт отвечать
        # (Connection refused) — это реальный EOF-кейс в живом плеере.
        # Сам по себе "IPC мёртв" неоднозначен, поэтому отдаём отдельный сигнал;
        # окончательное решение принимает status() с учётом позиции/времени трека.
        if not any(k in d for k in ("pos", "dur", "paused", "title", "ended")) and self.running():
            d["ipc_dead"] = True
        return d

    def toggle(self):
        if not self.running():
            return
        mpv_send(["cycle", "pause"])
        time.sleep(0.05)
        paused = mpv_get("pause", None)
        if isinstance(paused, bool):
            self.set_pause(paused)

    def set_pause(self, paused):
        if self.running():
            mpv_send(["set_property", "pause", bool(paused)])

    def seek_rel(self, sec):
        if self.running():
            mpv_send(["seek", float(sec), "relative", "exact"])

    def seek_abs(self, sec):
        if self.running():
            mpv_send(["seek", float(sec), "absolute", "exact"])

    def set_volume(self, vol):
        if self.running():
            mpv_send(["set_property", "volume", max(0, min(100, int(vol)))])


_BACKEND = MpvBackend()
_END_GUARD = 0.0


def set_backend(backend):
    """Подменяет движок звука (например, на flet_audio в Android-приложении)."""
    global _BACKEND
    _BACKEND = backend or MpvBackend()
    return _BACKEND


def get_backend():
    return _BACKEND


def note_ended():
    """Вызывается бэкендом по завершении трека; безопасно от双击 и ручной остановки."""
    global _END_GUARD
    now = time.time()
    if now - _END_GUARD < 1.5:
        return False
    _END_GUARD = now
    next_track()
    return True


# --- Очередь и статус ---

def load_queue():
    d = store.load_json(paths.QUEUE, {"index": -1, "items": []})
    if isinstance(d, dict) and isinstance(d.get("items"), list):
        return d
    return {"index": -1, "items": []}


def save_queue(q):
    store.save_json(paths.QUEUE, q)


def write_status(d):
    store.save_json(paths.STATUS, d)
    try:
        store.save_json(os.path.join(paths.LEGACY_TMP, "omusic-status.json"), d)
    except Exception:
        pass


def read_status():
    d = store.load_json(paths.STATUS, {
        "state": "stopped", "title": "", "artist": "", "url": "", "id": "",
        "thumb": "", "dur": 0, "pos": 0, "queueIndex": -1, "queueLen": 0,
    })
    return d if isinstance(d, dict) else {"state": "stopped"}


def _mpv_running():
    try:
        pid = int(open(paths.PIDFILE, encoding="utf-8").read().strip())
        os.kill(pid, 0)
        return pid
    except Exception:
        return 0


def is_running():
    """Истина (pid/1), если активный бэкенд сейчас воспроизводит/держит трек."""
    try:
        return _BACKEND.running() or 0
    except Exception:
        return 0


# --- IPC mpv ---

def mpv_send(cmd, req_id=None, timeout=0.5):
    if not os.path.exists(paths.SOCK):
        return None
    s = None
    try:
        s = socket_socket()
        s.settimeout(timeout)
        s.connect(paths.SOCK)
        payload = {"command": cmd}
        if req_id is not None:
            payload["request_id"] = req_id
        s.sendall((json.dumps(payload) + "\n").encode())
        if req_id is None:
            return True
        buf = b""
        end = time.time() + timeout
        while time.time() < end:
            try:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line.decode("utf-8", "ignore"))
                    except Exception:
                        continue
                    if d.get("request_id") == req_id:
                        return d
            except TimeoutError:
                break
        return None
    except Exception:
        return None
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


def socket_socket():
    import socket
    return socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)


def mpv_get(prop, default=None):
    rid = abs(hash(("get", prop, time.time()))) % 100000 + 1
    d = mpv_send(["get_property", prop], req_id=rid)
    if isinstance(d, dict) and d.get("error") == "success":
        return d.get("data", default)
    return default


def stop_player():
    pid = is_running()
    if pid:
        mpv_send(["quit"])
        for _ in range(15):
            if not is_running():
                break
            time.sleep(0.1)
        pid = is_running()
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:
                pass
            for _ in range(10):
                if not is_running():
                    break
                time.sleep(0.1)
        pid = is_running()
        if pid:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
    for path in (paths.PIDFILE, paths.SOCK):
        try:
            os.unlink(path)
        except Exception:
            pass


def stop():
    _BACKEND.stop()
    st = read_status()
    st["state"] = "stopped"
    st["pos"] = 0
    write_status(st)


# --- Кэш ---

def safe_name(s):
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", s)[:80].strip("_") or "track"


def cache_path_for(track):
    key = store.track_key(track)
    ext = ".mp3"
    m = re.search(r"\.(mp3|m4a|ogg|wav|webm)(?:\?|$)", str(track.get("url") or ""), re.I)
    if m:
        ext = "." + m.group(1).lower()
    return os.path.join(paths.cache_dir(), safe_name(key) + ext)


def load_cache_map():
    d = store.load_json(paths.CACHE_MAP, {})
    return d if isinstance(d, dict) else {}


def find_cached(track):
    m = load_cache_map()
    key = store.track_key(track)
    p = m.get(key)
    if p and os.path.exists(p) and os.path.getsize(p) > 1024:
        return p
    p = cache_path_for(track)
    if os.path.exists(p) and os.path.getsize(p) > 1024:
        m[key] = p
        store.save_json(paths.CACHE_MAP, m)
        return p
    try:
        for name in os.listdir(paths.cache_dir()):
            if name.startswith(safe_name(key) + ".") and os.path.getsize(os.path.join(paths.cache_dir(), name)) > 1024:
                p = os.path.join(paths.cache_dir(), name)
                m[key] = p
                store.save_json(paths.CACHE_MAP, m)
                return p
    except Exception:
        pass
    return None


def resolve_play_url(track):
    url = track.get("url", "") or ""
    if "muzofond.fm/track/" in url:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                html_text = r.read().decode("utf-8", "ignore")
            m = re.search(r'data-url="([^"]+)"', html_text)
            if m:
                stream = m.group(1)
                if not track.get("title") or track.get("title") == url:
                    mt = re.search(r'data-title="([^"]*)"', html_text)
                    if mt:
                        track["title"] = htmlmod.unescape(mt.group(1))
                if not track.get("artist"):
                    ma = re.search(r'data-artist="([^"]*)"', html_text)
                    if ma:
                        track["artist"] = htmlmod.unescape(ma.group(1))
                if not track.get("dur"):
                    md = re.search(r'"duration"\s*:\s*"([^"]+)"', html_text)
                    if md:
                        track["dur"] = search_mod.parse_duration_iso(md.group(1))
                track["resolved_url"] = stream
                return stream
        except Exception:
            pass
    return url


def download_to_cache(track, source_url):
    key = store.track_key(track)
    dest = cache_path_for(track)
    part = dest + ".part"
    try:
        if os.path.exists(dest) and os.path.getsize(dest) > 1024:
            return dest
        if re.search(r"^https?://", source_url) and re.search(
                r"(\.mp3|\.m4a|\.ogg|\.wav|dzcdn\.net|soundhelix\.com|muzofond\.fm)", source_url, re.I):
            req = urllib.request.Request(source_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
                total = 0
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    total += len(chunk)
                    if total > 25 * 1024 * 1024:
                        break
            if os.path.exists(part) and os.path.getsize(part) > 1024:
                os.replace(part, dest)
                m = load_cache_map()
                m[key] = dest
                store.save_json(paths.CACHE_MAP, m)
                return dest
            try:
                os.unlink(part)
            except Exception:
                pass
        cmd = ["yt-dlp", "-f", "bestaudio/best", "-o", dest + ".%(ext)s",
               "--no-playlist", "--no-warnings", source_url]
        subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        prefix = os.path.basename(dest)
        cand = [os.path.join(paths.cache_dir(), n) for n in os.listdir(paths.cache_dir())
                if n.startswith(prefix) and not n.endswith(".part")]
        if cand:
            cand.sort(key=lambda p: os.path.getsize(p) if os.path.exists(p) else 0, reverse=True)
            got = cand[0]
            if os.path.getsize(got) > 1024:
                if got != dest:
                    ext = os.path.splitext(got)[1] or ".mp3"
                    final = os.path.splitext(dest)[0] + ext
                    try:
                        if os.path.exists(final) and final != got:
                            os.unlink(final)
                        os.replace(got, final)
                        got = final
                    except Exception:
                        pass
                m = load_cache_map()
                m[key] = got
                store.save_json(paths.CACHE_MAP, m)
                return got
    except Exception:
        try:
            os.unlink(part)
        except Exception:
            pass
    return None


def spawn_cache(track, source_url):
    try:
        payload = json.dumps({"track": track, "source_url": source_url}, ensure_ascii=False)
        b = store.b64e(payload)
        subprocess.Popen([sys.executable, "-m", "core.cli", "cachebg", b],
                         cwd=os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass


def update_history_cache(track, path):
    items = store.load_history()
    key = store.track_key(track)
    changed = False
    for it in items:
        if store.track_key(it) == key:
            it["cached"] = True
            it["cache_path"] = path
            changed = True
    if changed:
        store.save_history(items)


# --- Воспроизведение ---

def play_track(track, queue=None, index=None, paused=False):
    try:
        _BACKEND.stop()
    except Exception:
        pass
    cached = find_cached(track)
    source_url = resolve_play_url(track)
    play_url = cached or source_url
    title = track.get("title", "") or play_url
    artist = track.get("artist", "")
    vid = track.get("id", "")
    thumb = track.get("thumb", "")
    dur = int(track.get("dur") or 0)
    if not play_url:
        return False
    try:
        info = _BACKEND.start(track, play_url, paused=paused)
    except Exception:
        info = None
    if info is False or info is None and _BACKEND.name == "mpv":
        return False
    info = info or {}
    q = queue if queue is not None else load_queue()
    qi = index if index is not None else q.get("index", -1)
    st = {
        "state": "paused" if paused else "playing",
        "title": title, "artist": artist,
        "url": track.get("url") or play_url,
        "play_url": play_url,
        "id": vid or store.track_key(track),
        "thumb": thumb, "dur": dur, "pos": 0, "pid": info.get("pid", 0),
        "queueIndex": qi, "queueLen": len(q.get("items", [])),
        "cached": bool(cached), "ts": int(time.time()),
    }
    write_status(st)
    store.add_history({**track, "cached": bool(cached), "cache_path": cached or ""})
    notify_change()
    if not cached and source_url:
        spawn_cache(track, source_url)
    return True


def playjson(b):
    raw = store.b64d(b)
    try:
        d = json.loads(raw)
    except Exception:
        d = {"url": raw.strip(), "title": raw.strip(), "artist": "", "id": "", "thumb": "", "dur": 0}
    q = {"index": 0, "items": [d]}
    save_queue(q)
    return play_track(d, q, 0)


def playqueue(b):
    try:
        d = json.loads(store.b64d(b))
    except Exception:
        return False
    items = d.get("items") or []
    if not items:
        return False
    index = max(0, min(int(d.get("index") or 0), len(items) - 1))
    q = {"index": index, "items": items}
    save_queue(q)
    return play_track(items[index], q, index)


def playindex(n):
    q = load_queue()
    items = q.get("items") or []
    if not items:
        return False
    n = max(0, min(int(n), len(items) - 1))
    q["index"] = n
    save_queue(q)
    return play_track(items[n], q, n)


def next_track():
    q = load_queue()
    items = q.get("items") or []
    i = int(q.get("index", -1))
    if not items:
        return
    if i < len(items) - 1:
        playindex(i + 1)
    else:
        st = read_status()
        st["state"] = "stopped"
        write_status(st)
        stop_player()


def prev_track():
    q = load_queue()
    if not q.get("items"):
        return
    playindex(max(0, int(q.get("index", -1)) - 1))


def toggle():
    if not is_running():
        st = read_status()
        st["state"] = "stopped"
        write_status(st)
        return
    st = read_status()
    if _BACKEND.name == "mpv":
        _BACKEND.toggle()
        time.sleep(0.05)
        polled = _BACKEND.poll()
        paused = polled.get("paused")
    else:
        paused = st.get("state") == "playing"
        _BACKEND.set_pause(paused)
    st = read_status()
    if isinstance(paused, bool):
        st["state"] = "paused" if paused else "playing"
    else:
        st["state"] = "paused" if st.get("state") == "playing" else "playing"
    write_status(st)


def set_pause(paused):
    if is_running():
        _BACKEND.set_pause(bool(paused))
    st = read_status()
    st["state"] = "paused" if paused else "playing"
    write_status(st)


def seek_rel(sec):
    if not is_running():
        return
    try:
        sec = float(sec)
    except Exception:
        return
    _BACKEND.seek_rel(sec)
    time.sleep(0.05)
    pos = _BACKEND.poll().get("pos")
    st = read_status()
    if isinstance(pos, (int, float)):
        st["pos"] = int(pos)
    write_status(st)


def seek_abs(sec):
    if not is_running():
        return
    try:
        sec = float(sec)
    except Exception:
        return
    _BACKEND.seek_abs(sec)
    time.sleep(0.05)
    pos = _BACKEND.poll().get("pos")
    st = read_status()
    if isinstance(pos, (int, float)):
        st["pos"] = int(pos)
    write_status(st)


def set_volume(vol):
    vol = max(0, min(100, int(vol)))
    if is_running():
        _BACKEND.set_volume(vol)
    store.save_prefs({"volume": vol})


def status():
    running = is_running()
    st = read_status()
    q = load_queue()
    st["queueLen"] = len(q.get("items") or [])
    st["queueIndex"] = q.get("index", -1)
    if running:
        polled = _BACKEND.poll() or {}
        if isinstance(polled.get("pos"), (int, float)):
            st["pos"] = int(polled["pos"])
        if isinstance(polled.get("dur"), (int, float)) and polled["dur"] > 0:
            st["dur"] = int(polled["dur"])
        if polled.get("paused") is True:
            st["state"] = "paused"
        elif polled.get("paused") is False:
            st["state"] = "playing"
        if isinstance(polled.get("title"), str) and polled["title"] and not st.get("title"):
            st["title"] = polled["title"]
        # Реальный EOF у mpv: процесс ещё жив, но IPC уже не отвечает /
        # mpv ушёл в idle/eof. Помечаем как stopped, чтобы desktop.tick()
        # переключил очередь так же, как на телефоне.
        ended = bool(polled.get("ended"))
        if polled.get("ipc_dead") and st.get("state") == "playing":
            dur = int(st.get("dur") or 0)
            pos = int(st.get("pos") or 0)
            started = float(st.get("ts") or 0)
            near_end = dur > 0 and pos >= max(0, dur - 3)
            played_long_enough = dur > 0 and started > 0 and (time.time() - started) >= max(1, dur - 3)
            if near_end or played_long_enough:
                ended = True
        if ended and st.get("state") in ("playing", "paused"):
            st["state"] = "stopped"
            st["pos"] = st.get("dur") or st.get("pos") or 0
            try:
                _BACKEND.stop()
            except Exception:
                pass
            write_status(st)
            # Автопереход на уровне плеера: реальный mpv может "зависнуть" в EOF,
            # а desktop.tick() не должен быть единственной точкой переключения.
            try:
                if note_ended():
                    return read_status()
            except Exception:
                pass
            return st
    else:
        if st.get("state") in ("playing", "paused"):
            st["state"] = "stopped"
            st["pos"] = 0
    try:
        st["cached"] = bool(find_cached({"id": st.get("id", ""), "url": st.get("url", "")}))
    except Exception:
        pass
    write_status(st)
    return st


def importplay(b):
    q = store.b64d(b).strip()
    if not q:
        return 0
    items = search_mod.search(q)
    if not items:
        return 0
    store.text_write(paths.QUERY, q)
    queue = {"index": 0, "items": items}
    save_queue(queue)
    play_track(items[0], queue, 0, paused=True)
    return len(items)


def cachebg(b):
    try:
        d = json.loads(store.b64d(b))
    except Exception:
        return
    track = d.get("track") or {}
    source_url = d.get("source_url") or track.get("url") or ""
    if "muzofond.fm/track/" in source_url:
        source_url = resolve_play_url(track)
    p = download_to_cache(track, source_url)
    if p:
        update_history_cache(track, p)


# --- Источники ---

def source_label(url, label=""):
    label = str(label or "").strip()
    if label:
        return label[:80]
    try:
        return url.split("/")[2] or "ссылка"
    except Exception:
        return "ссылка"


def write_src_msg(text):
    try:
        store.text_write(paths.SRC_MSG, text)
    except Exception:
        pass


def src_add(b):
    try:
        d = json.loads(store.b64d(b))
    except Exception:
        d = {}
    url = str(d.get("url") or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        write_src_msg("Нужна ссылка http:// или https://")
        return {"ok": False, "error": "Нужна ссылка http:// или https://"}
    sources = store.load_sources()
    if len(sources) >= paths.MAX_SOURCES:
        write_src_msg("Можно сохранить не больше 15 ссылок")
        return {"ok": False, "error": "Можно сохранить не больше 15 ссылок"}
    items = search_mod.resolve_url_mode(url)
    if not items:
        write_src_msg("Не удалось прочитать треки по этой ссылке")
        return {"ok": False, "error": "Не удалось прочитать треки по этой ссылке"}
    items = items[:200]
    sid = hashlib.sha1(url.encode("utf-8", "ignore")).hexdigest()[:12]
    preview = [{"title": str(t.get("title") or ""), "artist": str(t.get("artist") or "")}
               for t in items[:12] if isinstance(t, dict)]
    entry = {
        "id": sid, "url": url, "label": source_label(url, d.get("label")),
        "count": len(items), "preview": preview, "items": items,
        "ts": int(time.time()), "updated": int(time.time()),
    }
    sources.insert(0, entry)
    store.save_sources(sources[:paths.MAX_SOURCES])
    write_src_msg("Сохранено: " + entry["label"] + " — " + str(len(items)) + " трек.")
    notify_change()
    return {"ok": True, "id": sid, "count": len(items), "label": entry["label"]}


def src_del(sid):
    sid = str(sid or "")
    removed = [x for x in store.load_sources() if str(x.get("id")) == sid]
    d = store.load_deleted()
    for x in removed:
        d["sources"].append(x["id"])
    store.save_deleted(d)
    store.save_sources([x for x in store.load_sources() if str(x.get("id")) != sid])
    notify_change()
    return {"ok": True}


def src_find(sid):
    for x in store.load_sources():
        if str(x.get("id")) == str(sid):
            return x
    return None


def src_load(sid):
    e = src_find(sid)
    if not e:
        return 0
    items = e.get("items")
    if not isinstance(items, list) or not items:
        items = search_mod.resolve_url_mode(str(e.get("url") or ""))[:200]
        e["items"] = items
        e["count"] = len(items)
        e["updated"] = int(time.time())
        sources = [x for x in store.load_sources() if str(x.get("id")) != str(sid)]
        sources.insert(0, e)
        store.save_sources(sources)
        notify_change()
    if not items:
        return 0
    store.save_json(paths.RESULTS, items)
    store.text_write(paths.QUERY, str(e.get("label") or e.get("url") or ""))
    queue = {"index": 0, "items": items}
    save_queue(queue)
    play_track(items[0], queue, 0, paused=True)
    return len(items)


def src_refresh(sid):
    e = src_find(sid)
    if not e:
        return {"ok": False, "error": "Ссылка не найдена"}
    items = search_mod.resolve_url_mode(str(e.get("url") or ""))[:200]
    if not items:
        write_src_msg("Не удалось обновить треки")
        return {"ok": False, "error": "Не удалось обновить треки"}
    e["items"] = items
    e["count"] = len(items)
    e["preview"] = [{"title": str(t.get("title") or ""), "artist": str(t.get("artist") or "")}
                    for t in items[:12] if isinstance(t, dict)]
    e["ts"] = e["updated"] = int(time.time())
    sources = [x for x in store.load_sources() if str(x.get("id")) != str(sid)]
    sources.insert(0, e)
    store.save_sources(sources)
    write_src_msg("Обновлено: " + str(len(items)) + " трек.")
    notify_change()
    return {"ok": True, "count": len(items)}


# --- Умные плейлисты ---

def smart_mix():
    by = {}
    for it in store.load_history():
        a = str(it.get("artist") or "").strip() or "Неизвестный"
        by.setdefault(a, []).append(it)
    artists = sorted(by.keys(), key=lambda a: (-len(by[a]), a.lower()))[:12]
    queue = [by[a][rnd] for rnd in range(2) for a in artists if rnd < len(by[a])]
    if not queue:
        return 0
    n = store.upsert_smart_playlist("smart_mix", "Микс по артистам", queue)
    notify_change()
    return n


def smart_suggest(genres=""):
    data = store.compute_analysis()
    artists = [a["name"] for a in data.get("topArtists", [])[:3]]
    glist = [g.strip() for g in (genres or "").split(",") if g.strip()][:2]
    queries = []
    for q in artists + glist:
        if q and q not in queries:
            queries.append(q)
    seen = {(str(t.get("title") or "").strip().lower(), str(t.get("artist") or "").strip().lower())
            for t in store.load_history()}
    found = []
    for q in queries:
        try:
            got = search_mod.search(q)
        except Exception:
            got = []
        for t in got:
            sig = (str(t.get("title") or "").strip().lower(), str(t.get("artist") or "").strip().lower())
            if sig in seen or not t.get("url"):
                continue
            seen.add(sig)
            found.append(t)
            if len(found) >= 24:
                break
        if len(found) >= 24:
            break
    n = store.upsert_smart_playlist("smart_suggest", "Вам может понравиться", found)
    store.save_json(paths.SMART, {"count": n, "queries": queries, "updated": int(time.time())})
    notify_change()
    return n
