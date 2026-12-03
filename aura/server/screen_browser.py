"""
AURA :: owned browser (v1)
==========================
A dedicated, AURA-controllable browser window: open/navigate, screenshot,
click, type, close. This is the actionable path when the user shares a TAB —
coordinates on a tab share honestly cannot map to the desktop, but AURA's
own browser window is fully drivable.

Safety model (mirrors automation.py, lighter — clicks cannot escape the
browser window):

  1. SYSTEM CHROME FIRST, HEADED FIRST. Tries the user's installed Chrome
     (`channel="chrome"` — no big download), then Playwright's bundled
     Chromium; headed before headless so everything AURA does stays visible.
  2. LOOKING IS FREE (open/navigate/shot/status/close). TOUCHING
     (click/type/press) requires automation to be armed — the same arm, the
     same kill-switch story as desktop control.
  3. ONE browser, ONE page, ONE viewport (1280x800). No popup maze.
  4. http(s) ONLY. No file://, no custom schemes.
  5. SERIALISED. The HTTP server is threaded; a lock guards the page.
  6. PLACEMENT IS THE USER'S CHOICE. "window" (default) launches a separate
     headed browser window owned by AURA; "tab" attaches to the user's own
     running Chrome over CDP and drives a NEW TAB there — closing it never
     touches the user's other tabs. "desktop" (its own Windows virtual
     desktop) is NOT offered: Windows exposes no API for it, so the backend
     refuses it honestly instead of faking it.

playwright is an OPTIONAL dependency. Without it (or without its browser
binaries) every entry point returns a clear install message — AURA never
pretends to have clicked.

@module screen_browser
"""

import base64
import re
import threading
import time
from urllib.parse import quote_plus

try:
    from playwright.sync_api import sync_playwright
    _HAS_PW = True
    _IMPORT_ERROR = None
except Exception as e:               # ImportError, or broken install
    sync_playwright = None
    _HAS_PW = False
    _IMPORT_ERROR = f"{type(e).__name__}: {e}"


VIEWPORT = {"width": 1280, "height": 800}
MAX_TEXT = 2000
NAV_TIMEOUT = 30000                  # ms
SETTLE_MS = 400                      # let the page react before screenshotting

PRESS_ALLOW = {"enter", "tab", "escape", "backspace", "delete",
               "up", "down", "left", "right", "home", "end",
               "pageup", "pagedown"}

CDP_URL = "http://127.0.0.1:9222"   # user's own Chrome, tab mode
PLACEMENTS = ("window", "tab")

_DESKTOP_REFUSAL = ("A desktop of its own is not available: Windows exposes no API for "
                    "creating or naming virtual desktops for another program, so NOVA cannot "
                    "honestly offer it. Use a window or a tab.")

_lock = threading.Lock()
_state = {"pw": None, "browser": None, "page": None, "headless": None,
          "engine": None, "url": "", "title": "", "opened_at": 0,
          "placement": None, "owned": True, "viewport": dict(VIEWPORT)}


def _install_msg():
    msg = ("The AURA browser needs Playwright: `pip install playwright`, then "
           "either use your installed Chrome (nothing more to download) "
           "or run `playwright install chromium`.")
    if _IMPORT_ERROR:
        msg += f"  ({_IMPORT_ERROR})"
    return msg


def _need_pw():
    if _HAS_PW:
        return None
    return {"ok": False, "available": False, "message": _install_msg()}


def _is_armed():
    try:
        from server import automation
        return bool(automation.is_armed())
    except Exception:
        return False


def _need_arm():
    if _is_armed():
        return None
    return {"ok": False, "needsArm": True,
            "message": ("Arm automation first (ACT → ARM) — browser clicks and "
                        "typing use the same arm as desktop control.")}


def _check_page():
    if _state["page"] is None:
        return {"ok": False, "needsOpen": True,
                "message": "The AURA browser is not open. Open a URL first."}
    return None


def _launch_error_hint(err):
    s = str(err)
    if "Executable doesn't exist" in s or "playwright install" in s \
            or "BrowserNotFound" in s or "Channel" in s:
        return ("Neither system Chrome nor Playwright's Chromium could start. "
                "Install Google Chrome, or run: `playwright install chromium`.")
    return f"{type(err).__name__}: {err}"


def capabilities():
    """Honest report: installed? open? where?"""
    err = _need_pw()
    if err:
        return {**err, "open": False}
    return {
        "ok": True,
        "available": True,
        "open": _state["page"] is not None,
        "url": _state["url"],
        "title": _state["title"],
        "viewport": dict(_state.get("viewport") or VIEWPORT),
        "headless": _state["headless"],
        "engine": _state["engine"],      # 'chrome' | 'chromium' | 'user-chrome' | None
        "placement": _state.get("placement"),  # 'window' | 'tab' | None
    }


