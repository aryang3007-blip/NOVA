"""NOVA :: AURA browser tests (fake playwright, real module logic).

Covers: URL normalisation, headed-first/headless-fallback launch, armed-only
touch actions, clamping, key allowlist, and clean close.

    python3 tests/test-screen-browser.py
"""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# ---- fake playwright, injected before the module import ----
calls = []


class _FakeMouse:
    def click(self, x, y):
        calls.append(("click", x, y))


class _FakeKeyboard:
    def type(self, text, delay=0):
        calls.append(("type", text))

    def press(self, key):
        calls.append(("press", key))


class _FakePage:
    def __init__(self):
        self.url = "about:blank"
        self.mouse = _FakeMouse()
        self.keyboard = _FakeKeyboard()
        self.viewport_size = {"width": 1366, "height": 768}

    def close(self):
        calls.append(("page.close",))

    def goto(self, url, wait_until=None, timeout=None):
        calls.append(("goto", url))
        self.url = url

    def wait_for_timeout(self, ms):
        pass

    def title(self):
        return "Fake Page"

    def screenshot(self, type="jpeg", quality=70):  # noqa: A002 - playwright's kwarg
        calls.append(("screenshot",))
        return b"\xff\xd8fakejpegbytes"


class _FakeContext:
    def new_page(self):
        calls.append(("ctx.new_page",))
        return _FakePage()


class _FakeBrowser:
    def __init__(self):
        self.contexts = [_FakeContext()]

    def new_page(self, viewport=None):
        calls.append(("new_page", tuple(sorted((viewport or {}).items()))))
        return _FakePage()

    def close(self):
        calls.append(("browser.close",))


class _FakeChromium:
    fail_headed = False
    fail_chrome = False
    fail_cdp = False

    def launch(self, headless=True, channel=None):
        calls.append(("launch", headless, channel))
        if channel == "chrome" and _FakeChromium.fail_chrome:
            raise Exception("Channel 'chrome': browser not found")
        if not headless and _FakeChromium.fail_headed:
            raise Exception("no display for headed mode")
        return _FakeBrowser()

    def connect_over_cdp(self, url):
        calls.append(("connect_cdp", url))
        if _FakeChromium.fail_cdp:
            raise Exception("connect: connection refused")
        return _FakeBrowser()


class _FakePW:
    def __init__(self):
        self.chromium = _FakeChromium()

    def stop(self):
        calls.append(("pw.stop",))


class _FakeSP:
    def start(self):
        return _FakePW()


def _sync_playwright():
    return _FakeSP()


_pw_mod = types.ModuleType("playwright")
_pw_sub = types.ModuleType("playwright.sync_api")
_pw_sub.sync_playwright = _sync_playwright
_pw_mod.sync_api = _pw_sub
sys.modules["playwright"] = _pw_mod
sys.modules["playwright.sync_api"] = _pw_sub

from server import automation, screen_browser as sb  # noqa: E402

P, F = [], []


def ok(name, cond, detail=""):
    (P if cond else F).append(name)
    if not cond:
        print(f"FAIL: {name} {detail}")


def reset_calls():
    calls.clear()


# 1. capabilities before open
c = sb.capabilities()
ok("capabilities available with playwright", c["available"] is True)
ok("capabilities reports closed", c["open"] is False)

# 2. open normalises a bare domain, tries system Chrome headed first
reset_calls()
r = sb.browser_open("example.com")
ok("open ok", r["ok"] is True, r.get("message"))
ok("open normalises to https", r["url"] == "https://example.com", r.get("url"))
launches = [c for c in calls if c[0] == "launch"]
ok("system Chrome headed tried first", launches[:1] == [("launch", False, "chrome")], launches)
ok("engine reported as chrome", r.get("engine") == "chrome", r.get("engine"))
ok("open returns a jpeg data url",
   str(r.get("image", "")).startswith("data:image/jpeg;base64,"))

# 3. no system Chrome → bundled Chromium headed
sb.browser_close()
_FakeChromium.fail_chrome = True
reset_calls()
r = sb.browser_open("example.org")
launches = [c for c in calls if c[0] == "launch"]
ok("chromium fallback open ok", r["ok"] is True, r.get("message"))
ok("bundled chromium tried after chrome", ("launch", False, None) in launches, launches)
ok("engine reported as chromium", r.get("engine") == "chromium", r.get("engine"))
_FakeChromium.fail_chrome = False

# 3b. no display → headless (Chrome channel still first)
sb.browser_close()
_FakeChromium.fail_headed = True
reset_calls()
r = sb.browser_open("example.net")
launches = [c for c in calls if c[0] == "launch"]
ok("headless fallback open ok", r["ok"] is True, r.get("message"))
ok("headless chrome tried before headless chromium",
   launches[2:] == [("launch", True, "chrome")], launches)
ok("capabilities report headless + engine",
   sb.capabilities()["headless"] is True and sb.capabilities()["engine"] == "chrome")
_FakeChromium.fail_headed = False

# 4. bare words become a search
reset_calls()
r = sb.browser_open("cheap flights to goa")
ok("words become a search",
   (r.get("url") or "").startswith("https://duckduckgo.com/?q="), r.get("url"))

# 5. non-http schemes refused
r = sb.browser_open("file:///etc/passwd")
ok("file:// refused", r["ok"] is False and "http" in r["message"])

