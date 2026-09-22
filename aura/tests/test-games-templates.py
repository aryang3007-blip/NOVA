#!/usr/bin/env python3
"""
AURA :: Game Studio template tests.
====================================
Catalog shape, render markers per game, title escaping, param clamping,
unknown-template honesty, determinism, and node --check on every game's
inline script (skipped only if node is unavailable).

    python3 tests/test-games-templates.py
"""
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.games import studio  # noqa: E402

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


sec("CATALOG")
tpls = studio.templates()
ok("7 templates ship", len(tpls) == 7, str(len(tpls)))
ok("expected ids",
   {t["id"] for t in tpls} == {"snake", "pong", "breakout", "flap",
                               "memory", "mines", "tictactoe"})
shape_ok = all(t.get("name") and t.get("desc") and isinstance(t.get("params"), list)
               for t in tpls)
ok("name + desc + params on all", shape_ok)
for t in tpls:
    names = [s["name"] for s in t["params"]]
    kinds = {s["name"]: s.get("type") for s in t["params"]}
    ok("%s: title+theme lead the spec" % t["id"],
       names[:2] == ["title", "theme"] and kinds["title"] == "str"
       and kinds["theme"] == "enum")

sec("RENDER — shell + markers")
MARKERS = {
    "snake": ("getElementById('g')", "setInterval(step,MS)", "keydown",
              "touchstart", "localStorage"),
    "pong": ("requestAnimationFrame", "mousemove", "First to", "keydown"),
    "breakout": ("bricks.push", "launch", "requestAnimationFrame",
                 "touchmove"),
    "flap": ("pipes.push", "flap()", "requestAnimationFrame", "touchstart"),
    "memory": ("gridTemplateColumns", "EMOJI", "flip", "Solved in"),
    "mines": ("flood", "contextmenu", "flagmode", "Boom!"),
    "tictactoe": ("minimax", "$('board')", "Draw!",
                  "botMove", "aura_ttt"),
}
for t in tpls:
    gid = t["id"]
    try:
        html = studio.render(gid, {})
    except Exception as e:
        ok("%s renders" % gid, False, "%s: %s" % (type(e).__name__, e))
        continue
    ok("%s: doctype + title + script" % gid,
       html.startswith("<!DOCTYPE html>") and "<title>" in html
       and "<script>" in html)
    ok("%s: no unfilled tokens" % gid,
       not re.search(r"\{\{[A-Z_]+\}\}", html))
    missing = [m for m in MARKERS[gid] if m not in html]
    ok("%s: game markers present" % gid, not missing, str(missing[:2]))
    ok("%s: default title = game name" % gid,
       "<h1>%s</h1>" % t["name"] in html)

sec("ESCAPING — titles can't inject")
evil = "<script>alert(1)</script><img src=x onerror=y>"
for gid in ("snake", "memory", "mines", "tictactoe"):
    html = studio.render(gid, {"title": evil})
    ok("%s: evil title escaped" % gid,
       "&lt;script&gt;" in html and "<script>alert" not in html
       and "onerror=y>" not in html, html[html.find("<title>"):][:90])
html = studio.render("pong", {"title": "  spaced   out  "})
ok("title whitespace collapsed", "<h1>spaced out</h1>" in html)
html = studio.render("flap", {"title": "x" * 200})
ok("title capped at 60 chars", "<h1>%s</h1>" % ("x" * 60) in html)

sec("CLAMPING — garbage params degrade, never break")
html = studio.render("snake", {"speed": 99, "theme": "bogus", "zzz": 1})
ok("speed 99 → fastest legal", "MS=60" in html)
html = studio.render("snake", {"speed": -5})
ok("speed -5 → slowest legal", "MS=228" in html)
html = studio.render("snake", {"speed": "fast"})
ok("non-numeric speed → default", "MS=144" in html)
html = studio.render("pong", {"theme": "bogus"})
ok("bogus theme → dark palette", "#0b1020" in html)
html = studio.render("mines", {"size": 99, "mines": 999})
ok("mines clamped to spec", "S=12" in html and "M=40" in html)
from server.games import casual as _casual  # noqa: E402
raw = _casual.render_mines({"title": "t", "theme": "dark", "size": 8,
                            "mines": 100})
ok("board-relative mine cap binds", "M=56" in raw)
html = studio.render("memory", {"pairs": "xx"})
ok("bogus pairs → default 8", "PAIRS=8" in html)

sec("HONESTY + DETERMINISM")
try:
    studio.render("nope", {})
    ok("unknown template raises KeyError", False)
except KeyError as e:
    ok("unknown template raises KeyError", "nope" in str(e), str(e)[:60])
try:
    studio.render(None, {})
    ok("None template raises KeyError", False)
except KeyError:
    ok("None template raises KeyError", True)
a = studio.render("breakout", {"title": "B", "rows": 6})
b = studio.render("breakout", {"title": "B", "rows": 6})
ok("renders are deterministic", a == b)

sec("JS SYNTAX — node --check per game")
node = shutil.which("node")
if not node:
    print("  (node unavailable — syntax gate skipped)")
else:
    for t in tpls:
        gid = t["id"]
        html = studio.render(gid, {"title": "syntax"})
        m = re.search(r"<script>([\s\S]*?)</script>", html)
        p = os.path.join("/tmp", "aura-game-%s.js" % gid)
        with open(p, "w", encoding="utf-8") as f:
            f.write(m.group(1))
        r = subprocess.run([node, "--check", p], capture_output=True,
                           text=True)
        ok("%s: node --check clean" % gid, r.returncode == 0,
           r.stderr.strip()[:160])
        try:
            os.unlink(p)
        except OSError:
            pass

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
