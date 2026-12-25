"""Хранилище данных Nocturne: история, плейлисты, источники, настройки, статистика.

Все записи имеют uid / updated / device для безопасного объединения
между ПК и телефоном. Статистика всегда пересчитывается из истории,
поэтому после синхронизации она совпадает на обоих устройствах.
"""
import copy
import hashlib
import json
import os
import socket
import time
import uuid

from . import paths

DEVICE_ID = os.environ.get("NOCTURNE_DEVICE") or socket.gethostname() or "device"
DEVICE_NAME = os.environ.get("NOCTURNE_DEVICE_NAME") or socket.gethostname() or "Устройство"


def b64d(b):
    import base64
    try:
        pad = "=" * (-len(b) % 4)
        try:
            return base64.urlsafe_b64decode(b + pad).decode("utf-8", "ignore")
        except Exception:
            return base64.b64decode(b + pad).decode("utf-8", "ignore")
    except Exception:
        return ""


def b64e(text):
    import base64
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode().rstrip("=")


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return copy.deepcopy(default)


def save_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        pass
    tmp = path + ".tmp." + str(os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def text_write(path, text):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        pass
    tmp = path + ".tmp." + str(os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(str(text or ""))
    os.replace(tmp, path)


def text_read(path, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return default


def track_key(track):
    tid = str((track or {}).get("id") or "").strip()
    if tid:
        return tid
    url = str((track or {}).get("url") or "").strip()
    if url:
        return hashlib.sha1(url.encode("utf-8", "ignore")).hexdigest()[:16]
    return "t_" + uuid.uuid4().hex[:12]


def _stable_uid(*parts):
    raw = "|".join(str(x or "") for x in parts)
    return hashlib.sha1(raw.encode("utf-8", "ignore")).hexdigest()[:20]


def norm_track(t):
    if not isinstance(t, dict):
        return {}
    key = track_key(t)
    return {
        "uid": str(t.get("uid") or _stable_uid("track", key, t.get("title"), t.get("artist"))),
        "id": str(t.get("id") or key),
        "title": str(t.get("title") or "Без названия"),
        "artist": str(t.get("artist") or ""),
        "url": str(t.get("url") or ""),
        "source": str(t.get("source") or ""),
        "page": str(t.get("page") or ""),
        "dur": int(t.get("dur") or 0),
        "thumb": str(t.get("thumb") or ""),
    }


def norm_history_item(it):
    if not isinstance(it, dict):
        return None
    key = track_key(it)
    ts = it.get("ts") or 0
    try:
        ts = int(ts)
    except Exception:
        ts = 0
    return {
        "uid": str(it.get("uid") or _stable_uid("hist", key, ts, it.get("title"))),
        "id": str(it.get("id") or key),
        "title": str(it.get("title") or "Без названия"),
        "artist": str(it.get("artist") or ""),
        "url": str(it.get("url") or ""),
        "source": str(it.get("source") or ""),
        "page": str(it.get("page") or ""),
        "dur": int(it.get("dur") or 0),
        "thumb": str(it.get("thumb") or ""),
        "ts": ts,
        "cached": bool(it.get("cached")),
        "cache_path": str(it.get("cache_path") or ""),
        "device": str(it.get("device") or DEVICE_ID),
        "updated": int(it.get("updated") or ts or int(time.time())),
    }


# --- История ---

def load_history():
    items = load_json(paths.HISTORY, None)
    if not isinstance(items, list):
        items = []
    out = []
    seen = set()
    for it in items:
        n = norm_history_item(it)
        if n and n["uid"] not in seen:
            seen.add(n["uid"])
            out.append(n)
    return out


def save_history(items):
    save_json(paths.HISTORY, items)
    # совместимость для телефона: дублируем в /tmp, если OWL ещё читает оттуда
    try:
        save_json(os.path.join(paths.LEGACY_TMP, "omusic-history.json"), items)
    except Exception:
        pass
    compute_analysis()


def add_history(track):
    items = load_history()
    key = track_key(track)
    now = int(time.time())
    entry = norm_history_item({
        **track,
        "ts": now,
        "updated": now,
        "device": DEVICE_ID,
        "cached": bool(track.get("cached")),
        "cache_path": str(track.get("cache_path") or ""),
    })
    out = [entry] + [it for it in items if it["id"] != key and _stable_uid("hist", key, it["ts"], it["title"]) != entry["uid"]]
    save_history(out[:paths.MAX_HISTORY])
    return entry


def clear_history():
    deleted = load_deleted()
    for it in load_history():
        deleted["history"].append(it["uid"])
    save_deleted(deleted)
    save_history([])


def del_history_item(key):
    items = load_history()
    kept = []
    for it in items:
        if str(it.get("id")) == key or it["uid"] == key or track_key(it) == key:
            load_deleted()["history"].append(it["uid"])
            continue
        kept.append(it)
    save_history(kept)


def compute_analysis():
    items = load_history()
    now = time.time()
    total = 0
    secs = 0
    today = 0
    week = 0
    cached_count = 0
    ac, asc, sc = {}, {}, {}
    for it in items:
        total += 1
        d = int(it.get("dur") or 0)
        secs += d
        ts = float(it.get("ts") or 0)
        if ts >= now - 86400:
            today += 1
        if ts >= now - 7 * 86400:
            week += 1
        if it.get("cached"):
            cached_count += 1
        a = str(it.get("artist") or "").strip() or "Неизвестный"
        ac[a] = ac.get(a, 0) + 1
        asc[a] = asc.get(a, 0) + d
        src = str(it.get("source") or "").strip() or "другое"
        sc[src] = sc.get(src, 0) + 1
    top = sorted(ac.items(), key=lambda x: (-x[1], x[0].lower()))[:10]
    data = {
        "total": total,
        "uniqueArtists": len(ac),
        "totalSeconds": secs,
        "today": today,
        "week": week,
        "cached": cached_count,
        "topArtists": [{"name": a, "count": c, "seconds": asc.get(a, 0)} for a, c in top],
        "topSources": [{"name": k, "count": v} for k, v in sorted(sc.items(), key=lambda x: -x[1])[:6]],
        "updated": int(now),
    }
    save_json(paths.ANALYSIS, data)
    try:
        save_json(os.path.join(paths.LEGACY_TMP, "omusic-analysis.json"), data)
    except Exception:
        pass
    return data


def analysis():
    return compute_analysis()


# --- Плейлисты ---

def load_playlists():
    items = load_json(paths.PLAYLISTS, None)
    if not isinstance(items, list):
        items = []
    out = []
    for p in items:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "")
        if not pid:
            continue
        its = [norm_track(t) for t in (p.get("items") or []) if isinstance(t, dict)]
        out.append({
            "uid": str(p.get("uid") or _stable_uid("pl", pid)),
            "id": pid,
            "name": str(p.get("name") or "Плейлист"),
            "items": its,
            "updated": int(p.get("updated") or 0),
            "deletedItems": list(p.get("deletedItems") or []),
            "isSmart": bool(p.get("isSmart")),
        })
    return out


def save_playlists(items):
    save_json(paths.PLAYLISTS, items)
    try:
        save_json(os.path.join(paths.LEGACY_TMP, "omusic-playlists.json"), items)
    except Exception:
        pass


def pl_create(name):
    pls = load_playlists()
    pid = "pl_" + uuid.uuid4().hex[:10]
    now = int(time.time())
    pls.insert(0, {"uid": _stable_uid("pl", pid), "id": pid, "name": (name or "Новый плейлист")[:60],
                   "items": [], "updated": now, "deletedItems": [], "isSmart": False})
    save_playlists(pls)
    return pid


def pl_delete(pid):
    deleted = load_deleted()
    for p in load_playlists():
        if str(p.get("id")) == str(pid):
            deleted["playlists"].append(p["uid"])
    save_deleted(deleted)
    save_playlists([p for p in load_playlists() if str(p.get("id")) != str(pid)])


def pl_rename(pid, name):
    pls = load_playlists()
    for p in pls:
        if str(p.get("id")) == str(pid):
            p["name"] = str(name or "")[:60]
            p["updated"] = int(time.time())
    save_playlists(pls)


def pl_add(pid, item):
    t = norm_track(item)
    if not t["url"] and not t["title"]:
        return False
    pls = load_playlists()
    for p in pls:
        if str(p.get("id")) == str(pid):
            if any(track_key(x) == track_key(t) for x in p["items"]):
                return False
            p["items"].append(t)
            p["updated"] = int(time.time())
            break
    save_playlists(pls)
    return True


def pl_remove(pid, key=None, index=None):
    pls = load_playlists()
    for p in pls:
        if str(p.get("id")) == str(pid):
            items = p["items"]
            idx = None
            if index is not None and str(index).isdigit():
                i = int(index)
                if 0 <= i < len(items):
                    idx = i
            if idx is None and key is not None:
                for i, x in enumerate(items):
                    if track_key(x) == str(key) or x["uid"] == str(key) or x["id"] == str(key):
                        idx = i
                        break
            if idx is not None:
                removed = items.pop(idx)
                p["deletedItems"].append(removed["uid"])
                p["updated"] = int(time.time())
            break
    save_playlists(pls)


def upsert_smart_playlist(pid, name, items):
    pls = [p for p in load_playlists() if p["id"] != pid]
    now = int(time.time())
    pls.insert(0, {"uid": _stable_uid("pl", pid), "id": pid, "name": name,
                   "items": [norm_track(t) for t in items if isinstance(t, dict)],
                   "updated": now, "deletedItems": [], "isSmart": True})
    save_playlists(pls)
    return len(pls[0]["items"])


# --- Источники ---

def load_sources():
    items = load_json(paths.SOURCES, None)
    if not isinstance(items, list):
        items = []
    out = []
    for s in items:
        if not isinstance(s, dict):
            continue
        out.append({
            "id": str(s.get("id") or _stable_uid("src", s.get("url"))),
            "url": str(s.get("url") or ""),
            "label": str(s.get("label") or ""),
            "count": int(s.get("count") or 0),
            "preview": list(s.get("preview") or []),
            "items": [norm_track(t) for t in (s.get("items") or []) if isinstance(t, dict)],
            "ts": int(s.get("ts") or 0),
            "updated": int(s.get("updated") or s.get("ts") or 0),
        })
    return out


def save_sources(items):
    save_json(paths.SOURCES, items)
    try:
        save_json(os.path.join(paths.LEGACY_TMP, "omusic-sources.json"), items)
    except Exception:
        pass


# --- Настройки и томбстоуны ---

DEFAULT_PREFS = {
    "theme": "gothic",
    "rune": "✦",
    "favGenres": "",
    "favArtists": "",
    "queueLimit": 12,
    "volume": 100,
}


def load_prefs():
    return {**DEFAULT_PREFS, **load_json(paths.PREFS, {})}


def save_prefs(prefs):
    save_json(paths.PREFS, {**load_prefs(), **prefs})


def load_deleted():
    d = load_json(paths.DELETED, {})
    if not isinstance(d, dict):
        d = {}
    for k in ("history", "playlists", "sources"):
        if not isinstance(d.get(k), list):
            d[k] = []
    return d


def save_deleted(d):
    save_json(paths.DELETED, d)


def sync_snapshot():
    """Коллекции, которые синхронизируются между устройствами."""
    return {
        "history": load_history(),
        "playlists": load_playlists(),
        "sources": load_sources(),
        "prefs": load_prefs(),
        "deleted": load_deleted(),
    }


def merge_collections(mine, theirs):
    """Идемпотентное объединение двух снимков состояния.

    История: объединение по uid, более свежая запись побеждает, томбстоуны удаляют.
    Плейлисты: объединение по uid; элементы плейлиста объединяются по uid
    с учётом deletedItems.
    """
    def deleted_set(d, key):
        return set(str(x) for x in (d.get(key) or []))

    del_mine = deleted_set(mine.get("deleted", {}), "history")
    del_theirs = deleted_set(theirs.get("deleted", {}), "history")
    del_hist = del_mine | del_theirs

    # История
    h = {}
    for it in list(mine.get("history") or []) + list(theirs.get("history") or []):
        n = norm_history_item(it)
        if not n or n["uid"] in del_hist:
            continue
        old = h.get(n["uid"])
        if not old or n["updated"] >= old["updated"]:
            h[n["uid"]] = n
    history = sorted(h.values(), key=lambda x: -x["ts"])[:paths.MAX_HISTORY]

    # Удаления плейлистов и источников
    del_pl = deleted_set(mine.get("deleted", {}), "playlists") | deleted_set(theirs.get("deleted", {}), "playlists")
    del_src = deleted_set(mine.get("deleted", {}), "sources") | deleted_set(theirs.get("deleted", {}), "sources")

    # Плейлисты
    p = {}
    for pl in list(mine.get("playlists") or []) + list(theirs.get("playlists") or []):
        if not isinstance(pl, dict):
            continue
        uid = str(pl.get("uid") or _stable_uid("pl", pl.get("id")))
        if uid in del_pl:
            p.pop(uid, None)
            continue
        rec = {
            "uid": uid,
            "id": str(pl.get("id") or ""),
            "name": str(pl.get("name") or "Плейлист"),
            "items": [norm_track(t) for t in (pl.get("items") or []) if isinstance(t, dict)],
            "updated": int(pl.get("updated") or 0),
            "deletedItems": set(str(x) for x in (pl.get("deletedItems") or [])),
            "isSmart": bool(pl.get("isSmart")),
        }
        old = p.get(uid)
        if old:
            # объединяем элементы и удаления, имя берём от более свежей записи
            rec["items"] = old["items"] + rec["items"]
            rec["deletedItems"] = old["deletedItems"] | rec["deletedItems"]
            if old["updated"] > rec["updated"]:
                rec["name"] = old["name"]
            rec["updated"] = max(old["updated"], rec["updated"])
            rec["isSmart"] = rec["isSmart"] or old["isSmart"]
            p[uid] = rec
        else:
            p[uid] = rec
    playlists = []
    for rec in p.values():
        items = {}
        for t in rec["items"]:
            if t["uid"] not in rec["deletedItems"]:
                items[t["uid"]] = t
        playlists.append({**rec, "items": list(items.values()), "deletedItems": sorted(rec["deletedItems"])})

    # Источники
    s = {}
    for src in list(mine.get("sources") or []) + list(theirs.get("sources") or []):
        if not isinstance(src, dict):
            continue
        sid = str(src.get("id") or _stable_uid("src", src.get("url")))
        if sid in del_src:
            s.pop(sid, None)
            continue
        rec = dict(src)
        rec["id"] = sid
        rec["updated"] = int(rec.get("updated") or rec.get("ts") or 0)
        old = s.get(sid)
        if not old or rec["updated"] >= old["updated"]:
            s[sid] = rec
    sources = sorted(s.values(), key=lambda x: -x.get("updated", 0))[:paths.MAX_SOURCES]

    # Настройки: общие предпочтения (локальные параметры синхронизации не затрагиваются)
    prefs = {**DEFAULT_PREFS, **(theirs.get("prefs") or {}), **(mine.get("prefs") or {})}

    deleted = {
        "history": sorted(del_hist),
        "playlists": sorted(del_pl),
        "sources": sorted(del_src),
    }
    return {
        "history": history,
        "playlists": playlists,
        "sources": sources,
        "prefs": prefs,
        "deleted": deleted,
    }


def apply_snapshot(snap):
    save_history(snap["history"])
    save_playlists(snap["playlists"])
    save_sources(snap["sources"])
    save_prefs(snap["prefs"])
    save_deleted(snap["deleted"])
    compute_analysis()


def merge_and_apply(theirs):
    merged = merge_collections(sync_snapshot(), theirs)
    apply_snapshot(merged)
    return merged


# --- Миграция со старых путей ---

def import_legacy_dir(legacy_dir, mark_history=False):
    """Импорт истории/плейлистов/источников из старого каталога omusic."""
    if not os.path.isdir(legacy_dir):
        return {"history": 0, "playlists": 0, "sources": 0}
    added = {"history": 0, "playlists": 0, "sources": 0}
    old_hist = load_json(os.path.join(legacy_dir, "history.json"), [])
    if isinstance(old_hist, list):
        normed = [norm_history_item(x) for x in old_hist if isinstance(x, dict)]
        normed = [x for x in normed if x]
        merged = merge_collections({"history": normed}, {"history": load_history()})
        save_history(merged["history"])
        added["history"] = len(normed)
    old_pl = load_json(os.path.join(legacy_dir, "playlists.json"), [])
    if isinstance(old_pl, list):
        cur = load_playlists()
        for p in old_pl:
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or "")
            if not any(x["id"] == pid for x in cur):
                cur.append({"uid": _stable_uid("pl", pid), "id": pid,
                            "name": str(p.get("name") or "Плейлист"),
                            "items": [norm_track(t) for t in (p.get("items") or []) if isinstance(t, dict)],
                            "updated": int(time.time()), "deletedItems": [], "isSmart": False})
        save_playlists(cur)
        added["playlists"] = len(old_pl)
    old_src = load_json(os.path.join(legacy_dir, "sources.json"), [])
    if isinstance(old_src, list):
        cur = load_sources()
        ids = {x["id"] for x in cur}
        for s in old_src:
            if isinstance(s, dict) and str(s.get("id")) not in ids:
                cur.append({**s, "id": str(s.get("id") or _stable_uid("src", s.get("url"))),
                            "updated": int(s.get("ts") or time.time())})
        save_sources(cur[:paths.MAX_SOURCES])
        added["sources"] = len(old_src)
    # Переносим уже скачанные файлы в offline_cache/
    legacy_cache = os.path.join(legacy_dir, "cache")
    if os.path.isdir(legacy_cache):
        import shutil
        os.makedirs(paths.cache_dir(), exist_ok=True)
        for name in os.listdir(legacy_cache):
            src = os.path.join(legacy_cache, name)
            dst = os.path.join(paths.cache_dir(), name)
            if os.path.isfile(src) and not os.path.exists(dst):
                try:
                    shutil.copy2(src, dst)
                except Exception:
                    pass
    compute_analysis()
    return added
