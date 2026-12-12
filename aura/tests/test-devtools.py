#!/usr/bin/env python3
"""
AURA :: devtools tests (sitemap + links + recent + timeout + files).
==========================================================================
    python3 tests/test-devtools.py
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="aura-devtools-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "devtools.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server import devtools  # noqa: E402
from persistence.db import db_manager  # noqa: E402

db_manager.initialize()  # migrations create the settings table

P = F = 0


def ok(name, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print("  \x1b[32m✓\x1b[0m " + name)
    else:
        F += 1
        print("  \x1b[31m✗\x1b[0m " + name + ("  \x1b[90m%s\x1b[0m" % detail if detail else ""))


def sec(t):
    print("\n\x1b[36m▸ %s\x1b[0m" % t)


sec("SITEMAP")
pages = devtools.sitemap()
ok("14 pages registered (incl. the Phase 0 archive)", len(pages) == 14, str(len(pages)))
paths = {p["path"] for p in pages}
for want in ("/", "/screen", "/osint", "/games", "/forge", "/models", "/db",
             "/controls", "/phone", "/phase0",
             # registered when the pages were added — they had routes and dock
             # links but no sitemap entry, which is exactly the gap this file
             # never caught because it only checked the pages it already knew.
             "/chat", "/ecosystem", "/studio", "/voice"):
    ok("has %s" % want, want in paths)
# /dev is deliberately absent — the sitemap lives ON /dev, so linking to
# itself is noise. Guard it so it does not creep back.
ok("/dev not listed (you are already on it)", "/dev" not in paths)
ok("shape path+label+icon+flag+on",
   all(all(k in p for k in ("path", "label", "icon", "flag", "on"))
       for p in pages))
ok("unflagged pages always on",
   all(p["on"] for p in pages if not p["flag"]))
try:
    from persistence import feature_flags as _ff
    _ff.set_flag("page.games", False)
    off = [p for p in devtools.sitemap() if p["path"] == "/games"][0]
    ok("flag OFF reflects in sitemap", off["on"] is False)
    _ff.set_flag("page.games", True)
    on = [p for p in devtools.sitemap() if p["path"] == "/games"][0]
    ok("flag ON reflects in sitemap", on["on"] is True)
except Exception as e:
    ok("flag reflection", False, "%s: %s" % (type(e).__name__, e))

sec("PERSONAL LINKS — crud")
ok("starts empty", devtools.list_links() == [])
r = devtools.add_link("  My  board ", "/games/play/abc?q=1")
ok("add internal path", r.get("ok") is True, str(r)[:100])
ok("label collapsed + id assigned",
   r["link"]["label"] == "My board" and len(r["link"]["id"]) == 8)
r2 = devtools.add_link("Docs", "https://example.com/a?b=c")
ok("add https url", r2.get("ok") is True)
ok("list holds 2", len(devtools.list_links()) == 2)
d = devtools.delete_link(r["link"]["id"])
ok("delete ok", d == {"ok": True, "id": r["link"]["id"]}, str(d))
ok("list shrinks", len(devtools.list_links()) == 1)
d2 = devtools.delete_link("deadbeef")
ok("delete missing → not_found", d2.get("code") == "not_found", str(d2))

sec("PERSONAL LINKS — validation")
for bad_url, why in (("javascript:alert(1)", "js scheme"),
                     ("JaVaScRiPt:alert(1)", "mixed-case js"),
                     ("data:text/html,<b>x</b>", "data scheme"),
                     ("file:///etc/passwd", "file scheme"),
                     ("ftp://x/y", "ftp scheme"),
                     ("https://", "no host"),
                     ("//evil.com/x", "protocol-relative"),
                     ("/has space/x", "space"),
                     ("not a url at all", "prose"),
                     ("", "empty"),
                     (None, "none")):
    rr = devtools.add_link("t", bad_url)
    ok("rejects %s" % why, rr.get("code") == "bad_url", str(bad_url)[:40])
ok("rejects empty label",
   devtools.add_link("   ", "/x")["code"] == "bad_label")
ok("label capped at 80",
   devtools.add_link("y" * 200, "/x")["link"]["label"] == "y" * 80)
for i in range(60):
    devtools.add_link("f%d" % i, "/f%d" % i)
ok("shelf caps at 50", len(devtools.list_links()) == 50)
ok("51st → full",
   devtools.add_link("overflow", "/o")["code"] == "full")

sec("RECENT RING")
devtools._RECENT.clear()
devtools.record_hit('127.0.0.1 - - [01/Jan/2026] "GET /games HTTP/1.1" 200 1368')
devtools.record_hit('127.0.0.1 - - [01/Jan/2026] "GET /games/play/abc?q=3 HTTP/1.1" 200 5000')
devtools.record_hit('127.0.0.1 - - [01/Jan/2026] "GET /api/db/memory/episodes HTTP/1.1" 200 99')
devtools.record_hit('127.0.0.1 - - [01/Jan/2026] "GET /favicon.ico HTTP/1.1" 404 0')
devtools.record_hit('garbage with no quotes at all')
rec = devtools.recent()
ok("keeps pages, drops api+favicon+garbage",
   [h["path"] for h in rec] == ["/games/play/abc?q=3", "/games"],
   str(rec)[:120])
ok("newest first", rec[0]["path"].endswith("q=3"))
ok("method + code kept",
   rec[0]["method"] == "GET" and rec[0]["code"] == 200)
for i in range(70):
    devtools.record_hit('"GET /p%d HTTP/1.1" 200 1' % i)
ok("ring caps at 60", len(devtools.recent(limit=999)) == 60)
ok("limit honored", len(devtools.recent(limit=5)) == 5)

sec("OLLAMA TIMEOUT")
ok("default 600", devtools.get_ollama_timeout() == 600)
ok("set 120", devtools.set_ollama_timeout(120) == {"ok": True, "timeoutSec": 120})
ok("get 120", devtools.get_ollama_timeout() == 120)
ok("floor 30", devtools.set_ollama_timeout(5)["timeoutSec"] == 30)
ok("ceiling 3600", devtools.set_ollama_timeout(99999)["timeoutSec"] == 3600)
ok("garbage rejected",
   devtools.set_ollama_timeout("abc")["code"] == "bad_value")

sec("CODE EXPLORER")
_ftmp = tempfile.mkdtemp(prefix="aura-devfiles-")
os.makedirs(os.path.join(_ftmp, "sub"))
open(os.path.join(_ftmp, "a.py"), "w").write("print(1)\n")
open(os.path.join(_ftmp, "sub", "b.txt"), "w").write("hi")
open(os.path.join(_ftmp, "bin.dat"), "wb").write(b"\x00\x01\x02\xff")
os.environ["AURA_DEV_ROOT"] = _ftmp
_fl = devtools.list_files()
ok("lists files recursively",
   {f["path"] for f in _fl["files"]} == {"a.py", "sub/b.txt", "bin.dat"},
   str(_fl)[:150])
ok("read ok", devtools.read_file("sub/b.txt").get("text") == "hi")
ok("binary refused", devtools.read_file("bin.dat")["code"] == "binary")
ok("missing honest", devtools.read_file("nope")["code"] == "not_found")
ok("traversal blocked (read)",
   devtools.read_file("../x")["code"] == "not_found")
ok("write round-trip",
   devtools.write_file("a.py", "print(2)\n")["ok"] is True
   and open(os.path.join(_ftmp, "a.py")).read() == "print(2)\n")
ok("traversal blocked (write)",
   devtools.write_file("../../evil", "x")["code"] == "not_found")
ok("new files refused",
   devtools.write_file("new.txt", "x")["code"] == "not_found")
del os.environ["AURA_DEV_ROOT"]

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
