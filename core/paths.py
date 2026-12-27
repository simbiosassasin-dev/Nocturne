"""Единые пути данных Nocturne для ПК и телефона."""
import os

APP_NAME = "Nocturne"
APP_ID = "dev.nocturne"
VERSION = "2.15"


def home_dir():
    custom = os.environ.get("NOCTURNE_HOME")
    if custom:
        return os.path.abspath(os.path.expanduser(custom))
    return os.path.join(os.path.expanduser("~"), ".local", "share", "nocturne")


def runtime_dir():
    # Изолированные тесты/второй экземпляр с NOCTURNE_HOME не должны
    # перезаписывать рантайм основного приложения в XDG_RUNTIME_DIR.
    if os.environ.get("NOCTURNE_HOME"):
        return os.path.join(home_dir(), "run")
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg and os.path.isdir(xdg) and os.access(xdg, os.W_OK):
        return os.path.join(xdg, "nocturne")
    return os.path.join(home_dir(), "run")


def ensure_dirs():
    for d in (home_dir(), runtime_dir(), cache_dir()):
        os.makedirs(d, exist_ok=True)


def cache_dir():
    """Локальный офлайн-кэш аудио (используется и ПК, и Android)."""
    return os.path.join(home_dir(), "offline_cache")


def p(name):
    """Путь к файлу STATE в общей папке данных."""
    return os.path.join(home_dir(), name)


def r(name):
    """Путь к файлу рантайма (сокет, pid, временный статус)."""
    return os.path.join(runtime_dir(), name)


# Хранилище (синхронизируется между устройствами)
HISTORY = p("history.json")
PLAYLISTS = p("playlists.json")
SOURCES = p("sources.json")
PREFS = p("prefs.json")
ANALYSIS = p("analysis.json")
CACHE_MAP = p("cache-map.json")
OFFLINE_CACHE = p("offline_cache")
DELETED = p("deleted.json")          # томбстоуны для синхронизации

# Локальное состояние устройства (не синхронизируется)
QUEUE = r("queue.json")
STATUS = r("status.json")
RESULTS = r("results.json")
QUERY = r("query.txt")
SRC_MSG = r("source-msg.txt")
SMART = r("smart.json")
LINK_PREVIEW = r("link-preview.json")
SUGGEST_TMP = r("suggest-tmp.json")
SOCK = r("mpv.sock")
PIDFILE = r("mpv.pid")
LOG = r("mpv.log")
SYNC_CFG = p("sync.json")

# Совместимость со старой схемой /tmp/omusic-*
LEGACY_OMUSIC = os.path.join(os.path.expanduser("~"), ".local", "share", "omusic")
LEGACY_ROOT_OMUSIC = "/root/.local/share/omusic"
LEGACY_TMP = "/tmp"

MAX_SOURCES = 15
MAX_HISTORY = 500