def normalise_url(raw):
    """
    http(s) URL in → URL out. Bare words become a DuckDuckGo search.
    @returns (url|None, error|None)
    """
    u = str(raw or "").strip()
    if not u:
        return None, "Give me a URL or something to search for."
    m = re.match(r"^([a-zA-Z][a-zA-Z0-9+.\-]*):\/\/", u)
    if m:
        if m.group(1).lower() not in ("http", "https"):
            return None, (f"Only http(s) URLs are allowed, "
                          f"not '{m.group(1).lower()}://'.")
        return u, None
    if " " in u or "." not in u:
        return "https://duckduckgo.com/?q=" + quote_plus(u), None
    return "https://" + u, None


def _launch(headless, channel=None):
    pw = sync_playwright().start()
    try:
        kwargs = {"headless": headless}
        if channel:
            kwargs["channel"] = channel    # e.g. system Chrome, no download
        browser = pw.chromium.launch(**kwargs)
        page = browser.new_page(viewport=dict(VIEWPORT))
    except Exception:
        try:
            pw.stop()
        except Exception:
            pass
        raise
    return pw, browser, page


def _goto_locked(target):
    page = _state["page"]
    page.goto(target, wait_until="domcontentloaded", timeout=NAV_TIMEOUT)
    page.wait_for_timeout(SETTLE_MS)
    _state["url"] = page.url
    try:
        _state["title"] = page.title() or ""
    except Exception:
        _state["title"] = ""


def _vp():
    """Live viewport: the owned window is fixed 1280x800; an attached user tab
    keeps whatever size the user's window has (clicks clamp to the truth)."""
    v = _state.get("viewport") or VIEWPORT
    return (int(v.get("width") or VIEWPORT["width"]),
            int(v.get("height") or VIEWPORT["height"]))


def _shot_locked():
    img = _state["page"].screenshot(type="jpeg", quality=70)
    w, h = _vp()
    return {
        "ok": True,
        "image": "data:image/jpeg;base64," + base64.b64encode(img).decode(),
        "width": w,
        "height": h,
        "url": _state["url"],
        "title": _state["title"],
        "engine": _state["engine"],
        "placement": _state.get("placement"),
    }


def _cdp_help(err):
    return ("Tab mode needs your Chrome to allow remote control: quit Chrome, start it once "
            "with `chrome.exe --remote-debugging-port=9222`, then try again. "
            f"(Nothing answered at 127.0.0.1:9222 — {type(err).__name__}.)")


def _attach_tab_locked():
    """Attach to the user's running Chrome and open a NEW tab. Raises on
    failure (caller turns it into the setup instructions)."""
    pw = sync_playwright().start()
    try:
        browser = pw.chromium.connect_over_cdp(CDP_URL)
        contexts = browser.contexts
        ctx = contexts[0] if contexts else browser.new_context()
        page = ctx.new_page()
        try:
            vs = page.viewport_size or {}
            w, h = int(vs.get("width") or 0), int(vs.get("height") or 0)
        except Exception:
            w, h = 0, 0
        if w <= 0 or h <= 0:
            w, h = VIEWPORT["width"], VIEWPORT["height"]
    except Exception:
        try:
            pw.stop()
        except Exception:
            pass
        raise
    _state.update(pw=pw, browser=browser, page=page, headless=False,
                  engine="user-chrome", placement="tab", owned=False,
                  viewport={"width": w, "height": h}, opened_at=time.time())


def browser_open(url, placement=None):
    """Open the browser (if needed) and go to a URL. Returns a screenshot.

    placement: 'window' (default — AURA's own headed window) or 'tab' (a new
    tab in YOUR running Chrome via CDP). 'desktop' is refused honestly —
    Windows exposes no API for it. Asking for a different placement while
    open closes and reopens there.
    """
    want = str(placement or _state.get("placement") or "window").lower().strip()
    if want == "desktop":
        return {"ok": False, "placement": "desktop", "message": _DESKTOP_REFUSAL}
    if want not in PLACEMENTS:
        return {"ok": False,
                "message": f"Unknown browser placement '{want}' (use 'window' or 'tab')."}
    err = _need_pw()
    if err:
        return err
    target, msg = normalise_url(url)
    if not target:
        return {"ok": False, "message": msg}
    with _lock:
        try:
            if _state["page"] is not None and _state.get("placement") != want:
                _close_locked()
            if _state["page"] is None:
                if want == "tab":
                    try:
                        _attach_tab_locked()
                    except Exception as e:
                        return {"ok": False, "needsSetup": True, "placement": "tab",
                                "message": _cdp_help(e)}
                else:
                    # System Chrome first (no download needed), bundled Chromium
                    # next; headed before headless so the user SEES what AURA does.
                    last_err = None
                    for headless, channel in ((False, "chrome"), (False, None),
                                              (True, "chrome"), (True, None)):
                        try:
                            pw, browser, page = _launch(headless, channel)
                        except Exception as e:
                            last_err = e
                            continue
                        _state["headless"] = headless
                        _state["engine"] = "chrome" if channel else "chromium"
                        break
                    else:
                        raise last_err
                    _state.update(pw=pw, browser=browser, page=page,
                                  placement="window", owned=True,
                                  viewport=dict(VIEWPORT), opened_at=time.time())
            _goto_locked(target)
        except Exception as e:
            return {"ok": False, "message": _launch_error_hint(e)}
        out = _shot_locked()
        where = "your Chrome (new tab)" if _state.get("placement") == "tab" \
            else _state["engine"]
        out["message"] = (f"Browser open ({where}): "
                          f"{_state['title'] or _state['url']}")
        return out


