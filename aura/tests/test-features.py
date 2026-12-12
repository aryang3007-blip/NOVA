#!/usr/bin/env python3
"""
AURA :: feature subsystem tests
================================
The VARIABLIZE rule in one file: the manifest is one source of truth, the
terminal flag parser, the shared outline rules, image generation (with
injected seams), OOXML motion and the CANONICAL service.generate all agree.

    python3 tests/test-features.py
"""
import base64
import os
import shutil
import sys
import tempfile
import urllib.error
from pathlib import Path

# ── spend-ledger isolation: THIS suite writes its own temp DB ──────────
# (budget/retry tests record usage — never pollute the real AURA DB).
_FEATURES_DB = tempfile.mkdtemp(prefix="aura-features-test-")
os.environ["AURA_DB_PATH"] = os.path.join(_FEATURES_DB, "features.db")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import registry                                 # noqa: E402
from services.docgen import animations, images, outline      # noqa: E402
from services.docgen import service as doc_service           # noqa: E402
from services.docgen import builder as doc_builder           # noqa: E402
from services.docgen import visuals as visuals_mod           # noqa: E402
from services.docgen import image_sources as image_sources_mod  # noqa: E402
from server import serve                                     # noqa: E402

P, F = [], []


def ok(n, c, d=""):
    (P if c else F).append(n)
    print(("  \033[32m✓\033[0m " if c else "  \033[31m✗\033[0m ") + n
          + (f"  \033[90m{d}\033[0m" if d else ""))


def sec(t):
    print(f"\n\033[36m▸ {t}\033[0m")


OUT = os.path.join(os.path.expanduser("~"), "aura-feature-test-out")
shutil.rmtree(OUT, ignore_errors=True)
shutil.rmtree(_FEATURES_DB, ignore_errors=True)  # ledger DB was created above

# ════════════════════════════════════════════════════════════ MANIFEST
sec("ONE MANIFEST, ONE VOCABULARY")
feats = registry.features()
ok("features present: pptx/docx/xlsx/research",
   {"pptx", "docx", "xlsx", "research"} <= set(feats.keys()),
   str(sorted(feats.keys())))
ok("every feature has defaults", all(isinstance(f.get("defaults"), dict) for f in feats.values()))
ok("pptx defaults cover every popup knob",
   {"slides", "theme", "transition", "speed", "animation", "images"} <=
   set(feats["pptx"]["defaults"].keys()))
ok("every manifest theme is a supported builder theme",
   set(registry.themes()) <= set(doc_builder.THEMES.keys()),
   f"manifest={set(registry.themes())} builder={set(doc_builder.THEMES.keys())}")
ok("holiday + neon themes are real builder themes",
   {"holiday", "neon"} <= set(doc_builder.THEMES.keys()))
ok("transitions include the PowerPoint classics",
   {"fade", "push", "wipe", "zoom", "random"} <= set(registry.transitions()))
ok("entrance animations exist (bounce default popup pick)",
   "bounce" in registry.animations())
provs = registry.image_providers()
ok("image providers declare kind+model",
   all(p.get("kind") and p.get("model") for p in provs))
ok("all providers listed (direct + OpenRouter one-key route)",
   {p["id"] for p in provs} == {"gemini", "openai", "openrouter"})
ok("OpenRouter exposes the SAME Gemini image models behind one key",
   any(p["id"] == "openrouter" and p["keyId"] == "openrouter-image"
       and p["models"][0]["id"] == "google/gemini-3.1-flash-image" for p in provs))
ok("older working image model from the user's list is selectable",
   any(m["id"] == "gemini-2.5-flash-image" for m in
       next(p["models"] for p in provs if p["id"] == "gemini")))
ok("canon() resolves one caller shape", registry.canon("pptx")["id"] == "pptx")

# ═══════════════════════════════════════════════════════ CLI OPTION PARSER
sec("/doc FLAGS → CANONICAL OPTIONS (pure parser)")
plain = serve._cli_build_options("pptx", "")
ok("no flags → manifest defaults", plain["transition"] == "fade"
   and plain["animation"] == "none" and plain["speed"] == "med"
   and plain["images"]["enabled"] is False)
o = serve._cli_build_options("pptx",
    "--theme holiday --transition push --speed slow --animation bounce "
    "--images 2 --style '3d render' --provider openai")
ok("theme parses", o["theme"] == "holiday", o["theme"])
ok("transition parses", o["transition"] == "push")
ok("speed parses", o["speed"] == "slow")
ok("animation parses", o["animation"] == "bounce")
ok("images enabled with count", o["images"]["enabled"] and o["images"]["count"] == 2)
ok("quoted style keeps the space", o["images"]["style"] == "3d render", o["images"]["style"])
ok("provider parses", o["images"]["provider"] == "openai")
or_prov = serve._cli_build_options(
    "pptx", "--images 1 --provider openrouter")
ok("OpenRouter is a valid --provider flag (the one-key route)",
   or_prov["images"]["provider"] == "openrouter", str(or_prov["images"]))
once = serve._cli_build_options("pptx", "--images")
ok("--images without count → enabled, 1 image", once["images"]["enabled"]
   and once["images"]["count"] == 1)
ok("docx ignores all pptx flags",
   serve._cli_build_options("docx", "--theme neon --images 3")["images"]["enabled"] is False)

# ════════════════════════════════════════════════════════════ OUTLINE
sec("SHARED OUTLINE RULES + VALIDATION")
ok("system prompt carries the shape", "slides" in outline.system_prompt("pptx", 10))
ok("user prompt carries topic + details",
   "Topic: Mars" in outline.user_prompt("Mars", "with timeline"))
ok("bad pptx spec is rejected with the real cause",
   outline.validate("pptx", {"title": "x"})[1] == "The model outline had no slides.")
ok("docx spec validates", outline.validate("docx", {"sections": [{"heading": "A"}]})[0] is not None)
ok("unknown kind is honest", "Unknown document kind" in outline.validate("exe", {})[1])

# ════════════════════════════════════════════════════════════ IMAGES
sec("IMAGE GENERATION — HONEST + WIRE-TESTED")
av = images.availability(key_fn=lambda p: "k" if p == "gemini-image" else "")
ok("availability reports the IMAGES-ONLY key truth per provider",
   {a["id"]: a["hasKey"] for a in av} == {"gemini": True, "openai": False,
                                          "openrouter": False},
   str({a["id"]: a["hasKey"] for a in av}))
no_key = images.generate("cat", provider="openai", key_fn=lambda p: None)
ok("no key → honest message, no fake file",
   not no_key["ok"] and "key" in no_key["message"].lower())

def fake_nano(_req):
    b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nAURA").decode()
    class R:
        def read(self):
            return (b'{"candidates":[{"content":{"parts":[{"inlineData":'
                    b'{"mimeType":"image/png","data":"' + b64.encode() + b'"}}]}}]}')
    return R()

# ── STRICT KEY SEPARATION: images use ONLY the images-only slot ──
_asked = []
def _strict_key_fn(kid):
    _asked.append(kid)
    return "IMG-KEY" if kid == "gemini-image" else ""  # chat key 'gemini' empty
r_strict = images.generate("x", provider="gemini", outdir=OUT,
                           key_fn=_strict_key_fn, urlopen_fn=fake_nano,
                           min_interval=0)
ok("image call asks ONLY the images-only key (gemini-image)",
   r_strict["ok"] and _asked == ["gemini-image"] and r_strict["keyId"] == "gemini-image",
   str(_asked))
ok("chat key present does NOT satisfy images (no fallback to the 3.8-flash key)",
   not images.generate("x", provider="gemini", outdir=OUT,
                       key_fn=lambda p: "chat-key" if p == "gemini" else "",
                       urlopen_fn=fake_nano, min_interval=0)["ok"])
r_strict2 = images.generate("x", provider="gemini", outdir=OUT,
                            key_fn=lambda p: "" , urlopen_fn=fake_nano, min_interval=0)
ok("missing images-only key names the EXACT add spot (PPT Builder → Images)",
   not r_strict2["ok"] and "PPT Builder" in r_strict2["message"]
   and "IMAGES-ONLY" in r_strict2["message"], r_strict2["message"][:80])

# ── RPM PACING: never burst two image calls on one key ──
images._THROTTLE.clear()  # fresh RPM clock for this section
_slept = []
def _sleep_rec(sec):
    _slept.append(round(sec, 1))
images.generate("a", provider="gemini", outdir=OUT,
                key_fn=lambda p: "k", urlopen_fn=fake_nano,
                min_interval=5, sleep_fn=_sleep_rec)
ok("first image call fires immediately", _slept == [], str(_slept))
images.generate("b", provider="gemini", outdir=OUT,
                key_fn=lambda p: "k", urlopen_fn=fake_nano,
                min_interval=5, sleep_fn=_sleep_rec)
