"""Поиск треков: Deezer, yt-dlp, прямые ссылки и страницы (общий для ПК и телефона)."""
import html as htmlmod
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

from . import paths, store


def http_json(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def fetch_text(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def parse_duration_iso(s):
    if not isinstance(s, str):
        return 0
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", s.strip())
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def parse_duration_text(s):
    if not isinstance(s, str):
        return 0
    m = re.match(r"^(\d+):(\d{1,2})(?::(\d{1,2}))?$", s.strip())
    if not m:
        return 0
    if m.group(3) is None:
        return int(m.group(1)) * 60 + int(m.group(2))
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def search_deezer(q):
    url = "https://api.deezer.com/search?q=" + urllib.parse.quote(q) + "&limit=12"
    try:
        d = http_json(url, timeout=12)
    except Exception:
        return []
    items = []
    for t in d.get("data", []) or []:
        title = t.get("title") or "Без названия"
        artist = ((t.get("artist") or {}).get("name")) or ""
        dur = int(t.get("duration") or 0)
        preview = t.get("preview") or ""
        tid = str(t.get("id") or "")
        cover = ((t.get("album") or {}).get("cover_medium")) or ((t.get("album") or {}).get("cover")) or ""
        full_query = (artist + " - " + title).strip(" -")
        items.append({
            "id": "dz:" + tid,
            "title": title,
            "artist": artist,
            "dur": dur,
            "url": preview or full_query,
            "thumb": cover,
            "source": "deezer",
            "q": full_query,
            "preview": preview,
            "page": t.get("link") or "",
        })
    return items[:10]


def search_ytdlp(q):
    expr = f"ytsearch8:{q}"
    try:
        r = subprocess.run(
            ["yt-dlp", "--flat-playlist", "-j", "--no-warnings", "--skip-download",
             "--extractor-args", "youtube:player_client=android", expr],
            capture_output=True, text=True, timeout=25,
        )
    except Exception:
        return []
    items = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        vid = d.get("id") or ""
        title = d.get("title") or "Без названия"
        artist = d.get("uploader") or d.get("channel") or d.get("artist") or ""
        dur = d.get("duration")
        url = d.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
        if url and not url.startswith("http"):
            url = "https://www.youtube.com/watch?v=" + url
        items.append({
            "id": vid or url, "title": title, "artist": artist,
            "dur": int(dur) if isinstance(dur, (int, float)) else 0,
            "url": url, "thumb": "", "source": "youtube",
            "q": (artist + " - " + title).strip(" -"),
            "preview": "", "page": url,
        })
    return items[:10]


def parse_muzofond_collection(page_url, html_text):
    items = []
    mname = re.search(r'"@type"\s*:\s*"MusicGroup"[\s\S]*?"name"\s*:\s*"([^"]+)"', html_text)
    artist_name = htmlmod.unescape(mname.group(1)) if mname else ""
    track_blocks = re.findall(r'\{[^\{\}]*"@type"\s*:\s*"MusicRecording"[^\{\}]*\}', html_text, re.S)
    seen = set()
    for tb in track_blocks:
        name_m = re.search(r'"name"\s*:\s*"([^"]*)"', tb)
        url_m = re.search(r'"url"\s*:\s*"([^"]*)"', tb)
        dur_m = re.search(r'"duration"\s*:\s*"([^"]*)"', tb)
        if not url_m:
            continue
        turl = url_m.group(1).strip()
        if turl in seen:
            continue
        seen.add(turl)
        title = htmlmod.unescape(name_m.group(1)) if name_m else "Без названия"
        items.append({
            "id": "muzofond:" + turl.rstrip("/").split("/")[-1],
            "title": title,
            "artist": artist_name or "Muzofond",
            "dur": parse_duration_iso(dur_m.group(1) if dur_m else ""),
            "url": turl, "thumb": "", "source": "muzofond",
            "q": (artist_name + " - " + title).strip(" -"),
            "preview": "", "page": page_url,
        })
    return items


def parse_generic_audio_page(page_url, html_text):
    items = []
    urls = re.findall(r'https?://[^\s"\'<>]+?\.(?:mp3|m4a|ogg|wav)(?:\?[^\s"\'<>]*)?', html_text, re.I)
    seen = set()
    for u in urls:
        if u in seen:
            continue
        seen.add(u)
        name = urllib.parse.unquote(u.rsplit("/", 1)[-1].split("?")[0]) or "Аудио"
        items.append({
            "id": "url:" + str(abs(hash(u)) % 10**8),
            "title": name, "artist": "Со страницы", "dur": 0,
            "url": u, "thumb": "", "source": "page",
            "q": name, "preview": u, "page": page_url,
        })
        if len(items) >= 30:
            break
    if not items:
        for u in re.findall(r'<audio[^>]+src=["\']([^"\']+)["\']', html_text, re.I):
            if u.startswith("/"):
                p = urllib.parse.urlsplit(page_url)
                u = f"{p.scheme}://{p.netloc}{u}"
            if u in seen:
                continue
            seen.add(u)
            name = urllib.parse.unquote(u.rsplit("/", 1)[-1].split("?")[0]) or "Аудио"
            items.append({"id": "url:" + str(abs(hash(u)) % 10**8), "title": name,
                          "artist": "Со страницы", "dur": 0, "url": u, "thumb": "",
                          "source": "page", "q": name, "preview": u, "page": page_url})
    return items


def resolve_muzofond_track(page_url, html_text=None):
    try:
        if html_text is None:
            html_text = fetch_text(page_url, timeout=15)
        m = re.search(r'data-url="([^"]+)"', html_text)
        stream = m.group(1) if m else ""
        title = artist = ""
        mt = re.search(r'data-title="([^"]*)"', html_text)
        ma = re.search(r'data-artist="([^"]*)"', html_text)
        if mt:
            title = htmlmod.unescape(mt.group(1))
        if ma:
            artist = htmlmod.unescape(ma.group(1))
        if not title:
            m2 = re.search(r"<h1[^>]*>(.*?)</h1>", html_text, re.S)
            if m2:
                title = htmlmod.unescape(re.sub("<[^>]+>", "", m2.group(1))).strip()
        dur = 0
        md = re.search(r'"duration"\s*:\s*"([^"]+)"', html_text)
        if md:
            dur = parse_duration_iso(md.group(1))
        if not stream:
            return None
        return {
            "id": "muzofond:" + page_url.rstrip("/").split("/")[-1],
            "title": title or "Трек", "artist": artist or "Muzofond", "dur": dur,
            "url": stream, "thumb": "", "source": "muzofond",
            "q": (artist + " - " + title).strip(" -"), "preview": stream, "page": page_url,
        }
    except Exception:
        return None


def resolve_url_mode(q):
    try:
        html_text = fetch_text(q, timeout=20)
    except Exception:
        html_text = ""
    if "muzofond.fm" in q and html_text:
        if "/collections/" in q or '"MusicGroup"' in html_text:
            items = parse_muzofond_collection(q, html_text)
            if items:
                store.text_write(paths.QUERY, "Страница: " + (items[0].get("artist") or q))
                return items
        if "/track/" in q:
            item = resolve_muzofond_track(q, html_text)
            if item:
                store.text_write(paths.QUERY, item.get("title") or q)
                return [item]
    if html_text:
        items = parse_generic_audio_page(q, html_text)
        if items:
            store.text_write(paths.QUERY, "Страница: " + urllib.parse.urlsplit(q).netloc)
            return items
    item = {"id": "url", "title": q, "artist": "Прямая ссылка", "dur": 0,
            "url": q, "thumb": "", "source": "url", "q": q, "preview": q, "page": q}
    try:
        r = subprocess.run(["yt-dlp", "-j", "--no-warnings", "--skip-download", q],
                           capture_output=True, text=True, timeout=20)
        if r.returncode == 0 and r.stdout.strip():
            d = json.loads(r.stdout.splitlines()[0])
            item["title"] = d.get("title") or q
            item["artist"] = d.get("uploader") or d.get("channel") or d.get("artist") or "Ссылка"
            item["id"] = d.get("id") or "url"
            dur = d.get("duration")
            item["dur"] = int(dur) if isinstance(dur, (int, float)) else 0
    except Exception:
        pass
    store.text_write(paths.QUERY, item.get("title") or q)
    return [item]


def save_results(items, query=""):
    store.save_json(paths.RESULTS, items)
    # совместимость со старым интерфейсом OWL
    try:
        store.save_json(os.path.join(paths.LEGACY_TMP, "omusic-results.json"), items)
        if query is not None:
            store.text_write(os.path.join(paths.LEGACY_TMP, "omusic-query.txt"), query)
    except Exception:
        pass


def search(q):
    q = (q or "").strip()
    if not q:
        store.text_write(paths.QUERY, "")
        save_results([], "")
        return []
    if q.startswith("http://") or q.startswith("https://"):
        items = resolve_url_mode(q)
        save_results(items, store.text_read(paths.QUERY, q) or q)
        return items
    q = q[:120]
    store.text_write(paths.QUERY, q)
    items = search_deezer(q)
    if not items:
        items = search_ytdlp(q)
    save_results(items, q)
    return items


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    out = ""
    q = ""
    i = 0
    while i < len(args):
        if args[i] == "--b64" and i + 1 < len(args):
            q = store.b64d(args[i + 1]); i += 2; continue
        if args[i] == "--out" and i + 1 < len(args):
            out = args[i + 1]; i += 2; continue
        if not q:
            q = store.b64d(args[i])
        i += 1
    q = (q or "").strip()
    if not q:
        items = []
        store.text_write(paths.QUERY, "")
    else:
        items = search(q)
    txt = json.dumps(items, ensure_ascii=False)
    if out:
        store.save_json(out, items)
    else:
        print(txt)


if __name__ == "__main__":
    paths.ensure_dirs()
    main()
