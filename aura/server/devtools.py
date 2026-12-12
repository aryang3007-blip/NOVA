"""AURA dev tools: sitemap registry, personal links, recent-hits ring.

Single source of truth for "what pages exist" (the /dev popup reads it),
plus operator bookmarks and a live ring of recent page hits with query
strings. Also owns the Ollama request-timeout setting.
"""

import collections
import os
import re
import time
from urllib.parse import urlparse

# ── sitemap ───────────────────────────────────────────────────────────
# Canonical in-app pages. flag=None means always on.
# The sitemap deliberately does NOT list /dev: you are already reading it,
# so a link to itself is noise. It does list /phase0, /controls and every
# workspace page.
PAGES = (
    {"path": "/", "label": "Home", "icon": "\U0001F3E0", "flag": None},
    {"path": "/screen", "label": "Screen", "icon": "\U0001F5B5",
     "flag": "page.live"},
    {"path": "/phone", "label": "Phone", "icon": "\U0001F4F1",
     "flag": "page.phone"},
    {"path": "/controls", "label": "Master Controls", "icon": "\U0001F39B",
     "flag": None},
    {"path": "/db", "label": "Database", "icon": "\U0001F5C4",
     "flag": "page.db"},
    {"path": "/osint", "label": "OSINT workspace", "icon": "\U0001F6F0",
     "flag": "page.osint"},
    {"path": "/games", "label": "Game Studio", "icon": "\U0001F3AE",
     "flag": "page.games"},
    {"path": "/forge", "label": "Game Forge", "icon": "\U0001F6E0",
     "flag": "page.games"},
    {"path": "/models", "label": "3D Models", "icon": "\U0001F9CA",
     "flag": "page.models3d"},
    {"path": "/phase0", "label": "Phase 0 archive", "icon": "\U0001F4D6",
     "flag": None},
    # ── added with the Studio/Voice/Ecosystem work ──────────────────────
    # These were routed in serve.py and linked from the dock, but never added
    # here, so /dev's sitemap — the one place that claims to list every page —
    # had no idea they existed. Anything with a page route belongs in this
    # tuple; tests/test-devtools-sitemap.py now enforces that.
    {"path": "/chat", "label": "Chat page", "icon": "\U0001F4AC",
     "flag": None},
    {"path": "/ecosystem", "label": "Ecosystem (devices, workspace, browser)",
     "icon": "\U0001F310", "flag": None},
    {"path": "/studio", "label": "Video Studio", "icon": "\U0001F3AC",
     "flag": "page.studio"},
    {"path": "/voice", "label": "Voice console", "icon": "\U0001F399",
     "flag": "page.voice"},
)


def _flag_on(flag_id):
    try:
        from persistence import feature_flags
        return bool(feature_flags.is_on(flag_id))
    except Exception:
        return True  # fail-open: a broken flag system hides nothing


def sitemap():
    out = []
    for p in PAGES:
        out.append({"path": p["path"], "label": p["label"],
                    "icon": p["icon"], "flag": p["flag"],
                    "on": True if not p["flag"] else _flag_on(p["flag"])})
    return out


# ── personal links (operator bookmarks, stored in app config) ─────────
_LINKS_KEY = "dev.links"
_MAX_LINKS = 50
_MAX_LABEL = 80
_MAX_URL = 500
_BAD_SCHEMES = ("javascript:", "data:", "vbscript:", "file:")


def _config():
    from persistence.repositories.config_repo import config_repo
    return config_repo


def valid_url(url):
    """Internal /paths and http(s) URLs only. Returns cleaned or None."""
    u = (url or "").strip()
    if not u or len(u) > _MAX_URL or " " in u or "\\" in u:
        return None
    if u.startswith("/"):
        if u.startswith("//"):
            return None
        return u
    low = u.lower()
    if any(low.startswith(s) for s in _BAD_SCHEMES):
        return None
    try:
        parts = urlparse(u)
    except Exception:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return u


def list_links():
    try:
        links = _config().get(_LINKS_KEY, [])
    except Exception:
        return []
    return [ dict(l) for l in links ] if isinstance(links, list) else []


def add_link(label, url):
    label = " ".join((label or "").split())[:_MAX_LABEL]
    if not label:
        return {"ok": False, "code": "bad_label",
                "message": "Give the link a short label."}
    clean = valid_url(url)
    if not clean:
        return {"ok": False, "code": "bad_url",
                "message": "Only in-app /paths and http(s) URLs are allowed."}
    links = list_links()
    if len(links) >= _MAX_LINKS:
        return {"ok": False, "code": "full",
                "message": "Link shelf is full (50). Delete one first."}
    import secrets
    link = {"id": secrets.token_hex(4), "label": label, "url": clean,
            "added": int(time.time())}
    links.append(link)
    try:
        _config().set(_LINKS_KEY, links)
    except Exception as e:
        return {"ok": False, "code": "save_failed",
                "message": "Could not save that link: %s" % e}
    return {"ok": True, "link": link}


def delete_link(link_id):
    links = list_links()
    kept = [l for l in links if l.get("id") != link_id]
    if len(kept) == len(links):
        return {"ok": False, "code": "not_found",
                "message": "No such link."}
    try:
        _config().set(_LINKS_KEY, kept)
    except Exception as e:
        return {"ok": False, "code": "save_failed",
                "message": "Could not delete that link: %s" % e}
    return {"ok": True, "id": link_id}


