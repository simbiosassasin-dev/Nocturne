#!/usr/bin/env python3
"""CLI Nocturne: та же команда работает на телефоне (из OWL) и на ПК."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from core import paths, store, player, search as search_mod, sync as sync_mod


def main(argv=None):
    paths.ensure_dirs()
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else "status"
    arg = args[1] if len(args) > 1 else ""
    out = None

    if cmd == "src_add":
        out = player.src_add(arg)
    elif cmd == "src_del":
        out = player.src_del(arg)
    elif cmd == "src_refresh":
        out = player.src_refresh(arg)
    elif cmd == "src_load":
        n = player.src_load(arg)
        out = {"ok": n > 0, "count": n}
        player.status()
    elif cmd == "src_list":
        out = store.load_sources()
    elif cmd == "importplay":
        out = {"ok": True, "count": player.importplay(arg)}
    elif cmd == "playjson":
        player.playjson(arg); player.status()
    elif cmd == "playqueue":
        player.playqueue(arg); player.status()
    elif cmd == "playindex":
        player.playindex(arg or "0"); player.status()
    elif cmd == "next":
        player.next_track(); player.status()
    elif cmd == "prev":
        player.prev_track(); player.status()
    elif cmd == "seek":
        player.seek_rel(arg or "0"); player.status()
    elif cmd == "seekabs":
        player.seek_abs(arg or "0"); player.status()
    elif cmd == "play":
        url = args[1] if len(args) > 1 else ""
        title = args[2] if len(args) > 2 else ""
        artist = args[3] if len(args) > 3 else ""
        vid = args[4] if len(args) > 4 else ""
        payload = {"url": url, "title": title, "artist": artist, "id": vid}
        player.playjson(store.b64e(json.dumps(payload, ensure_ascii=False)))
        player.status()
    elif cmd == "stop":
        player.stop(); player.status()
    elif cmd == "toggle":
        player.toggle(); player.status()
    elif cmd == "pause":
        player.set_pause(True); player.status()
    elif cmd == "resume":
        player.set_pause(False); player.status()
    elif cmd == "cachebg":
        player.cachebg(arg)
    elif cmd == "clearhistory":
        store.clear_history(); out = {"ok": True}
    elif cmd == "delhistory":
        store.del_history_item(store.b64d(arg).strip() or arg); out = {"ok": True}
    elif cmd == "pl_create":
        pid = store.pl_create(store.b64d(arg).strip())
        out = {"ok": True, "id": pid}
    elif cmd == "pl_delete":
        store.pl_delete(store.b64d(arg).strip()); out = {"ok": True}
    elif cmd == "pl_rename":
        try:
            d = json.loads(store.b64d(arg))
            store.pl_rename(d.get("id"), d.get("name"))
        except Exception:
            pass
        out = {"ok": True}
    elif cmd == "pl_add":
        try:
            d = json.loads(store.b64d(arg))
            out = {"ok": store.pl_add(d.get("playlist") or d.get("id"), d.get("item") or d.get("track") or {})}
        except Exception:
            out = {"ok": False}
    elif cmd == "pl_remove":
        try:
            d = json.loads(store.b64d(arg))
            store.pl_remove(d.get("playlist") or d.get("id"),
                            d.get("trackId") or d.get("track") or None,
                            d.get("index"))
        except Exception:
            pass
        out = {"ok": True}
    elif cmd == "analyze":
        out = store.compute_analysis()
    elif cmd == "smartmix":
        out = {"ok": True, "count": player.smart_mix()}
    elif cmd == "smartsuggest":
        out = {"ok": True, "count": player.smart_suggest(store.b64d(arg))}
    elif cmd == "search":
        # Совместимость с командами вида: nocturne search --out /tmp/omusic-results.json --b64 <b64>
        rest = args[1:]
        q = ""
        out_path = ""
        i = 0
        while i < len(rest):
            if rest[i] == "--out" and i + 1 < len(rest):
                out_path = rest[i + 1]; i += 2; continue
            if rest[i] == "--b64" and i + 1 < len(rest):
                q = store.b64d(rest[i + 1]); i += 2; continue
            if not q:
                q = store.b64d(rest[i])
            i += 1
        out = search_mod.search(q)
        if out_path:
            store.save_json(out_path, out)
    elif cmd == "history":
        out = store.load_history()
    elif cmd == "playlists":
        out = store.load_playlists()
    elif cmd == "sources":
        out = store.load_sources()
    elif cmd == "prefs":
        if arg:
            try:
                store.save_prefs(json.loads(store.b64d(arg)))
            except Exception:
                pass
        out = store.load_prefs()
    elif cmd in ("sync_status", "sync_poll"):
        cfg = sync_mod.load_config()
        msg = ""
        if cmd == "sync_poll" and cfg.get("client_enabled") and cfg.get("server_url") and cfg.get("token"):
            client = sync_mod.SyncClient(cfg.get("server_url", ""), cfg.get("token", ""))
            try:
                client.sync_once()
                msg = "Синхронизировано"
                player.notify_change()
            except Exception as e:
                msg = "Ошибка: " + str(e)[:120]
        else:
            msg = store.text_read(os.path.join(paths.LEGACY_TMP, "omusic-sync-msg.txt"), "")
        out = {"server_enabled": cfg.get("server_enabled"), "client_enabled": cfg.get("client_enabled"),
               "server_url": cfg.get("server_url"), "paired": len(cfg.get("paired") or []),
               "code": cfg.get("code") if cfg.get("server_enabled") else "",
               "address": sync_mod.local_ip(), "port": cfg.get("port"),
               "last_sync": int(time.time()) if msg == "Синхронизировано" else 0,
               "message": msg}
        try:
            store.save_json(os.path.join(paths.LEGACY_TMP, "omusic-sync.json"), out)
        except Exception:
            pass
    elif cmd == "sync_discover":
        servers = sync_mod.discover(1.5)
        out = {"ok": True, "servers": servers,
               "message": ("Найдено: " + ", ".join(s["url"] for s in servers)) if servers else "Серверы не найдены"}
        store.text_write(os.path.join(paths.LEGACY_TMP, "omusic-sync-msg.txt"), out["message"])
    elif cmd == "sync_pair":
        try:
            d = json.loads(store.b64d(arg))
            client = sync_mod.SyncClient(d.get("url", ""), "")
            out = client.pair(d.get("code", ""), d.get("device_name") or "Телефон")
            out["message"] = "Сопряжено с " + str(out.get("device") or d.get("url"))
            try:
                client.sync_once()
                player.notify_change()
            except Exception as e:
                out["message"] += " (синхронизация: " + str(e)[:80] + ")"
            store.text_write(os.path.join(paths.LEGACY_TMP, "omusic-sync-msg.txt"), out["message"])
        except Exception as e:
            out = {"ok": False, "error": str(e), "message": "Ошибка: " + str(e)[:120]}
            store.text_write(os.path.join(paths.LEGACY_TMP, "omusic-sync-msg.txt"), out["message"])
        store.save_json(os.path.join(paths.LEGACY_TMP, "omusic-sync.json"), out)
    elif cmd == "sync_now":
        cfg = sync_mod.load_config()
        client = sync_mod.SyncClient(cfg.get("server_url", ""), cfg.get("token", ""))
        try:
            client.sync_once()
            player.notify_change()
            out = {"ok": True, "last_sync": client.last_sync, "message": "Синхронизировано"}
        except Exception as e:
            out = {"ok": False, "error": str(e), "message": "Ошибка: " + str(e)[:120]}
        store.text_write(os.path.join(paths.LEGACY_TMP, "omusic-sync-msg.txt"), out["message"])
        store.save_json(os.path.join(paths.LEGACY_TMP, "omusic-sync.json"), out)
    elif cmd == "sync_server":
        cfg = sync_mod.load_config()
        cfg["server_enabled"] = (arg or "on") != "off"
        sync_mod.save_config(cfg)
        out = {"ok": True, "server_enabled": cfg["server_enabled"]}
    elif cmd == "migrate":
        dirs = args[1:] or [paths.LEGACY_OMUSIC, paths.LEGACY_ROOT_OMUSIC]
        res = {}
        for d in dirs:
            res[d] = store.import_legacy_dir(d)
        out = {"ok": True, "imported": res}
    elif cmd == "status":
        out = player.status()
    else:
        player.status()
        return 0

    if out is None:
        out = player.read_status()
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