# 6. touching needs the arm
automation._state["armed"] = False
reset_calls()
r = sb.browser_click(100, 200)
ok("click without arm refused", r["ok"] is False and r.get("needsArm") is True)
ok("no click reached the page", not [c for c in calls if c[0] == "click"])
r = sb.browser_type("hi")
ok("type without arm refused", r.get("needsArm") is True)

# 7. armed clicks land, clamped to the viewport
automation._state["armed"] = True
automation._state["armed_at"] = __import__("time").time()
reset_calls()
r = sb.browser_click(99999, -5)
ok("click ok", r["ok"] is True, r.get("message"))
ok("click clamped to viewport", ("click", 1279, 0) in calls, calls)
ok("click returns a fresh shot",
   str(r.get("image", "")).startswith("data:image/jpeg;base64,"))

# 8. typing: empty and overlong refused, normal text lands
r = sb.browser_type("")
ok("empty type refused", r["ok"] is False)
r = sb.browser_type("x" * 2001)
ok("overlong type refused", r["ok"] is False and "limit" in r["message"])
reset_calls()
r = sb.browser_type("hello")
ok("type ok", r["ok"] is True and ("type", "hello") in calls, calls)

# 9. press allowlist
r = sb.browser_press("enter")
ok("enter allowed", r["ok"] is True)
r = sb.browser_press("f13")
ok("f13 refused", r["ok"] is False and "allowed" in r["message"])

# 10. shot + navigate reuse the open page
r = sb.browser_shot()
ok("shot ok", r["ok"] is True and "image" in r)
n_launches = len([c for c in calls if c[0] == "launch"])
r = sb.browser_navigate("example.net")
ok("navigate ok", r["ok"] is True and r["url"] == "https://example.net")
ok("navigate reuses the page (no relaunch)",
   len([c for c in calls if c[0] == "launch"]) == n_launches)

# 11. close releases everything
reset_calls()
r = sb.browser_close()
ok("close ok", r["ok"] is True and sb.capabilities()["open"] is False)
ok("browser closed", ("browser.close",) in calls, calls)
ok("playwright stopped", ("pw.stop",) in calls, calls)
r = sb.browser_shot()
ok("shot after close needs open", r.get("needsOpen") is True)
r = sb.browser_close()
ok("double close is fine", r["ok"] is True)

# 12. normalise_url units
u, e = sb.normalise_url("https://a.in/x")
ok("https untouched", u == "https://a.in/x")
u, e = sb.normalise_url("HTTP://A.IN")
ok("http kept", u == "HTTP://A.IN")
u, e = sb.normalise_url("javascript:alert(1)")
ok("javascript: not a url", (u or "").startswith("https://duckduckgo.com"), u)
u, e = sb.normalise_url("")
ok("empty refused", u is None and bool(e))

# 13. placement validation (pure — no playwright needed)
r = sb.browser_open("example.com", "desktop")
ok("desktop placement refused honestly",
   r["ok"] is False and "no API" in r["message"], r.get("message"))
r = sb.browser_open("example.com", "spaceship")
ok("unknown placement refused",
   r["ok"] is False and "Unknown browser placement" in r["message"],
   r.get("message"))

# 14. tab mode: attach to the user's Chrome, open a NEW tab there
sb.browser_close()
reset_calls()
r = sb.browser_open("example.com", "tab")
ok("tab open ok", r["ok"] is True, r.get("message"))
ok("tab attaches over CDP", ("connect_cdp", sb.CDP_URL) in calls, calls)
ok("tab opens a new page in the user context", ("ctx.new_page",) in calls, calls)
ok("no owned window launched for tab mode",
   not [c for c in calls if c[0] == "launch"], calls)
ok("tab engine + placement reported",
   r.get("engine") == "user-chrome" and r.get("placement") == "tab",
   (r.get("engine"), r.get("placement")))
ok("tab keeps the user's viewport",
   r.get("width") == 1366 and r.get("height") == 768,
   (r.get("width"), r.get("height")))
c = sb.capabilities()
ok("capabilities report tab placement",
   c["placement"] == "tab" and c["viewport"] == {"width": 1366, "height": 768},
   (c["placement"], c["viewport"]))

# 15. tab close closes ONLY nova's tab, never the user's browser
reset_calls()
r = sb.browser_close()
ok("tab close ok",
   r["ok"] is True and "left running" in r["message"], r.get("message"))
ok("nova's tab closed", ("page.close",) in calls, calls)
ok("user browser NOT closed", ("browser.close",) not in calls, calls)
ok("placement cleared", sb.capabilities()["placement"] is None)

# 16. Chrome without the debug port → setup instructions, not a crash
_FakeChromium.fail_cdp = True
r = sb.browser_open("example.com", "tab")
ok("cdp failure is honest",
   r["ok"] is False and r.get("needsSetup") is True
   and "remote-debugging-port" in r["message"], r.get("message"))
_FakeChromium.fail_cdp = False

# 17. default stays window; switching placement reopens cleanly
r = sb.browser_open("example.com")
ok("default placement is window", r.get("placement") == "window", r.get("placement"))
reset_calls()
r = sb.browser_open("example.com", "tab")
ok("switch to tab reopens",
   r["ok"] is True and ("connect_cdp", sb.CDP_URL) in calls, r.get("message"))
ok("old window released on switch", ("browser.close",) in calls, calls)
sb.browser_close()
ok("closed after switch", sb.capabilities()["open"] is False)

print(f"test-screen-browser: {len(P)} passed, {len(F)} failed")
sys.exit(1 if F else 0)