# ── recent-hits ring (fed by serve.py log_message) ────────────────────
_RECENT = collections.deque(maxlen=60)
_HIT_RE = re.compile(r'"([A-Z]+)\s+(\S+)[^"]*"\s+(\d{3})')


def record_hit(request_log_line):
    """Parse one BaseHTTPRequestHandler log line. Never raises, never logs
    /api/* polling noise — pages (with query strings) only."""
    try:
        line = request_log_line or ""
        if "/api/" in line:
            return
        m = _HIT_RE.search(line)
        if not m:
            return
        method, path, code = m.group(1), m.group(2), m.group(3)
        if "favicon" in path or "apple-touch-icon" in path:
            return
        _RECENT.append({"method": method, "path": path[:200],
                        "code": int(code), "at": int(time.time())})
    except Exception:
        pass


def recent(limit=20):
    items = list(_RECENT)[-int(max(1, limit)):]
    items.reverse()
    return items


# ── ollama request timeout (seconds; honored by the proxy + generate) ─
OLLAMA_TIMEOUT_DEFAULT = 600
OLLAMA_TIMEOUT_MIN = 30
OLLAMA_TIMEOUT_MAX = 3600
_TIMEOUT_KEY = "ollama.timeoutSec"


def get_ollama_timeout():
    try:
        v = int(_config().get(_TIMEOUT_KEY, OLLAMA_TIMEOUT_DEFAULT))
    except Exception:
        return OLLAMA_TIMEOUT_DEFAULT
    return max(OLLAMA_TIMEOUT_MIN, min(OLLAMA_TIMEOUT_MAX, v))


def set_ollama_timeout(value):
    try:
        v = int(value)
    except (TypeError, ValueError):
        return {"ok": False, "code": "bad_value",
                "message": "Timeout must be a number of seconds."}
    v = max(OLLAMA_TIMEOUT_MIN, min(OLLAMA_TIMEOUT_MAX, v))
    try:
        _config().set(_TIMEOUT_KEY, v)
    except Exception as e:
        return {"ok": False, "code": "save_failed",
                "message": "Could not save the timeout: %s" % e}
    return {"ok": True, "timeoutSec": v}


# ── code explorer ─────────────────────────────────────────────────────
# Browse + edit the app's own files from /dev. Rooted at the repo root so
# Launcher.bat and guides/ are visible too. AURA_DEV_ROOT overrides the
# root for tests. Reads are open (localhost dev page); WRITES are gated
# by the server token in serve.py. New files can't be created here.

_SKIP_DIRS = {"__pycache__", ".git", "node_modules", ".venv", "venv",
              ".mypy_cache"}
_MAX_LISTED = 3000
_MAX_FILE_BYTES = 512 * 1024


def _files_root():
    override = os.environ.get("AURA_DEV_ROOT")
    if override:
        return os.path.abspath(override)
    here = os.path.dirname(os.path.abspath(__file__))  # aura/server
    return os.path.abspath(os.path.join(here, "..", ".."))


def _safe_path(rel):
    root = _files_root()
    rel = (rel or "").replace("\\", "/").strip("/")
    if not rel:
        return None
    dest = os.path.abspath(os.path.join(root, rel))
    try:
        if os.path.commonpath([root, dest]) != root:
            return None
    except ValueError:
        return None
    return dest


def list_files():
    root = _files_root()
    out = []
    truncated = False
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in _SKIP_DIRS and not d.startswith("."))
        for fn in sorted(filenames):
            if fn.startswith("."):
                continue
            full = os.path.join(dirpath, fn)
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            out.append({"path": os.path.relpath(full, root).replace("\\", "/"),
                        "bytes": size})
            if len(out) >= _MAX_LISTED:
                truncated = True
                break
        if truncated:
            break
    out.sort(key=lambda e: e["path"])
    return {"ok": True, "root": os.path.basename(root) or root,
            "files": out, "truncated": truncated}


def read_file(rel):
    dest = _safe_path(rel)
    if dest is None or not os.path.isfile(dest):
        return {"ok": False, "code": "not_found",
                "message": "No such file."}
    try:
        if os.path.getsize(dest) > _MAX_FILE_BYTES:
            return {"ok": False, "code": "too_big",
                    "message": "File is over 512 KB — not shown."}
        with open(dest, "rb") as f:
            raw = f.read()
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"ok": False, "code": "binary",
                "message": "Not a text file — not shown."}
    except OSError as e:
        return {"ok": False, "code": "read_failed",
                "message": "Could not read: %s" % e}
    return {"ok": True, "path": (rel or "").strip("/"), "text": text,
            "bytes": len(raw)}


def write_file(rel, text):
    dest = _safe_path(rel)
    if dest is None or not os.path.isfile(dest):
        return {"ok": False, "code": "not_found",
                "message": "No such file. (New files can't be created here.)"}
    if not isinstance(text, str):
        return {"ok": False, "code": "bad_value",
                "message": "Text must be a string."}
    raw = text.encode("utf-8")
    if len(raw) > _MAX_FILE_BYTES:
        return {"ok": False, "code": "too_big",
                "message": "512 KB limit."}
    try:
        with open(dest, "wb") as f:
            f.write(raw)
    except OSError as e:
        return {"ok": False, "code": "write_failed",
                "message": "Could not save: %s" % e}
    return {"ok": True, "path": (rel or "").strip("/"), "bytes": len(raw)}
