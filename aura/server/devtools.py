"""AURA dev tools: sitemap registry, personal links, recent-hits ring.

Single source of truth for "what pages exist" (the /dev popup reads it),
plus operator bookmarks and a live ring of recent page hits with query
strings. Also owns the Ollama request-timeout setting.
"""

import collections
import re
import time
from urllib.parse import urlparse

# ── sitemap ───────────────────────────────────────────────────────────
# Canonical in-app pages. flag=None means always on.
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
    {"path": "/dev", "label": "Dev / releases", "icon": "\U0001F4DF",
     "flag": None},
    {"path": "/osint", "label": "OSINT workspace", "icon": "\U0001F6F0",
     "flag": "page.osint"},
    {"path": "/games", "label": "Game Studio", "icon": "\U0001F3AE",
     "flag": "page.games"},
    {"path": "/models", "label": "3D Models", "icon": "\U0001F9CA",
     "flag": "page.models3d"},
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
