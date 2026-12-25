"""Синхронизация Nocturne по домашней сети (LAN).

Один экземпляр (обычно ПК) поднимает HTTP-сервер с кодом сопряжения,
второй (телефон или другой ПК) подключается по IP/автообнаружению.
Объединение идемпотентное: история и плейлисты slug-объединяются по uid,
статистика пересчитывается из общей истории.
"""
import hashlib
import json
import os
import random
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import paths, store

DEFAULT_PORT = 8750
DISCOVER_PORT = 8751
DISCOVER_MAGIC = b"NOCTURNE_DISCOVER_V1"
SYNC_INTERVAL = 12


def default_config():
    return {
        "server_enabled": True,
        "port": DEFAULT_PORT,
        "code": "".join(str(random.randint(0, 9)) for _ in range(6)),
        "tokens": [],
        "paired": [],
        "client_enabled": False,
        "server_url": "",
        "token": "",
        "device_name": store.DEVICE_NAME,
    }


def load_config():
    cfg = default_config()
    saved = store.load_json(paths.SYNC_CFG, {})
    if isinstance(saved, dict):
        cfg.update(saved)
    if not cfg.get("code"):
        cfg["code"] = default_config()["code"]
    return cfg


def save_config(cfg):
    store.save_json(paths.SYNC_CFG, cfg)


def snap_signature(snap):
    raw = json.dumps(snap, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"
    finally:
        s.close()


class SyncServer:
    def __init__(self, cfg=None):
        self.cfg = cfg if cfg is not None else load_config()
        self.httpd = None
        self.udp = None
        self.thread = None
        self.udp_thread = None
        self.lock = threading.Lock()
        self.running = False

    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_json(self):
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    return json.loads(self.rfile.read(n).decode("utf-8", "ignore"))
                except Exception:
                    return {}

            def _authorized(self):
                tok = self.headers.get("X-Nocturne-Token", "")
                with server.lock:
                    return bool(tok) and tok in server.cfg.get("tokens", [])

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path == "/hello":
                    return self._send(200, {"app": "nocturne", "version": 1,
                                            "device": server.cfg.get("device_name")})
                if not self._authorized():
                    return self._send(401, {"error": "not paired"})
                if path == "/pull":
                    return self._send(200, {"state": store.sync_snapshot(),
                                            "signature": snap_signature(store.sync_snapshot())})
                if path == "/status":
                    with server.lock:
                        return self._send(200, {"paired": len(server.cfg.get("tokens", [])),
                                                "code": server.cfg.get("code"),
                                                "device": server.cfg.get("device_name")})
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                path = self.path.split("?", 1)[0]
                data = self._read_json()
                if path == "/pair":
                    code = str(data.get("code") or "").strip()
                    with server.lock:
                        if code != str(server.cfg.get("code") or ""):
                            return self._send(403, {"error": "Неверный код сопряжения"})
                        tok = hashlib.sha256(os.urandom(24)).hexdigest()[:32]
                        server.cfg.setdefault("tokens", []).append(tok)
                        name = str(data.get("device_name") or "Устройство")[:60]
                        entries = server.cfg.setdefault("paired", [])
                        if not any(x.get("token") == tok for x in entries):
                            entries.append({"name": name, "token": tok, "ts": int(time.time())})
                        save_config(server.cfg)
                    return self._send(200, {"ok": True, "token": tok,
                                            "device": server.cfg.get("device_name")})
                if not self._authorized():
                    return self._send(401, {"error": "not paired"})
                if path == "/push":
                    theirs = data.get("state")
                    if not isinstance(theirs, dict):
                        return self._send(400, {"error": "bad state"})
                    merged = store.merge_and_apply(theirs)
                    return self._send(200, {"state": merged, "signature": snap_signature(merged)})
                return self._send(404, {"error": "not found"})

        return Handler

    def _udp_loop(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", DISCOVER_PORT))
        except Exception:
            return
        self.udp = sock
        while self.running:
            try:
                sock.settimeout(1.0)
                data, addr = sock.recvfrom(256)
                if data == DISCOVER_MAGIC:
                    reply = json.dumps({"app": "nocturne", "port": int(self.cfg.get("port") or DEFAULT_PORT),
                                        "device": self.cfg.get("device_name") or "Nocturne"}).encode("utf-8")
                    sock.sendto(reply, addr)
            except socket.timeout:
                continue
            except Exception:
                break
        try:
            sock.close()
        except Exception:
            pass

    def start(self):
        if self.running:
            return True
        try:
            self.httpd = ThreadingHTTPServer(("0.0.0.0", int(self.cfg.get("port") or DEFAULT_PORT)),
                                             self._make_handler())
            self.httpd.daemon_threads = True
            self.running = True
            self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="nocturne-sync-http")
            self.thread.start()
            self.udp_thread = threading.Thread(target=self._udp_loop, daemon=True, name="nocturne-sync-udp")
            self.udp_thread.start()
            return True
        except Exception:
            self.running = False
            return False

    def stop(self):
        self.running = False
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
            self.httpd = None
        if self.udp:
            try:
                self.udp.close()
            except Exception:
                pass
            self.udp = None


def discover(timeout=1.2):
    """Ищет серверы Nocturne в локальной сети по UDP-широковещанию."""
    found = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.3)
        end = time.time() + timeout
        s.sendto(DISCOVER_MAGIC, ("255.255.255.255", DISCOVER_PORT))
        while time.time() < end:
            try:
                data, addr = s.recvfrom(512)
                d = json.loads(data.decode("utf-8", "ignore"))
                if d.get("app") == "nocturne":
                    url = "http://" + addr[0] + ":" + str(d.get("port") or DEFAULT_PORT)
                    if url not in [x["url"] for x in found]:
                        found.append({"url": url, "device": d.get("device") or addr[0]})
            except socket.timeout:
                continue
            except Exception:
                break
        s.close()
    except Exception:
        pass
    return found