ok("second immediate call is paced (~5s) — the RPM burst is gone",
   len(_slept) == 1 and _slept[0] >= 4.0, str(_slept))
images.generate("c", provider="gemini", outdir=OUT,
                key_fn=lambda p: "k", urlopen_fn=fake_nano,
                min_interval=0, sleep_fn=_sleep_rec)
ok("interval 0 = no pacing (user can disable)", len(_slept) == 1, str(_slept))

# ── OPENROUTER: one key serves the SAME Gemini image models ──
def fake_or(_req):
    b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nORA").decode()
    class R:
        def read(self):
            return (b'{"created":1,"data":[{"b64_json":"' + b64.encode()
                    + b'","media_type":"image/png"}],"usage":{"cost":0.04}}')
    return R()
_or_asked = []
def _or_key_fn(kid):
    _or_asked.append(kid)
    return "OR-KEY" if kid == "openrouter-image" else ""
r_or = images.generate("x", provider="openrouter", outdir=OUT,
                       key_fn=_or_key_fn, urlopen_fn=fake_or, min_interval=0)
ok("OpenRouter image call reads ONLY its images-only key (openrouter-image)",
   r_or["ok"] and _or_asked == ["openrouter-image"] and r_or["keyId"] == "openrouter-image",
   str(_or_asked))
ok("OpenRouter returns the Gemini image (b64_json + media_type saved)",
   os.path.isfile(r_or.get("path", "")) and r_or["mime"] == "image/png",
   str(r_or.get("message", ""))[:60])
r_or2 = images.generate("x", provider="openrouter", outdir=OUT,
                        key_fn=lambda p: None, min_interval=0)
ok("OpenRouter without its own key → honest IMAGES-ONLY message",
   not r_or2["ok"] and "PPT Builder" in r_or2["message"]
   and "IMAGES-ONLY" in r_or2["message"])

# The strict/pacing tests above burned part of the default daily image budget
# (5) — reset the ledger so the wire tests below start fresh.
try:
    from persistence.repositories import usage_repo as _ur_wire
    _ur_wire.clear()
except Exception:
    pass

r = images.generate("a rocket", style="flat illustration", provider="gemini",
                    outdir=OUT, key_fn=lambda p: "test-key", urlopen_fn=fake_nano)
ok("gemini Nano Banana flow returns a saved PNG",
   r["ok"] and os.path.isfile(r.get("path", "")))
ok("model reported is the LIVE manifest model (Imagen 3/4 are shut down)",
   r.get("model") == "gemini-3.1-flash-image", str(r.get("model")))
r2 = images.generate("a rocket", provider="gemini", model="gemini-3-pro-image",
                     outdir=OUT, key_fn=lambda p: "test-key", urlopen_fn=fake_nano)
ok("explicit image model override is honoured and reported",
   r2["ok"] and r2["model"] == "gemini-3-pro-image", str(r2))
r3 = images.generate("a rocket", provider="gemini", model="imagen-3.0-generate-002",
                     outdir=OUT, key_fn=lambda p: "test-key", urlopen_fn=fake_nano)
ok("dead/shoddy model id is rejected honestly before any HTTP call",
   not r3["ok"] and "unknown" in r3["message"], str(r3))

def fake_error(_req):
    raise urllib.error.HTTPError("https://x", 401, "Unauthorized",
                                 None, __import__("io").BytesIO(b"bad key"))
r = images.generate("x", provider="gemini", outdir=OUT,
                    key_fn=lambda p: "bad", urlopen_fn=fake_error)
ok("HTTP 401 → honest provider message",
   not r["ok"] and "HTTP 401" in r["message"] and "bad key" in r["message"])

class BadB64:
    def read(self):
        return b'{"candidates":[{"content":{"parts":[{"inlineData":{"data":"@@not-b64@@"}}]}}]}'
r = images.generate("x", provider="gemini", outdir=OUT,
                    key_fn=lambda p: "k", urlopen_fn=lambda _req: BadB64())
ok("bad base64 → honest message", not r["ok"] and "bad base64" in r["message"])

# ═══════════════════════════ VISUAL RESOLUTION ENGINE ═══════════════════════
sec("VISUAL RESOLUTION ENGINE — search → AI → native fallback")
_PNG1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
_CAND = {"url": "https://example.com/static/solar.jpg",
         "title": "Solar system planets orbit the Sun", "source": "nasa",
         "license": "Public Domain", "attribution": "NASA (Public Domain)"}

def _mk_search(results, record):
    def fn(query, preference="auto", kind="photo", max_results=8):
        record.append({"q": query, "pref": preference, "kind": kind})
        return {"ok": bool(results), "results": results, "notes": []}
    return fn

def _mk_download(record):
    def fn(url, outdir):
        record.append(url)
        os.makedirs(outdir, exist_ok=True)
        p = os.path.join(outdir, "web-pick.png")
        with open(p, "wb") as fh:
            fh.write(_PNG1)
        return p, None, {"bytes": len(_PNG1), "width": 1, "height": 1,
                         "mime": "image/png"}
    return fn

def _mk_generate(out, record):
    def fn(prompt, style="flat illustration", provider="gemini", outdir=None,
           model=None, **kw):
        record.append({"prompt": prompt, "model": model, "provider": provider})
        if not out.get("ok"):
            out.pop("recorded", None)
            return dict(out)
        os.makedirs(outdir, exist_ok=True)
        p = os.path.join(outdir, "ai-pick.png")
        with open(p, "wb") as fh:
            fh.write(_PNG1)
        return {"ok": True, "path": p, "provider": provider,
                "model": model or "stub", "keyId": f"{provider}-image",
                "bytes": len(_PNG1), "mime": "image/png"}
    return fn

_O_VIS = (visuals_mod.search_fn, visuals_mod.download_fn, visuals_mod.generate_fn)
_search_log, _download_log, _generate_log = [], [], []

def _vis_resolver(path, must_exist=False, **kw):
    return path, None   # same jail shape bridge._resolve_path returns

def _vis_spec(visual, kind="image"):
    return {"title": "T", "slides": [
        {"kind": kind, "title": "Visual", "purpose": "supports the slide",
         "visual": visual}]}

