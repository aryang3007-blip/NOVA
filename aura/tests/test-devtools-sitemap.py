#!/usr/bin/env python3
"""
tests/test-devtools-sitemap.py -- /dev's sitemap must list every page.

The bug this exists to prevent, twice over: a page gets a route in serve.py,
gets a link in the dock, works perfectly — and never appears on /dev, which is
the one screen whose whole job is to say what exists. Four pages were missing
that way (/chat, /ecosystem, /studio, /voice), and the release that added them
said "reachable from the dock" while the sitemap said nothing.

So this does not check a hardcoded list. It PARSES serve.py for page routes and
asserts every one of them is in devtools.PAGES. Add a page, and this fails
until you register it.

Route → sitemap mapping is by primary path, so "/video" and "/routines" (aliases)
do not need their own entries.
"""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def ok(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  \033[32mPASS\033[0m {name}")
    else:
        FAIL += 1
        print(f"  \033[31mFAIL\033[0m {name}" + (f"  [{detail}]" if detail else ""))


def section(t):
    print(f"\n\033[36m-- {t}\033[0m")


from server import devtools as D  # noqa: E402

SERVE = os.path.join(ROOT, "server", "serve.py")
src = open(SERVE, encoding="utf-8").read()

# ── discover the page routes by parsing, not by a hand-kept list ─────────
section("every page route in serve.py is discoverable")
routes = set()
for m in re.finditer(r'if path in \(((?:"[^"]*",?\s*)+)\):', src):
    paths = re.findall(r'"([^"]+)"', m.group(1))
    if not paths:
        continue
    # A page route is one whose paths are all HTML pages (no /api/ prefix).
    if any(p.startswith("/api/") for p in paths):
        continue
    if all(p in ("/favicon.ico", "/favicon.svg", "/favicon.png",
                 "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png")
           for p in paths):
        continue
    routes.add(paths[0].rstrip("/") or "/")

# The root page is served by SimpleHTTPRequestHandler's static fallback
# ("/" -> index.html), not by an explicit `if path in (...)` route, so the
# scan above cannot see it. It is still a page, and it is still in the sitemap.
routes.add("/")

# /dev is deliberately NOT in the sitemap: a page that lists the site should
# not list itself back to itself (commit f07035a made that call on purpose).
# Everything else must be there.
DELIBERATELY_UNLISTED = {"/dev"}

ok("found a plausible number of page routes", len(routes) >= 10, str(len(routes)))
ok("the four pages that were missing are among them",
   {"/chat", "/ecosystem", "/studio", "/voice"} <= routes, str(sorted(routes)))

# ── and every one of them is registered ─────────────────────────────────
section("the sitemap lists all of them")
listed = {p["path"].rstrip("/") or "/" for p in D.sitemap()}
missing = sorted(routes - listed - DELIBERATELY_UNLISTED)
ok("no page route is absent from the sitemap", not missing, "missing: " + ", ".join(missing))
ok("the sitemap invents no page that does not exist",
   not sorted(listed - routes), "extra: " + ", ".join(sorted(listed - routes)))
ok("/dev is deliberately absent from its own sitemap",
   "/dev" not in listed, "a page should not list itself")
ok("the exclusion list is not hiding anything else",
   DELIBERATELY_UNLISTED == {"/dev"}, str(sorted(DELIBERATELY_UNLISTED)))
ok("the sitemap is bigger than it was (13 pages)", len(listed) >= 13, str(len(listed)))

# ── each entry is usable, not just present ──────────────────────────────
section("each entry is actually renderable")
for p in D.sitemap():
    for key in ("path", "label", "icon", "flag", "on"):
        ok(f"{p['path']} has a {key}", key in p, str(p))
    ok(f"{p['path']} label is non-empty", bool(str(p.get("label", "")).strip()))
    ok(f"{p['path']} starts with /", str(p.get("path", "")).startswith("/"))
    ok(f"{p['path']} is marked on", p.get("on") is True, str(p.get("on")))

# ── flags referenced by the sitemap must be real ────────────────────────
section("every flag the sitemap names is a registered feature flag")
try:
    from persistence import feature_flags as ff
    known = {d["id"] for d in ff.defs()}
    named = {p["flag"] for p in D.sitemap() if p["flag"]}
    unknown = sorted(named - known)
    ok("no sitemap entry names an unregistered flag", not unknown,
       "unknown: " + ", ".join(unknown))
    ok("the new pages carry flags", {"page.studio", "page.voice"} <= named,
       str(sorted(named)))
except Exception as e:  # noqa: BLE001
    ok("feature flags are importable", False, str(e))

# ── voice navigation: every page needs a way in ─────────────────────────
# The dock is deliberately small (pages live behind voice navigation -- "open
# the games"), so PAGE_DEFS in command-interpreter.js IS the navigation for
# most of the site. A page missing from it is reachable only by typing a URL.
# /chat and /ecosystem were exactly that.
section("voice navigation covers every page")
_CID = os.path.join(ROOT, "js", "voice", "command-interpreter.js")
_cid_src = open(_CID, encoding="utf-8").read()
import re as _re
_nav = set(_re.findall(r"page:\s*'(/[a-z0-9]*)'", _cid_src))
# Deliberate omissions, each with a reason:
#   /      -- "home" is handled by its own bare-word rule above PAGE_DEFS
#   /phase0 -- a static history document, linked from docs, not a workspace
#   /screen -- has its own richer parser because it can carry a prompt
VOCAL_EXEMPT = {"/", "/phase0", "/screen"}
_unlisted = sorted(listed - _nav - VOCAL_EXEMPT)
ok("every sitemap page has a voice route (or a documented exemption)",
   not _unlisted, "unreachable by voice: " + ", ".join(_unlisted))
ok("chat and ecosystem are voiced", {"/chat", "/ecosystem"} <= _nav, str(sorted(_nav)))
ok("voice nav invents no page that does not exist",
   not sorted(_nav - listed - {"/dev"}),
   "extra: " + ", ".join(sorted(_nav - listed - {"/dev"})))
ok("/screen keeps its own prompt-carrying parser",
   "/screen" not in _nav and "parseLiveNav" in open(
       os.path.join(ROOT, "js", "voice", "command-interpreter.js"), encoding="utf-8").read())

# ── the dev page must actually render the sitemap ───────────────────────
section("dev.html consumes the sitemap")
dev = open(os.path.join(ROOT, "dev.html"), encoding="utf-8").read()
ok("dev.html fetches the sitemap", "/api/dev/sitemap" in dev or "sitemap" in dev.lower())
ok("dev.html has a container for it", "sitemap" in dev.lower())

# ── the OTHER half of the same complaint: release notes must be visible ─
# "i dont see ... the update records" -- VERSION.json is the only source of
# both the version cards and the release-note list on /dev, and the page reads
# it through /api/version. So check the data the page is handed really has the
# current release at the top, with its changes, and that the page renders it.
section("release notes are present and reachable")
import json

_ver = json.load(open(os.path.join(ROOT, "VERSION.json"), encoding="utf-8"))
_rels = _ver.get("releases") or []
ok("VERSION.json has releases", bool(_rels), str(len(_rels)))
ok("the newest release is first", _rels and _rels[0]["version"] == _ver["version"],
   f"first={_rels[0]['version'] if _rels else None} version={_ver.get('version')}")
ok("the newest release carries its change list",
   bool(_rels and _rels[0].get("changes")), str(len(_rels[0].get("changes") or [])) if _rels else "0")
ok("every release has version + codename + date",
   all(r.get("version") and r.get("codename") and r.get("date") for r in _rels))
ok("every change has a kind and text",
   all(c.get("text") and c.get("kind") for r in _rels for c in (r.get("changes") or [])))
ok("the release history is not truncated to one entry", len(_rels) >= 2, str(len(_rels)))

# the current release must actually mention this round of work
_txt = " ".join(c.get("text", "") for c in (_rels[0].get("changes") or [])).lower()
ok("newest release notes mention the sitemap fix", "sitemap" in _txt)
ok("newest release notes mention the Studio", "studio" in _txt)

# and serve.py must hand the whole thing over, not a slice
ok("/api/version serves VERSION.json as-is",
   '"/api/version"' in src and "VERSION.json" in src)
ok("/api/version does not slice the release list",
   not re.search(r'data\["releases"\]\s*=\s*.*\[\s*:\s*\d', src))
# /dev shows VERSION.json.assertions in a card headed ASSERTIONS, so that
# number is a published claim. It had drifted (4839 shown while the battery ran
# 4857). write-status.py now owns it; this asserts the two agree, so a hand
# edit or a skipped battery run is visible instead of quietly published.
try:
    _st = json.load(open(os.path.join(ROOT, "STATUS.json"), encoding="utf-8"))
    _pub = _ver.get("assertions")
    _act = (_st.get("asserts") or {}).get("pass")
    ok("VERSION.json assertions matches the last battery run",
       _pub == _act, f"published {_pub}, battery {_act}")
except Exception as _e:  # noqa: BLE001
    ok("STATUS.json is readable", False, str(_e))

ok("dev.html renders the release list",
   'id="releases"' in dev and "d.releases" in dev)
ok("dev.html renders change items", "r.changes" in dev)

print(f"\n{'=' * 60}")
print(f"PASS {PASS}  FAIL {FAIL}")
print(f"{'=' * 60}")
sys.exit(1 if FAIL else 0)