class SyncClient:
    def __init__(self, url="", token="", on_update=None):
        self.url = (url or "").rstrip("/")
        self.token = token or ""
        self.on_update = on_update
        self.last_error = ""
        self.last_sync = 0
        self.running = False
        self._wake = threading.Event()
        self._thread = None

    def _request(self, method, path, payload=None):
        if not self.url:
            raise RuntimeError("Адрес сервера не задан")
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json; charset=utf-8",
                                              "X-Nocturne-Token": self.token,
                                              "User-Agent": "Nocturne/3.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return json.loads(r.read().decode("utf-8", "ignore"))

    def pair(self, code, device_name=None):
        res = self._request("POST", "/pair", {"code": str(code).strip(),
                                              "device_name": device_name or store.DEVICE_NAME})
        self.token = res.get("token", "")
        cfg = load_config()
        cfg["server_url"] = self.url
        cfg["token"] = self.token
        cfg["client_enabled"] = True
        save_config(cfg)
        return res

    def sync_once(self):
        if not self.url or not self.token:
            return False
        before = snap_signature(store.sync_snapshot())
        res = self._request("POST", "/push", {"state": store.sync_snapshot()})
        theirs = res.get("state")
        if isinstance(theirs, dict):
            store.apply_snapshot(theirs)
        after = snap_signature(store.sync_snapshot())
        self.last_sync = int(time.time())
        self.last_error = ""
        if after != before and self.on_update:
            try:
                self.on_update()
            except Exception:
                pass
        return True

    def _loop(self):
        while self.running:
            self._wake.wait(SYNC_INTERVAL)
            self._wake.clear()
            if not self.running:
                break
            try:
                self.sync_once()
            except urllib.error.HTTPError as e:
                self.last_error = "Сервер: " + str(e.code)
                if e.code == 401:
                    self.running = False
                    break
            except Exception as e:
                self.last_error = str(e)[:120]

    def start(self):
        if self.running or not self.url or not self.token:
            return False
        self.running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="nocturne-sync-client")
        self._thread.start()
        return True

    def trigger(self):
        self._wake.set()

    def stop(self):
        self.running = False
        self._wake.set()


class SyncManager:
    """Объединяет сервер и клиент, запускает фоновую синхронизацию."""

    def __init__(self, on_update=None):
        cfg = load_config()
        self.on_update = on_update
        self.server = SyncServer(cfg) if cfg.get("server_enabled") else None
        client_cfg = load_config()
        self.client = SyncClient(client_cfg.get("server_url", ""), client_cfg.get("token", ""), on_update) \
            if client_cfg.get("client_enabled") else None
        if self.client:
            player_hook = lambda: self.client.trigger()
        else:
            player_hook = None
        from . import player
        player.set_sync_hook(player_hook)
        self.server_up = False
        self.client_up = False

    def start(self):
        if self.server:
            self.server_up = self.server.start()
        if self.client:
            try:
                self.client.sync_once()
            except Exception:
                pass
            self.client_up = self.client.start()
        return self

    def stop(self):
        if self.client:
            self.client.stop()
        if self.server:
            self.server.stop()

    def status(self):
        cfg = load_config()
        return {
            "server": self.server_up,
            "address": local_ip() if self.server_up else "",
            "port": int(cfg.get("port") or DEFAULT_PORT),
            "code": cfg.get("code", ""),
            "paired": len(cfg.get("paired") or []),
            "client": bool(self.client),
            "client_url": cfg.get("server_url", ""),
            "client_up": self.client_up,
            "last_sync": self.client.last_sync if self.client else 0,
            "last_error": self.client.last_error if self.client else "",
        }

    def reload_client(self):
        cfg = load_config()
        if self.client:
            self.client.stop()
        self.client = SyncClient(cfg.get("server_url", ""), cfg.get("token", ""), self.on_update) \
            if cfg.get("client_enabled") and cfg.get("server_url") and cfg.get("token") else None
        if self.client:
            self.client_up = self.client.start()
        else:
            self.client_up = False
        return self.client