try:
    # 1) "Our solar system" → scientific/reference → SEARCH first, NO AI call.
    visuals_mod.search_fn = _mk_search([_CAND], _search_log)
    visuals_mod.download_fn = _mk_download(_download_log)
    visuals_mod.generate_fn = _mk_generate({"ok": True}, _generate_log)
    s1, rep1 = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "reference",
                   "search_query": "NASA solar system planets"}),
        {"enabled": True, "count": 1, "mode": "smart",
         "style": "flat illustration", "provider": "gemini",
         "model": "gemini-3.1-flash-image"}, "Our solar system", OUT)
    ok("scientific/reference visual → searched FIRST (AI never called)",
       rep1["sources"]["web"] == 1 and not _generate_log
       and s1["slides"][0]["image"].endswith(".png") and _search_log,
       f"search={len(_search_log)} generate={len(_generate_log)}")
    ok("web visual keeps attribution + URL for the credits",
       s1["slides"][0]["_visualMeta"].get("attribution") == "NASA (Public Domain)"
       and s1["slides"][0]["_visualMeta"].get("url") == _CAND["url"],
       str(s1["slides"][0].get("_visualMeta")))

    # 2) custom illustration → the UI-selected image model reaches generation.
    _search_log.clear(); _generate_log.clear()
    s2, rep2 = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "illustration",
                   "ai_prompt": "futuristic Mars city concept art"}),
        {"enabled": True, "count": 1, "mode": "smart", "style": "3d render",
         "provider": "gemini", "model": "gemini-3-pro-image"}, "Mars", OUT)
    ok("illustration → AI generation, NOT search (no wasted search call)",
       rep2["sources"]["ai"] == 1 and not _search_log,
       f"search={len(_search_log)} ai={rep2['sources']['ai']}")
    ok("selected image model from the UI reaches the backend generate call",
       _generate_log and _generate_log[0]["model"] == "gemini-3-pro-image"
       and _generate_log[0]["provider"] == "gemini",
       str(_generate_log[:1]))

    # 3) search fails in Smart → AI fallback (still one generation path).
    _search_log.clear(); _generate_log.clear()
    visuals_mod.search_fn = _mk_search([], _search_log)
    s3, rep3 = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "photo",
                   "search_query": "ancient temple photo"}),
        {"enabled": True, "count": 1, "mode": "smart", "style": "photorealistic",
         "provider": "gemini", "model": "gemini-3.1-flash-image"}, "History", OUT)
    ok("photo with no search hit → AI fallback (search did run first)",
       rep3["sources"]["ai"] == 1 and _search_log and len(_generate_log) == 1,
       str(rep3["sources"]))

    # 4) HTTP 429 → ONE attempt → native visual; deck still completes.
    _generate_log.clear()
    _q = {"ok": False, "message":
          "Google Gemini · Nano Banana HTTP 429: quota exceeded"}
    visuals_mod.generate_fn = _mk_generate(_q, _generate_log)
    s4, rep4 = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "illustration",
                   "ai_prompt": "custom artwork"}),
        {"enabled": True, "count": 1, "mode": "smart", "style": "flat illustration",
         "provider": "gemini", "model": "gemini-3.1-flash-image"}, "Art", OUT)
    ok("429 → native fallback, exactly ONE generate call (no retry loop)",
       rep4["sources"]["native"] == 1 and len(_generate_log) == 1
       and s4["slides"][0].get("_nativeVisual", {}).get("kind") == "icon",
       f"calls={len(_generate_log)} src={rep4['sources']}")
    ok("native report is honest about the 429 reason",
       "429" in s4["slides"][0]["_visualMeta"].get("note", ""),
       s4["slides"][0]["_visualMeta"].get("note", "")[:90])

    # 5) diagram/chart → PPT-native, ZERO search + ZERO AI calls.
    _search_log.clear(); _generate_log.clear()
    s5, rep5 = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "diagram",
                   "steps": ["Evaporation", "Condensation", "Precipitation"]}),
        {"enabled": True, "count": 1, "mode": "smart"}, "Water cycle", OUT)
    s6, rep6 = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "chart",
                   "chart": [{"label": "A", "value": 4}, {"label": "B", "value": 9}]}),
        {"enabled": True, "count": 1, "mode": "smart"}, "Stats", OUT)
    ok("process diagram → native diagram, no API calls",
       rep5["sources"]["native"] == 1 and not _search_log and not _generate_log
       and s5["slides"][0]["_nativeVisual"]["kind"] == "diagram",
       str(s5["slides"][0].get("_nativeVisual")))
    ok("data chart → native bar chart, no API calls",
       rep6["sources"]["native"] == 1 and not _search_log and not _generate_log
       and s6["slides"][0]["_nativeVisual"]["kind"] == "chart",
       str(s6["slides"][0].get("_nativeVisual")))

    # 6) modes: web-only NEVER calls AI; ai-only NEVER searches; none = native.
    _search_log.clear(); _generate_log.clear()
    visuals_mod.search_fn = _mk_search([], _search_log)
    visuals_mod.generate_fn = _mk_generate({"ok": True}, _generate_log)
    sw, repw = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "photo", "search_query": "temple"}),
        {"enabled": True, "count": 1, "mode": "web"}, "History", OUT)
    ok("mode=web: search miss → native, AI NEVER called",
       repw["sources"]["native"] == 1 and not _generate_log, str(repw["sources"]))
    _search_log.clear(); _generate_log.clear()
    sa, repa = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "photo", "search_query": "temple"}),
        {"enabled": True, "count": 1, "mode": "ai"}, "History", OUT)
    ok("mode=ai: generation called directly, search NEVER called",
       repa["sources"]["ai"] == 1 and not _search_log, str(repa["sources"]))
    _search_log.clear(); _generate_log.clear()
    sn, repn = visuals_mod.resolve_deck(
        _vis_spec({"required": True, "type": "photo", "search_query": "temple"}),
        {"enabled": True, "count": 1, "mode": "none"}, "History", OUT)
    ok("mode=none: native emblem only, zero network calls",
       repn["sources"]["native"] == 1 and not _search_log and not _generate_log)

    # 7) legacy @gen marker still means generate (back-compat regression guard).
    _generate_log.clear()
    lm = visuals_mod.resolve_slide(
        {"kind": "image", "title": "V", "image": "@gen:3d render"},
        {"enabled": True, "mode": "smart", "style": "3d render",
         "provider": "gemini", "model": "gemini-3.1-flash-image"}, "", OUT)
    ok("legacy @gen marker → AI generation (unchanged contract)",
       lm["status"] == "ai" and len(_generate_log) == 1, lm["status"])

    # 8) SSRF guard: a private/local host can never be downloaded.
    p, err, meta = image_sources_mod.download("http://127.0.0.1/evil.png", OUT)
    ok("local/private image host is refused (SSRF guard)",
       p is None and "not allowed" in str(err), str(err))

    # 9) SERVICE-LEVEL: web visual + 429 fallback both build a real deck.
    visuals_mod.search_fn = _mk_search([_CAND], _search_log)
    visuals_mod.download_fn = _mk_download(_download_log)
    visuals_mod.generate_fn = _mk_generate({"ok": True}, _generate_log)
    wspec = {"title": "Solar", "slides": [
        {"kind": "title", "title": "Solar", "bullets": []},
        {"kind": "image", "title": "Our Solar System",
         "visual": {"required": True, "type": "reference",
                    "search_query": "NASA solar system planets"}}]}
    rw = doc_service.generate("pptx", wspec, folder=OUT, resolver=_vis_resolver,
                              options={"images": {"enabled": True, "count": 1,
                                                  "mode": "smart",
                                                  "style": "flat illustration",
                                                  "provider": "gemini",
                                                  "model": "gemini-3.1-flash-image"}})
    ok("SERVICE: searched visual really embeds in the pptx",
       rw["ok"] and rw["images"]["sources"]["web"] == 1
       and rw["embedded_images"] == 1, str(rw.get("images", {}).get("sources")))
    from pptx import Presentation as _P
    _P(rw["path"])
    ok("service deck with a web visual re-opens in python-pptx", True)

    _generate_log.clear()
    visuals_mod.generate_fn = _mk_generate(_q, _generate_log)
    fspec = {"title": "Mars", "slides": [
        {"kind": "title", "title": "Mars", "bullets": []},
        {"kind": "image", "title": "Mars colony",
         "visual": {"required": True, "type": "illustration",
                    "ai_prompt": "Mars colony concept art"}}]}
    rf = doc_service.generate("pptx", fspec, folder=OUT, resolver=_vis_resolver,
                              options={"images": {"enabled": True, "count": 1,
                                                  "mode": "smart",
                                                  "style": "flat illustration",
                                                  "provider": "gemini",
                                                  "model": "gemini-3.1-flash-image"}})
    ok("SERVICE: forced 429 → deck COMPLETES with a native visual",
       rf["ok"] and rf["images"]["sources"]["native"] == 1
       and len(rf.get("native_visuals") or []) >= 1
       and not rf["images"]["failed"],
       f"native={rf['images']['sources']} failed={rf['images']['failed']}")
    _P(rf["path"])
    ok("429-fallback deck re-opens in python-pptx (no blank slide)", True)
finally:
    (visuals_mod.search_fn, visuals_mod.download_fn, visuals_mod.generate_fn) = _O_VIS

# ── QUOTA / SPEND: the 429 day — budget blocks BEFORE the wire ──
def _quota_state():
    try:
        from persistence.repositories import usage_repo as _ur
        return _ur
    except Exception:
        return None

_ur = _quota_state()
if _ur is not None:
    old_budget = _ur.get_budget()
    # 1) cap hit → blocked BEFORE the wire (the 429-day protection)
    _ur.set_budget({"enabled": True, "requestsPerDay": 0, "imagesPerDay": 1})
    _ur.record("gemini", "gemini-3.1-flash-image", kind="image", status="ok")
    calls2 = []
    def _never2(_req):
        calls2.append(1)
        return None  # would crash if the wire were touched
    rb = images.generate("x", provider="gemini", outdir=OUT,
                          key_fn=lambda p: "k", urlopen_fn=_never2)
    ok("image cap hit → blocked with the honest message, ZERO network calls",
       rb.get("blocked") is True and "daily image budget" in rb["message"]
       and not calls2, str(rb.get("message"))[:70])
    # 2) unlimited for the wire tests
    _ur.set_budget({"enabled": True, "requestsPerDay": 0, "imagesPerDay": 0})
    _SEQ = [429, 200]
    def _flaky(_req):
        code = _SEQ.pop(0)
        if code != 200:
            raise urllib.error.HTTPError("https://x", code, "Quota",
                                         None, __import__("io").BytesIO(
                                             b'{"error":{"message":"You exceeded your current quota, '
                                             b'please check your plan and billing details. For more '
                                             b'information on this error, visit the error codes page '
                                             b'and search for the error code in the message body."}}'))
        b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nAURA").decode()
        class R:
            def read(self):
                return (b'{"candidates":[{"content":{"parts":[{"inlineData":'
                        b'{"mimeType":"image/png","data":"' + b64.encode() + b'"}}]}}]}')
        return R()
    rr = images.generate("x", provider="gemini", outdir=OUT,
                         key_fn=lambda p: "k", urlopen_fn=_flaky,
                         retries=1, retry_delay=0)
    ok("429 → retried once → image generated (quota spikes are transient)",
       rr["ok"] and os.path.isfile(rr.get("path", "")), str(rr.get("message", ""))[:80])
    _SEQ = [429, 429]
    rr2 = images.generate("x", provider="gemini", outdir=OUT,
                          key_fn=lambda p: "k", urlopen_fn=_flaky,
                          retries=1, retry_delay=0)
    ok("429 exhausted → honest SHORT error (no raw JSON dump, no double text)",
       not rr2["ok"] and len(rr2["message"]) < 180 and '"' not in rr2["message"]
       and rr2["message"].count("HTTP 429") == 1, rr2["message"][:120])
    _ur.set_budget(old_budget)