def browser_navigate(url):
    """Go somewhere else in the already-open browser."""
    err = _need_pw() or _check_page()
    if err:
        return err
    return browser_open(url)          # open() reuses the existing page


def browser_shot():
    """Screenshot the current page."""
    err = _need_pw() or _check_page()
    if err:
        return err
    with _lock:
        try:
            return _shot_locked()
        except Exception as e:
            return {"ok": False, "message": f"{type(e).__name__}: {e}"}


def _clamp(x, y):
    w, h = _vp()
    return (max(0, min(int(x), w - 1)),
            max(0, min(int(y), h - 1)))


def browser_click(x, y):
    """Click a viewport point. Armed only. Returns a fresh screenshot."""
    err = _need_pw() or _check_page() or _need_arm()
    if err:
        return err
    try:
        cx, cy = _clamp(x, y)
    except (TypeError, ValueError):
        return {"ok": False, "message": "click needs numeric x and y."}
    with _lock:
        try:
            _state["page"].mouse.click(cx, cy)
            _state["page"].wait_for_timeout(SETTLE_MS)
            _state["url"] = _state["page"].url
            out = _shot_locked()
            out["message"] = f"Clicked ({cx}, {cy})."
            return out
        except Exception as e:
            return {"ok": False, "message": f"{type(e).__name__}: {e}"}


def browser_type(text):
    """Type literal text into the focused field. Armed only."""
    err = _need_pw() or _check_page() or _need_arm()
    if err:
        return err
    text = str(text or "")
    if not text:
        return {"ok": False, "message": "type needs text."}
    if len(text) > MAX_TEXT:
        return {"ok": False,
                "message": f"text is {len(text)} chars; limit {MAX_TEXT}."}
    with _lock:
        try:
            _state["page"].keyboard.type(text, delay=10)
            _state["page"].wait_for_timeout(SETTLE_MS)
            out = _shot_locked()
            preview = text if len(text) <= 60 else text[:57] + "..."
            out["message"] = f'Typed "{preview}".'
            return out
        except Exception as e:
            return {"ok": False, "message": f"{type(e).__name__}: {e}"}


def browser_press(key):
    """Press one navigation/edit key (Enter, Tab, Escape…). Armed only."""
    err = _need_pw() or _check_page() or _need_arm()
    if err:
        return err
    key = str(key or "").lower().strip()
    if key not in PRESS_ALLOW:
        return {"ok": False,
                "message": f"key '{key}' is not allowed "
                           f"(allowed: {', '.join(sorted(PRESS_ALLOW))})."}
    with _lock:
        try:
            _state["page"].keyboard.press(key)
            _state["page"].wait_for_timeout(SETTLE_MS)
            out = _shot_locked()
            out["message"] = f"Pressed {key}."
            return out
        except Exception as e:
            return {"ok": False, "message": f"{type(e).__name__}: {e}"}


def _close_locked():
    """Assumes _lock is held. Window mode closes everything; tab mode closes
    ONLY NOVA's tab and disconnects — the user's browser keeps running."""
    if not _state.get("owned", True):
        try:
            if _state["page"] is not None:
                _state["page"].close()
        except Exception:
            pass
    else:
        try:
            if _state["browser"] is not None:
                _state["browser"].close()
        except Exception:
            pass
    try:
        if _state["pw"] is not None:
            _state["pw"].stop()
    except Exception:
        pass
    _state.update(pw=None, browser=None, page=None, headless=None,
                  engine=None, url="", title="", opened_at=0,
                  placement=None, owned=True, viewport=dict(VIEWPORT))


def browser_close():
    """Close the browser and release everything (tab mode: only NOVA's tab)."""
    with _lock:
        page_was_open = _state["page"] is not None
        was_tab = _state.get("placement") == "tab"
        _close_locked()
    if not _HAS_PW:
        return {"ok": False, "available": False, "message": _install_msg()}
    if was_tab:
        msg = ("NOVA's tab closed (your browser left running)." if page_was_open
               else "Browser was already closed.")
    else:
        msg = "Browser closed." if page_was_open else "Browser was already closed."
    return {"ok": True, "open": False, "message": msg}