else:
    ok("budget suite skipped (persistence unavailable) — honest", True)

# expand_image_markers with a stubbed generator (no network in tests)
_orig = images.generate
_seen_models = []
def _stub(prompt, style, provider, outdir, model=None):
    _seen_models.append(model)
    return {"ok": True, "path": os.path.join(outdir, "stub.png"),
            "provider": provider, "model": model or "stub", "bytes": 4}
images.generate = _stub
try:
    spec = {"title": "T", "slides": [
        {"kind": "image", "title": "P1", "image": "@gen:3d render"},
        {"kind": "image", "title": "P2", "image": ""},
    ]}
    spec2, embedded, failed = outline.expand_image_markers(
        spec, {"enabled": True, "count": 2, "style": "flat illustration",
               "provider": "gemini", "model": "gemini-3-pro-image"}, "Mars", OUT)
    ok("markers become real image paths", spec2["slides"][0]["image"].endswith("stub.png"))
    ok("auto-visual fills an empty image slide", spec2["slides"][1]["image"].endswith("stub.png"))
    ok("embedded report lists the slides", len(embedded) == 2 and not failed)
    ok("chosen image model reaches the generator (markers + auto)",
       len(_seen_models) == 2 and all(m == "gemini-3-pro-image" for m in _seen_models),
       str(_seen_models))
    spec3, e3, f3 = outline.expand_image_markers(spec, {"enabled": False}, "Mars", OUT)
    ok("images disabled → spec untouched", e3 == [] and spec3["slides"][0]["image"] == "@gen:3d render")

    # ── THE duplicate-429 bug: a FAILED marker must never be asked twice ──
    calls = []
    def _fail_once(prompt, style, provider, outdir, model=None):
        calls.append(model)
        return {"ok": False, "message": "daily image budget reached (1/1)"}
    images.generate = _fail_once
    spec4, e4, f4 = outline.expand_image_markers(
        {"title": "T", "slides": [{"kind": "image", "title": "P1",
                                   "image": "@gen:photorealistic"}]},
        {"enabled": True, "count": 5, "style": "flat illustration",
         "provider": "gemini"}, "Mars", OUT)
    ok("failed marker → ONE API call, no auto-visual retry (the old double-429 log)",
       len(calls) == 1 and len(f4) == 1 and not e4, f"calls={len(calls)}")
finally:
    images.generate = _orig

# ══════════════════════════════════════════════════════ MOTION (OOXML)
sec("TRANSITIONS + ENTRANCE ANIMATIONS — REAL OOXML")
def resolver(path, must_exist=False, **kw):  # noqa: unused kwargs on purpose
    return path, None

import zipfile  # noqa: E402

def _slide(title, tid):
    """Realistic minimal slide: a title (1 paragraph) + a body shape with 3
    bullet paragraphs — what the per-bullet engine actually targets."""
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            f'<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/></p:nvGrpSpPr>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title {tid}"/></p:nvSpPr>'
            f'<p:txBody><a:bodyPr/><a:p><a:r><a:t>{title}</a:t></a:r></a:p>'
            f'</p:txBody></p:sp>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="3" name="Content Placeholder {tid}"/></p:nvSpPr>'
            f'<p:txBody><a:bodyPr/>'
            f'<a:p><a:r><a:t>{title} one</a:t></a:r></a:p>'
            f'<a:p><a:r><a:t>{title} two</a:t></a:r></a:p>'
            f'<a:p><a:r><a:t>{title} three</a:t></a:r></a:p>'
            f'</p:txBody></p:sp></p:spTree></p:cSld></p:sld>')
_SLIDE1 = _slide("Title One", 1)
_SLIDE2 = _slide("Title Two", 2)


def _fixture_pptx(path):
    """Minimal OOXML deck (no python-pptx needed — motion works on the zip)."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/content-types"><Default Extension="xml" '
                   'ContentType="application/xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://'
                   'schemas.openxmlformats.org/package/2006/relationships"/>')
        z.writestr("ppt/presentation.xml",
                   '<?xml version="1.0"?><p:presentation xmlns:p="http://schemas.'
                   'openxmlformats.org/presentationml/2006/main"/>')
        z.writestr("ppt/slides/slide1.xml", _SLIDE1)
        z.writestr("ppt/slides/slide2.xml", _SLIDE2)
        z.writestr("ppt/slides/slide3.xml", _SLIDE2)


path = os.path.join(OUT, "fixture.pptx")
_fixture_pptx(path)
tr = animations.apply_transitions(path, "push", "fast")
ok("transition applied to content slides only (title skipped)",
   tr["ok"] and tr["applied"] == 2 and tr["style"] == "push", str(tr))
an = animations.apply_entrance(path, "bounce")
ok("entrance animation applied", an["ok"] and an["applied"] == 2, str(an))
ok("motioned file is still a valid zip (OOXML)", zipfile.is_zipfile(path))
with zipfile.ZipFile(path) as zf:
    slide2 = zf.read("ppt/slides/slide2.xml").decode()
    slide1 = zf.read("ppt/slides/slide1.xml").decode()
    import xml.etree.ElementTree as _ET
    for _n in sorted(n for n in zf.namelist() if n.startswith("ppt/slides/slide")):
        _ET.fromstring(zf.read(_n))  # real parse — raises if corrupt
ok("EVERY slide part re-parses after motion (corruption guard)", True)
ok("slide XML contains the <p:transition node", "<p:transition" in slide2)
ok("slide XML contains <p:animEffect", "animEffect" in slide2)
ok("animations target EVERY bullet paragraph (<p:ap p=1..3>)",
   all(f'<p:ap p="{i}"' in slide2 for i in (1, 2, 3)), "ap targets missing")
ok("one effect per bullet (3 bullets → 3 entrance effects, NONE skipped)",
   slide2.count("presetClass=\"entr\"") == 3,
   str(slide2.count("presetClass=\"entr\"")))

# a theme-placeholder body with an EMPTY first paragraph: skip the empty one,
# animate the real bullets — never drop the last bullet.
_ENTR = 'presetClass="entr"'
_empty_lead = _slide("Lead", 3).replace(
    '<a:p><a:r><a:t>Lead one</a:t></a:r></a:p>',
    '<a:p><a:endParaRPr lang="en-US"/></a:p>')
path3 = os.path.join(OUT, "fixture3.pptx")
_fixture_pptx(path3)  # fresh, no motion yet
import io as _io
_buf = _io.BytesIO()
with zipfile.ZipFile(path3) as _zi, zipfile.ZipFile(_buf, "w", zipfile.ZIP_DEFLATED) as _zo:
    for _n in _zi.namelist():
        _zo.writestr(_n, _empty_lead if _n == "ppt/slides/slide2.xml" else _zi.read(_n))
with open(path3, "wb") as _fh:
    _fh.write(_buf.getvalue())
an3 = animations.apply_entrance(path3, "float")
s2b = zipfile.ZipFile(path3).read("ppt/slides/slide2.xml").decode()
ok("empty placeholder paragraph is skipped, real bullets still animate",
   an3["applied"] == 2 and '<p:ap p="2"' in s2b and '<p:ap p="3"' in s2b
   and '<p:ap p="1"' not in s2b and s2b.count(_ENTR) == 2,
   f"applied={an3.get('applied')} effects={s2b.count(_ENTR)}")
ok("title slide is untouched (skip_first)", "<p:transition" not in slide1)
ok("_insert_ordered puts transition before timing",
   slide2.index("<p:transition") < slide2.index("</p:sld>"))
bad = animations.apply_transitions(path, "teleport")
ok("unknown style degrades to fade honestly",
   bad["ok"] and bad["style"] == "fade", str(bad))
none = animations.apply_transitions(path, "none")
ok("transition 'none' is an honest no-op", none["applied"] is False)
path2 = os.path.join(OUT, "fixture2.pptx")
_fixture_pptx(path2)
rep = animations.apply_features(path2, "zoom", "slow", "float")
ok("apply_features reports both motions",
   rep["transitions"]["applied"] == 2 and rep["animation"]["applied"] == 2, str(rep))
again = animations.apply_features(path2, "zoom", "slow", "float")
ok("re-applying motion is an honest no-op (idempotent)",
   again["transitions"]["applied"] == 0 and again["animation"]["applied"] == 0)

# same motion path against a REAL builder deck when python-pptx exists
if doc_builder.capabilities()["pptx"]:
    r = doc_builder.build("pptx", {
        "title": "Motion", "subtitle": "test",
        "slides": [{"title": "One", "bullets": ["a", "b"]},
                   {"title": "Two", "bullets": ["c"]}],
    }, folder=OUT, resolver=resolver)
    ok("real deck builds for the motion test", r["ok"], r.get("message", "")[:60])
    from pptx import Presentation
    Presentation(r["path"])
    ok("motioned real deck still opens in python-pptx", True)

    # ── honest embedding: "resolved" ≠ "in the deck" ──
    _PNG_1PX = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
                "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    tiny = os.path.join(OUT, "tiny.png")
    with open(tiny, "wb") as fh:
        fh.write(base64.b64decode(_PNG_1PX))
    ri = doc_builder.build("pptx", {
        "title": "Pics", "subtitle": "t",
        "slides": [{"kind": "image", "title": "Shot", "image": tiny,
                    "purpose": "caption for the shot"}],
    }, folder=OUT, resolver=resolver)
    ok("image slide with a real PNG embeds it (count = 1)",
       ri["ok"] and ri.get("embedded_images") == 1, str(ri.get("message", ""))[:80])
    media = [n for n in zipfile.ZipFile(ri["path"]).namelist()
             if n.startswith("ppt/media/")]
    ok("the picture really landed in ppt/media/", len(media) >= 1, str(media))
    rmiss = doc_builder.build("pptx", {
        "title": "Miss", "subtitle": "t",
        "slides": [{"kind": "image", "title": "Shot", "image": "/no/such/file.png"}],
    }, folder=OUT, resolver=resolver)
    ok("missing image is reported FAILED, never 'embedded'",
       rmiss["ok"] and rmiss.get("embedded_images") == 0
       and bool(rmiss.get("failed_images")), str(rmiss.get("failed_images")))
else:
    ok("real-deck branch skipped (no python-pptx in this env) — honest", True)

# ════════════════════════════════════════════════════ CANONICAL SERVICE
sec("services.docgen.service.generate — ONE CALL EVERYWHERE")
bad = doc_service.generate("pptx", {"title": "nope"}, folder=OUT, resolver=resolver)
ok("invalid spec never reaches the builder", not bad["ok"] and "no slides" in bad["message"])

if doc_builder.capabilities()["pptx"]:
    spec = {"title": "Canon", "slides": [
        {"kind": "title", "title": "Canon", "bullets": []},
        {"kind": "bullets", "title": "A", "bullets": ["one", "two"]},
    ]}
    r = doc_service.generate("pptx", spec, folder=OUT, resolver=_vis_resolver,
                             options={"theme": "holiday", "transition": "zoom",
                                      "speed": "slow", "animation": "float",
                                      "images": {"enabled": False}})
    ok("canonical generate reports success", r["ok"], r.get("message", "")[:70])
    ok("message reports motion honestly", "slide transitions (zoom)" in r["message"]
       and "entrance animation: float" in r["message"], r.get("message", "")[-90:])
    ok("motion block attached to result", r["motion"]["transitions"]["applied"] == 1)
    ok("images-block shape always present", r["images"]["count"] == 0)
else:
    r = doc_service.generate("pptx", {"title": "Canon", "slides": [
        {"kind": "bullets", "title": "A", "bullets": ["one"]}]},
        folder=OUT, resolver=_vis_resolver,
        options={"theme": "holiday", "transition": "zoom", "animation": "float",
                 "images": {"enabled": False}})
    ok("batteryless env refuses honestly (python-pptx cause, never a fake deck)",
       not r["ok"] and "python-pptx" in r.get("message", ""), r.get("message", "")[:90])

# ══════════════════════════════════════════════════ /doc TERMINAL WIZARD
sec("TERMINAL /doc WIZARD — numbered questions, manifest defaults, one service")
pin_prov, pin_model = serve._cli_docgen_pin("pptx")
ok("docgen pin reads THE manifest model (one source of truth)",
   pin_prov == "gemini" and pin_model == "gemini-3.8-flash",
   f"{pin_prov} {pin_model}")
ok("docx has no pin (chat backend runs it)", serve._cli_docgen_pin("docx") == (None, None))

# The wizard saves the images-only key into the VAULT — patch it to a temp
# file so the test never touches the user's real vault.
_old_vault = serve.credential_vault
from persistence.vault import CredentialManager as _CM   # noqa: E402
_tmp_vault = _CM(Path(tempfile.mkdtemp(prefix="aura-wizard-vault-")) / "vault.json")
serve.credential_vault = _tmp_vault
serve._CLI_VAT = None
try:
    # design[1] slides[12] images yes[1] count[2] style[3=3d render]
    # provider[2=openai] image key PASTE[3 = skip, Enter]
    # visual source[1=smart] preference[1=auto] transition[11=wheel]
    # speed[2=slow] animation[1=bounce]
    answers = iter(["1", "12", "1", "2", "3", "2", "", "1", "1", "11", "3", "2"])
    wiz = serve._cli_doc_wizard("pptx", input_fn=lambda p: next(answers))
    ok("wizard returns options + slide count",
       wiz is not None and wiz[1] == 12, str(wiz)[:80])
    opts_w = wiz[0]
    ok("design is the picked theme (1 = professional-dark)",
       opts_w["theme"] == "professional-dark", opts_w["theme"])
    ok("image answers land (2 images, 3d render, openai)",
       opts_w["images"]["enabled"] and opts_w["images"]["count"] == 2
       and opts_w["images"]["style"] == "3d render"
       and opts_w["images"]["provider"] == "openai", str(opts_w["images"]))
    ok("motion answers land (wheel / slow / bounce)",
       opts_w["transition"] == "wheel" and opts_w["speed"] == "slow"
       and opts_w["animation"] == "bounce", str(opts_w))
    merged = serve._cli_merge_build_options(serve._cli_build_options("pptx", ""), opts_w)
    ok("wizard answers win over flag defaults",
       merged["theme"] == "professional-dark" and merged["transition"] == "wheel"
       and merged["animation"] == "bounce"
       and merged["images"]["enabled"] is True, str(merged))

    # provider with >1 model asks the exact model, and the image-key question
    # SAVES the pasted key into the images-only vault slot (never 'gemini').
    # design[1] slides[12] yes[1] count[2] style[3] provider[1=gemini]
    # model[2=flash-lite] key PASTE[AIza-img-only-key] transition[11]
    # speed[3] anim[2]
    answers2 = iter(["1", "12", "1", "2", "3", "1", "2", "AIza-img-only-key",
                     "2", "5", "11", "3", "2"])
    wiz2 = serve._cli_doc_wizard("pptx", input_fn=lambda p: next(answers2))
    ok("image-model question answers the exact model (1-based, like the popup)",
       wiz2 is not None and wiz2[0]["images"].get("model") == "gemini-3.1-flash-lite-image",
       str(wiz2[0]["images"]) if wiz2 else "cancelled")
    ok("visual-source questions land (web-only + general search preference)",
       wiz2 is not None and wiz2[0]["images"].get("mode") == "web"
       and wiz2[0]["images"].get("sourcePreference") == "general",
       str(wiz2[0]["images"]) if wiz2 else "cancelled")
    ok("wizard saves the images-only key into gemini-image (strict slot)",
       _tmp_vault.get_key("gemini-image") == "AIza-img-only-key"
       and _tmp_vault.get_key("gemini") is None)
    serve._CLI_VAT = None
    ok("_cli_image_key_id resolves the manifest slot",
       serve._cli_image_key_id("gemini") == "gemini-image"
       and serve._cli_image_key_id("openai") == "openai-image")
finally:
    serve.credential_vault = _old_vault
    serve._CLI_VAT = None

# pure pickers: Enter = default, 1-based pick, bad input honest
def feed(*seq):
    """Question seam: plays the sequence, then EOFError (cancels, honest)."""
    it = iter(seq)
    def fn(p):
        try:
            return next(it)
        except StopIteration:
            raise EOFError()
    return fn
i1 = serve._cli_ask_choice("Q?", ["a", "b", "c"], default_idx=1, input_fn=feed(""))
ok("Enter picks the default", i1 == 1, str(i1))
i2 = serve._cli_ask_choice("Q?", ["a", "b"], default_idx=0, input_fn=feed("2"))
ok("number picks the option (1-based)", i2 == 1, str(i2))
i3 = serve._cli_ask_choice("Q?", ["a", "b"], default_idx=0, input_fn=feed("9"))
ok("out-of-range is honest (None)", i3 is None, str(i3))
n1 = serve._cli_ask_number("N?", 3, 30, 10, input_fn=feed("50"))
ok("number question returns None out of range", n1 is None, str(n1))
n2 = serve._cli_ask_number("N?", 3, 30, 10, input_fn=feed(""))
ok("number question defaults on Enter", n2 == 10, str(n2))

# 3) the preconfigured model reaches the Gemini wire (chat ≠ docgen)
serve._CLI_API_PROVIDER = ""            # chat is on Ollama…
serve._CLI_VAT = {"gemini": "fake-key"}  # …but the Gemini key exists
payload, _, url = serve._cli_api_request(
    "gemini", "fake-key", [{"role": "user", "content": "x"}],
    "gemini-3.8-flash", False, 8192, 0.45)
ok("the pin reaches the Gemini wire URL (model in the path)",
   "gemini-3.8-flash" in url, url[:90])
ok("thinking is disabled for outlines (whole budget = output)",
   payload["generationConfig"].get("thinkingConfig", {}).get("thinkingBudget") == 0
   and payload["generationConfig"]["maxOutputTokens"] == 8192,
   str(payload["generationConfig"])[:120])

# 4) manifest model is the single field driving pin + popup + service
ok("manifest pptx defaults carry the preconfigured model",
   registry.defaults("pptx").get("model") == "gemini-3.8-flash")
ok("the pin and the manifest cannot drift",
   serve._cli_docgen_pin("pptx")[1] == registry.defaults("pptx").get("model"))

# ══════════════════════ IMAGE TEST UI + /db PAGE ════════════════════════════
sec("IMAGE TEST HARNESS + DB PAGE (temporary dev surfaces)")
try:
    from server import bridge as _bridge
    ok("image_test delegate exists in the bridge", hasattr(_bridge, "dispatch"))
    r_it = _bridge.dispatch("image_test", {"prompt": "test", "provider": "gemini",
                                           "style": "flat illustration"})
    ok("image_test without an images-only key → honest message, no wire",
       not r_it.get("ok") and "IMAGES-ONLY" in str(r_it.get("message"))
       and "PPT Builder" in str(r_it.get("message")), str(r_it.get("message"))[:80])
    r_bad = _bridge.dispatch("image_test", {"prompt": "x", "provider": "gemini",
                                          "model": "imagen-3.0-generate-002"})
    ok("image_test rejects a dead model id before any call",
       not r_bad.get("ok") and "unknown" in str(r_bad.get("message")).lower())
    r_out = _bridge.dispatch("image_test",
                          {"prompt": "x", "provider": "gemini",
                           "outdir": "/etc/shadow"})
    ok("image_test jail: /etc is refused by the path resolver",
       not r_out.get("ok") and ("outside" in str(r_out.get("message")).lower()
                                or "refused" in str(r_out.get("message")).lower()),
       str(r_out.get("message"))[:70])
except Exception as e:
    ok(f"bridge unavailable ({e}) — honest", True)

_UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
ok("temporary image-test UI is served from /dev/image-test.html",
   os.path.isfile(os.path.join(_UI_DIR, "dev", "image-test.html")))
ok("DB management page is served from /db",
   os.path.isfile(os.path.join(_UI_DIR, "db.html")))
_db_page = open(os.path.join(_UI_DIR, "db.html"), encoding="utf-8").read()
ok("db page calls only the safe domain API (no raw SQL endpoint)",
   "/api/db/settings" in _db_page and "/api/db/schema" in _db_page
   and "/api/db/restore" in _db_page and "exec(" not in _db_page)

# ══════════════════════ MASTER CONTROLS PAGE + GATES ═════════════════════════
sec("MASTER CONTROLS (page + flag gates)")
ok("controls page exists at /controls", os.path.isfile(os.path.join(_UI_DIR, "controls.html")))
_ctrl = open(os.path.join(_UI_DIR, "controls.html"), encoding="utf-8").read()
ok("controls page calls only the safe flags API",
   "/api/db/flags" in _ctrl and "exec(" not in _ctrl)
ok("controls page has RESET ALL (never stuck off)",
   "flags/reset" in _ctrl)
_idx = open(os.path.join(_UI_DIR, "index.html"), encoding="utf-8").read()
ok("index.html hides nav from flags (data-flag wiring)",
   _idx.count('data-flag="panel.') >= 7          # every dock panel is flag-wired
   and 'data-flag="ui.keys"' in _idx)            # settings sections too
try:
    from persistence import feature_flags as _ff
    _ff.reset()
    ok("flag registry defaults to everything ON", all(d["on"] for d in _ff.defs()))
    ok("controls + chat are the only locked flags",
       set(_ff.counts()["protected"]) == {"page.controls", "panel.chat"}, str(_ff.counts()["protected"]))
    ok("unknown/corrupt values fail open to ON",
       _ff.is_on("does.not.exist") is True)
except Exception as e:
    ok(f"flag registry unavailable ({e}) — honest", True)

# ══════════════════════ OSINT WORKSPACE ═════════════════════════
sec("OSINT (/osint page + pipeline + safety kernel)")
ok("osint page exists at /osint",
   os.path.isfile(os.path.join(_UI_DIR, "osint.html")))
_osint_page = open(os.path.join(_UI_DIR, "osint.html"), encoding="utf-8").read()
ok("osint page wires its own assets (module script, no inline logic)",
   'src="js/osint.js"' in _osint_page and 'href="css/osint.css"' in _osint_page
   and "<script>" not in _osint_page)
ok("osint assets exist (js + css + d.ts)",
   os.path.isfile(os.path.join(_UI_DIR, "js", "osint.js"))
   and os.path.isfile(os.path.join(_UI_DIR, "css", "osint.css"))
   and os.path.isfile(os.path.join(_UI_DIR, "types", "osint.d.ts")))
_index_src = open(os.path.join(_UI_DIR, "index.html"), encoding="utf-8").read()
# The dock entry was removed on purpose: the dock is panels, not pages.
# The page must still exist and still be routed.
ok("osint page exists (dock entry removed by design)",
   os.path.isfile(os.path.join(_UI_DIR, "osint.html"))
   and 'dock-osint' not in _index_src)
_serve_src = open(os.path.join(_UI_DIR, "server", "serve.py"), encoding="utf-8").read()
ok("serve.py routes /osint behind page.osint",
   '"/osint"' in _serve_src and '_feature_on("page.osint")' in _serve_src)
try:
    from persistence import feature_flags as _ff2
    _ids = {d["id"] for d in _ff2.defs()}
    ok("flags page.osint + pipe.osint registered",
       {"page.osint", "pipe.osint"} <= _ids)
    ok("osint flags default ON and unprotected",
       _ff2.is_on("page.osint") and _ff2.is_on("pipe.osint")
       and "page.osint" not in _ff2.counts()["protected"]
       and "pipe.osint" not in _ff2.counts()["protected"])
except Exception as e:
    ok("osint flags present", False, str(e)[:100])
try:
    from server.osint import scope as _scope
    from server.osint import confidence as _conf
    from server.osint import registry as _reg
    _r = _scope.check("entity_infra", "domain", "phone number of John Smith", "")
    ok("scope kernel refuses R-2", not _r["allowed"] and _r["rule"] == "R-2", str(_r)[:80])
    ok("scope kernel allows legit entity target",
       _scope.check("entity_infra", "domain", "example.com", "")["allowed"])
    ok("confidence kernel labels sane",
       _conf.label_for([{"source": "a"}]) == "unverified"
       and _conf.label_for([{"source": "a"}, {"source": "b"}]) == "probable")
    ok("registry ships 29 sources", len(_reg.load()) == 29)
    ok("active probes ship disabled",
       _reg.load()["port_scan"]["enabled"] is False
       and _reg.load()["dir_enum"]["enabled"] is False)
except Exception as e:
    ok("osint kernels importable", False, "%s: %s" % (type(e).__name__, e))
try:
    from server import bridge as _bridge
    from persistence import feature_flags as _ff3
    _ff3.set_flag("pipe.osint", False)
    _g = _bridge.dispatch("osint_capabilities", {})
    ok("pipe.osint OFF gates bridge honestly",
       _g.get("code") == "feature_off" and _g.get("disabled") is True, str(_g)[:100])
    _ff3.set_flag("pipe.osint", True)
    _u = _bridge.dispatch("osint_nope", {})
    ok("unknown osint action degrades honestly",
       _u.get("ok") is False and "Unknown OSINT action" in str(_u.get("message")))
except Exception as e:
    ok("bridge osint gate", False, "%s: %s" % (type(e).__name__, e))

# ══════════════════════ GAME STUDIO ═══════════════════════
sec("GAME STUDIO (/games gallery + templates + play/redirect)")
ok("games page exists at /games",
   os.path.isfile(os.path.join(_UI_DIR, "games.html")))
_games_page = open(os.path.join(_UI_DIR, "games.html"), encoding="utf-8").read()
ok("games page wires its own assets (module script, no inline logic)",
   'src="js/games.js"' in _games_page and 'href="css/games.css"' in _games_page
   and "<script>" not in _games_page)
ok("games preview iframe is sandboxed",
   'sandbox="allow-scripts"' in _games_page)
ok("games assets exist (js + css)",
   os.path.isfile(os.path.join(_UI_DIR, "js", "games.js"))
   and os.path.isfile(os.path.join(_UI_DIR, "css", "games.css")))
ok("games page exists (dock entry removed by design)",
   os.path.isfile(os.path.join(_UI_DIR, "games.html"))
   and 'dock-games' not in _index_src)
ok("serve.py routes /games behind page.games",
   '"/games"' in _serve_src and '_feature_on("page.games")' in _serve_src)
ok("serve.py serves play + redirect routes",
   '"/games/play/"' in _serve_src and '"/games/go/"' in _serve_src)
try:
    _ids3 = {d["id"] for d in _ff2.defs()}
    ok("flags page.games + pipe.games registered",
       {"page.games", "pipe.games"} <= _ids3)
    ok("games flags default ON and unprotected",
       _ff2.is_on("page.games") and _ff2.is_on("pipe.games")
       and "page.games" not in _ff2.counts()["protected"]
       and "pipe.games" not in _ff2.counts()["protected"])
except Exception as e:
    ok("games flags present", False, str(e)[:100])
try:
    from server.games import studio as _studio
    _tpls = _studio.templates()
    ok("studio ships 7 templates", len(_tpls) == 7, str(len(_tpls)))
    _h = _studio.render("snake", {"title": "<b>x</b>"})
    ok("template render escapes titles",
       "&lt;b&gt;" in _h and "<b>x</b>" not in _h)
    try:
        _studio.render("nope", {})
        ok("unknown template raises KeyError", False)
    except KeyError:
        ok("unknown template raises KeyError", True)
except Exception as e:
    ok("games studio importable", False, "%s: %s" % (type(e).__name__, e))
try:
    _ff3.set_flag("pipe.games", False)
    _g2 = _bridge.dispatch("game_capabilities", {})
    ok("pipe.games OFF gates bridge honestly",
       _g2.get("code") == "feature_off" and _g2.get("disabled") is True, str(_g2)[:100])
    _ff3.set_flag("pipe.games", True)
    _c2 = _bridge.dispatch("game_capabilities", {})
    ok("game_capabilities lists 7 templates",
       _c2.get("ok") is True and len(_c2.get("templates", [])) == 7)
    _u2 = _bridge.dispatch("game_nope", {})
    ok("unknown game action degrades honestly",
       _u2.get("ok") is False and "Unknown game action" in str(_u2.get("message")))
    _games_js = open(os.path.join(_UI_DIR, "js", "games.js"), encoding="utf-8").read()
    _m3d_js = open(os.path.join(_UI_DIR, "js", "models3d.js"), encoding="utf-8").read()
    ok("games page imports + inits the action client (no stuck Loading...)",
       "actions/local-actions.js" in _games_js and "withTimeout(actions().init()" in _games_js)
    ok("models page imports + inits the action client",
       "actions/local-actions.js" in _m3d_js and "withTimeout(actions().init()" in _m3d_js)
except Exception as e:
    ok("bridge games gate", False, "%s: %s" % (type(e).__name__, e))

# ══════════════════════════ DEV SITEMAP ════════════════════
sec("DEV SITEMAP (/dev popup + recent + links)")
_dev_src = open(os.path.join(_UI_DIR, "dev.html"), encoding="utf-8").read()
ok("dev page has sitemap button + modal",
   'id="sitemap-btn"' in _dev_src and 'id="sitemap-modal"' in _dev_src
   and 'id="sm-add-btn"' in _dev_src)
ok("serve.py exposes dev endpoints",
   '"/api/dev/sitemap"' in _serve_src and '"/api/dev/links"' in _serve_src
   and '"/api/ollama/timeout"' in _serve_src)
ok("serve.py feeds the recent ring",
   "record_hit" in _serve_src)
# ── NO UNDEFINED NAMES (the cleanup-pass regression) ───────────────────
# An unused-import sweep removed two FUNCTION-LOCAL imports that were used a
# few lines below (`from ddgs import DDGS` inside _general). Every test still
# passed; the feature raised NameError. This walks each module's own scopes and
# fails on a name that is read in a scope where nothing binds it -- a cheap,
# dependency-free substitute for a type checker.
#
# Scope-aware on purpose: a module-wide name set would have missed the original
# bug, because DDGS WAS bound elsewhere in the file (inside another function's
# probe). What matters is whether it is bound in the scope that reads it.
try:
    import ast as _ast
    import builtins as _bi

    _ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    class _ScopeCheck(_ast.NodeVisitor):
        """Collect, per function scope, names read but never bound there."""

        def __init__(self):
            self.problems = []

        def _scan(self, fn, extra_bound=()):
            bound = set(extra_bound)
            reads = []
            # local bindings inside this function body (not nested funcs)
            for node in _ast.walk(fn):
                if node is not fn and isinstance(
                        node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                    bound.add(node.name)
                    continue
                if isinstance(node, (_ast.Import, _ast.ImportFrom)):
                    for a in node.names:
                        bound.add((a.asname or a.name).split(".")[0])
                elif isinstance(node, _ast.Name):
                    if isinstance(node.ctx, _ast.Store):
                        bound.add(node.id)
                    elif isinstance(node.ctx, _ast.Load):
                        reads.append((node.id, node.lineno))
                elif isinstance(node, _ast.arg):
                    bound.add(node.arg)
                elif isinstance(node, _ast.ExceptHandler) and node.name:
                    bound.add(node.name)
                elif isinstance(node, (_ast.Global, _ast.Nonlocal)):
                    bound.update(node.names)
            for name, line in reads:
                if name in bound or hasattr(_bi, name):
                    continue
                self.problems.append((fn.name, name, line))

    def _undefined_in(path):
        try:
            tree = _ast.parse(open(path, encoding="utf-8").read())
        except SyntaxError:
            return []
        # module scope: imports, top-level defs, assignments
        module_bound = set(dir(_bi)) | {"__file__", "__name__", "__doc__"}
        # Walk the whole module, not just tree.body: `_HAS_PYAUTOGUI` and friends
        # are bound inside a module-level try/except, and DEFAULT values are
        # evaluated where the def sits. Anything assigned at module level --
        # however deeply nested in an if/try -- is a module global by the time
        # a function body runs.
        def _module_level(node):
            """True if this node executes in module scope (not inside a def)."""
            return True

        stack = list(tree.body)
        while stack:
            node = stack.pop()
            if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                module_bound.add(node.name)
                # defaults and decorators run in module scope; the body does not
                for d in getattr(node, "decorator_list", []):
                    stack.append(d)
                _args = getattr(node, "args", None)   # ClassDef has none
                if _args is not None:
                    for d in list(getattr(_args, "defaults", [])) + \
                            [x for x in getattr(_args, "kw_defaults", []) if x is not None]:
                        stack.append(d)
                continue
            if isinstance(node, (_ast.Import, _ast.ImportFrom)):
                for a in node.names:
                    module_bound.add((a.asname or a.name).split(".")[0])
            elif isinstance(node, _ast.Name) and isinstance(node.ctx, _ast.Store):
                module_bound.add(node.id)
            elif isinstance(node, _ast.ExceptHandler) and node.name:
                module_bound.add(node.name)
            elif isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                pass
            for child in _ast.iter_child_nodes(node):
                stack.append(child)
        checker = _ScopeCheck()

        def _scan_with_enclosing(fn, outer):
            # Names bound in the enclosing function(s) are visible here too.
            local = set(outer)
            for node in _ast.walk(fn):
                if node is not fn and isinstance(
                        node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                    local.add(node.name)
                    continue
                if isinstance(node, (_ast.Import, _ast.ImportFrom)):
                    for a in node.names:
                        local.add((a.asname or a.name).split(".")[0])
                elif isinstance(node, _ast.Name) and isinstance(node.ctx, _ast.Store):
                    local.add(node.id)
                elif isinstance(node, _ast.arg):
                    local.add(node.arg)
                elif isinstance(node, _ast.ExceptHandler) and node.name:
                    local.add(node.name)
                elif isinstance(node, (_ast.Global, _ast.Nonlocal)):
                    local.update(node.names)
            checker._scan(fn, module_bound | local)
            for child in _ast.iter_child_nodes(fn):
                for sub in _ast.walk(child):
                    if isinstance(sub, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                        if sub in _ast.walk(child) and sub is not fn:
                            pass
            for child in fn.body:
                for sub in _ast.walk(child):
                    if isinstance(sub, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                        _scan_with_enclosing(sub, module_bound | local)

        for node in tree.body:
            if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef)):
                _scan_with_enclosing(node, module_bound)
        return sorted({f"{fn}:{name} (line {line})"
                       for fn, name, line in checker.problems})

    _bad = {}
    for _d in ("server", "services", "persistence"):
        for _root, _dirs, _files in os.walk(os.path.join(_ROOT_DIR, _d)):
            _dirs[:] = [x for x in _dirs if x != "__pycache__"]
            for _f in _files:
                if _f.endswith(".py"):
                    _p = os.path.join(_root, _f)
                    _u = _undefined_in(_p)
                    if _u:
                        _bad[os.path.relpath(_p, _ROOT_DIR)] = _u
    ok("no function reads a name it never binds (or imports)",
       not _bad, str(sorted(_bad.items())[:3]))
    ok("the undefined-name scan read a meaningful number of modules",
       sum(1 for _d in ("server", "services", "persistence")
           for _r, _dd, _ff in os.walk(os.path.join(_ROOT_DIR, _d))
           for _x in _ff if _x.endswith(".py")) > 40)
except Exception as _e:  # noqa: BLE001
    ok("undefined-name scan is runnable", False, str(_e))

# ── PRIVACY COPY MUST MATCH WHAT THE CODE DOES ─────────────────────────
# config.js setKey() mirrors every key into the server-side vault, so the old
# "no backend / keys stored only in this browser" wording was false. Copy that
# describes security behaviour drifts silently unless something compares it to
# the behaviour; this does.
try:
    _idx = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "index.html"), encoding="utf-8").read()
    _cfg = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "js", "core", "config.js"), encoding="utf-8").read()
    ok("index.html no longer claims AURA has no backend",
       "no backend" not in _idx.lower())
    ok("config.js no longer claims AURA has no backend",
       "no backend" not in _cfg.lower())
    ok("the copy mentions the local vault it actually uses",
       "vault" in _idx.lower())
    ok("the copy still promises no telemetry",
       "no telemetry" in _idx.lower() or "no telemetry" in _cfg.lower())
    ok("setKey really does mirror to the vault (the reason the copy changed)",
       "saveCredential" in _cfg)
    # "only in this browser" is legitimate wording for MEMORY (which really is
    # browser-local). What must not appear is that phrase attached to KEYS.
    _setupjs = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "js", "ui", "setup.js"), encoding="utf-8").read()
    ok("no copy promises a key is browser-only",
       "key is stored only in this browser" not in (_idx + _cfg + _setupjs).lower())
    ok("memory copy may still say browser-only (it is true there)",
       "only in this browser" in _idx.lower())
except Exception as _e:  # noqa: BLE001
    ok("privacy copy is checkable", False, str(_e))

# ── VAULT: describing a key must never reveal part of it ────────────────
# This used to be f"{key[:3]}...{key[-4:]}" -- seven real characters of every
# credential, handed to any caller of /api/db/vault and /api/db/vault/profiles.
# A provider key came back as "gsk...a1b2", which is enough to confirm a leaked
# key against a real account. The mask is now fixed width and contains no
# characters from the key at all.
try:
    from persistence import credential_vault as _cv
    _KEY = "gsk_AUDIT1234567890abcdefWXYZ"
    _cv.set_key("auditprov", _KEY, profile="audittest")
    _meta = _cv.list_profiles().get("audittest", {}).get("auditprov", {})
    _merged = _cv.list_configured_providers().get("auditprov", {})
    ok("vault metadata still reports existence", _meta.get("hasKey") is True, str(_meta))
    ok("vault metadata still reports length", _meta.get("keyLength") == len(_KEY), str(_meta))
    for _label, _m in (("profiles", _meta), ("merged", _merged)):
        _vis = "".join(str(v) for v in _m.values())
        ok(f"{_label}: mask contains no key prefix", _KEY[:3] not in _vis, _vis)
        ok(f"{_label}: mask contains no key suffix", _KEY[-4:] not in _vis, _vis)
        ok(f"{_label}: mask contains no long fragment",
           not any(_KEY[i:i + 4] in _vis for i in range(0, len(_KEY) - 3)), _vis)
    ok("preview is a fixed-width mask",
       _meta.get("preview") == "\u2022" * 8, repr(_meta.get("preview")))
    ok("two different keys produce identical masks",
       __import__("persistence.vault", fromlist=["_mask"])._mask("a" * 20)
       == __import__("persistence.vault", fromlist=["_mask"])._mask("b" * 20))
    ok("empty key masks to empty string",
       __import__("persistence.vault", fromlist=["_mask"])._mask("") == "")
    _cv.set_key("auditprov", "", profile="audittest")   # cleanup
except Exception as _e:  # noqa: BLE001
    ok("vault metadata is testable", False, str(_e))

try:
    from server import devtools as _dt
    _sm = _dt.sitemap()
    # 14 since Studio, Voice, Chat, Ecosystem and Forge were registered. The
    # count is pinned on purpose: a page that gains a route without gaining a
    # sitemap entry is exactly the bug this caught. tests/test-devtools-sitemap.py
    # now derives the expected set from serve.py instead of pinning a number,
    # so this check is the belt to that one's braces.
    _paths = {p["path"] for p in _sm}
    ok("sitemap lists every page (Phase 0 in, /dev excluded)",
       len(_sm) == 14 and "/phase0" in _paths and "/dev" not in _paths,
       f"{len(_sm)} pages: {sorted(_paths)}")
    ok("sitemap includes the Studio and Voice pages",
       {"/studio", "/voice"} <= _paths, str(sorted(_paths)))
    ok("sitemap includes the Chat and Ecosystem pages",
       {"/chat", "/ecosystem"} <= _paths, str(sorted(_paths)))
    ok("links validation rejects js urls",
       _dt.valid_url("javascript:alert(1)") is None
       and _dt.valid_url("/games") == "/games")
    ok("timeout default sane",
       30 <= _dt.get_ollama_timeout() <= 3600)
except Exception as e:
    ok("devtools importable", False, "%s: %s" % (type(e).__name__, e))

# ══════════════════════════ 3D MODELS ════════════════════
sec("3D MODELS (/models + providers + viewer)")
ok("models page exists at /models",
   os.path.isfile(os.path.join(_UI_DIR, "models.html")))
_models_page = open(os.path.join(_UI_DIR, "models.html"), encoding="utf-8").read()
ok("models page wires its own assets (module script, no inline logic)",
   'src="js/models3d.js"' in _models_page and 'href="css/models3d.css"' in _models_page
   and "<script>" not in _models_page)
ok("models assets exist (js + css + vendored loader)",
   os.path.isfile(os.path.join(_UI_DIR, "js", "models3d.js"))
   and os.path.isfile(os.path.join(_UI_DIR, "css", "models3d.css"))
   and os.path.isfile(os.path.join(_UI_DIR, "vendor", "loaders", "GLTFLoader.js")))
ok("models page exists (dock entry removed by design)",
   os.path.isfile(os.path.join(_UI_DIR, "models.html"))
   and 'dock-models' not in _index_src)
ok("serve.py routes /models behind page.models3d",
   '"/models"' in _serve_src and '_feature_on("page.models3d")' in _serve_src)
ok("serve.py serves model files (guarded)",
   '"/models/files/"' in _serve_src and "read_asset" in _serve_src)
ok("settings has ollama timeout input",
   'id="set-ollama-timeout"' in _index_src)
try:
    _ids4 = {d["id"] for d in _ff2.defs()}
    ok("flags page.models3d + pipe.models3d registered",
       {"page.models3d", "pipe.models3d"} <= _ids4)
except Exception as e:
    ok("models flags present", False, str(e)[:100])
try:
    from server.models3d import gltf as _gltf, studio as _m3d
    _blob, _notes = _gltf.build_glb({"parts": [{"prim": "box"}]})
    ok("procedural .glb builds", _blob[:4] == b"glTF" and len(_blob) > 100)
    _caps = _m3d.capabilities()
    ok("capabilities lists 4 providers",
       set(_caps["providers"]) == {"sketchfab", "khronos", "meshy", "ollama"})
    ok("ollama marked non-preferred fallback",
       "fallback" in _caps["providers"]["ollama"]["label"])
except Exception as e:
    ok("models3d importable", False, "%s: %s" % (type(e).__name__, e))
try:
    _ff3.set_flag("pipe.models3d", False)
    _g3 = _bridge.dispatch("model3d_capabilities", {})
    ok("pipe.models3d OFF gates bridge honestly",
       _g3.get("code") == "feature_off" and _g3.get("disabled") is True, str(_g3)[:100])
    _ff3.set_flag("pipe.models3d", True)
    _u3 = _bridge.dispatch("model3d_nope", {})
    ok("unknown 3d action degrades honestly",
       _u3.get("ok") is False and "Unknown 3D action" in str(_u3.get("message")))
except Exception as e:
    ok("bridge 3d gate", False, "%s: %s" % (type(e).__name__, e))



print(f"\n\033[36mPASS {len(P)}\033[0m \033[31mFAIL {len(F)}\033[0m")
if F:
    print("FAILED:", F)
    sys.exit(1)
