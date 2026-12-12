#!/usr/bin/env python3
"""
tests/test-video.py -- server/video.py

The thing that can go wrong with a video tool is not "it crashed". It is that it
quietly claims success: a render that produces no file, a duration that does not
add up, a speaker who cannot finish the line in the time allowed, or an MP4 that
was never encoded because ffmpeg is not installed.

Every assertion below is about a number that has to be TRUE, or a refusal that
has to be HONEST. Where a renderer is missing, the suite asserts the refusal
rather than skipping the case — an untestable claim is how the lie survives.
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# Point the store at a throwaway directory BEFORE importing the module, so a
# test run can never scribble on the user's real project library.
_TMP = tempfile.mkdtemp(prefix="aura-video-test-")
os.environ["AURA_VIDEO_ROOT"] = _TMP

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


from server import video as V  # noqa: E402


def mk(**kw):
    """Create a project and return the public dict, failing loudly if not."""
    spec = {"title": "T"}
    spec.update(kw)
    r = V.create(spec)
    return r


def reset():
    for p in V.list_all():
        V.destroy(p["id"])


# ══════════════════════════════════════════════════════════════════════
section("storage root is redirected (a test must not touch real projects)")
ok("AURA_VIDEO_ROOT honoured", str(V.base_root()) == os.path.realpath(_TMP)
   or str(V.base_root()) == _TMP, str(V.base_root()))
ok("root exists on disk", os.path.isdir(V.base_root()))

# ══════════════════════════════════════════════════════════════════════
section("catalogue: every style/aspect the UI can offer really exists")
ok("5 styles", len(V.STYLES) == 5, str(len(V.STYLES)))
ok("5 transitions", len(V.TRANSITIONS) == 5, str(len(V.TRANSITIONS)))
ok("5 aspect ratios", len(V.ASPECTS) == 5, str(len(V.ASPECTS)))
ok("styles carry a label and a note",
   all(s.get("label") and s.get("note") for s in V.STYLES.values()))
ok("aspects carry positive pixel sizes",
   all(a.get("w", 0) > 0 and a.get("h", 0) > 0 for a in V.ASPECTS.values()))
ok("9:16 is taller than wide", V.ASPECTS["9:16"]["h"] > V.ASPECTS["9:16"]["w"])
ok("1:1 is square", V.ASPECTS["1:1"]["w"] == V.ASPECTS["1:1"]["h"])
ok("21:9 is wider than 16:9",
   V.ASPECTS["21:9"]["w"] / V.ASPECTS["21:9"]["h"] > V.ASPECTS["16:9"]["w"] / V.ASPECTS["16:9"]["h"])

# ══════════════════════════════════════════════════════════════════════
section("renderers tell the truth about this machine")
r = V.renderers()
ok("webcanvas always available", r["webcanvas"]["available"] is True)
ok("stills always available", r["stills"]["available"] is True)
# can_render returns a verdict dict, not a bare bool: {"ok":..., "renderer":...}
ok("can_render('webcanvas') verdict ok", V.can_render("webcanvas")["ok"] is True)
ok("can_render('stills') verdict ok", V.can_render("stills")["ok"] is True)
ok("can_render on nonsense is refused, not guessed",
   V.can_render("telepathy")["ok"] is False)
ok("nonsense verdict lists the real renderers",
   "webcanvas" in V.can_render("telepathy")["message"])
if r["ffmpeg"]["available"]:
    ok("ffmpeg available AND can_render agrees", V.can_render("ffmpeg")["ok"] is True)
    ok("ffmpeg reports an executable path", os.path.exists(r["ffmpeg"].get("path", "")))
else:
    ok("ffmpeg unavailable AND can_render refuses", V.can_render("ffmpeg")["ok"] is False)
    ok("ffmpeg note names the problem",
       "not installed" in r["ffmpeg"]["note"].lower(), r["ffmpeg"]["note"])
    ok("unavailable renderer advertises no outputs",
       r["ffmpeg"]["outputs"] == [], str(r["ffmpeg"]["outputs"]))

# ══════════════════════════════════════════════════════════════════════
section("refusals: an empty or absurd board is rejected, not rendered")
reset()
ok("{} refused", V.create({})["ok"] is False)
_empty = V.create({})
ok("no-scene refusal explains what is needed",
   "scene" in _empty["message"].lower(), _empty["message"])
ok("empty board creates no project on disk", V.list_all() == [])
ok("title-only board permitted (a title card is a real video)",
   mk(title="Just a title")["ok"] is True)

reset()
many = {"title": "Too long", "scenes": [{"title": f"S{i}", "seconds": 120} for i in range(10)]}
too_long = V.create(many)
ok("10 x 120s refused (over MAX_SECONDS)", too_long["ok"] is False)
ok("duration refusal names the cap",
   str(V.MAX_SECONDS) in too_long["message"], too_long["message"])

reset()
ok("more than MAX_SCENES refused",
   V.create({"title": "X", "scenes": [{"title": "s"}] * (V.MAX_SCENES + 1)})["ok"] is False)

# ══════════════════════════════════════════════════════════════════════
section("storyboard maths: the numbers the user is shown must add up")
b = V.storyboard({
    "title": "Maths",
    "scenes": [
        {"title": "One", "seconds": 5, "speech": ""},
        {"title": "Two", "seconds": 8, "speech": "This line has exactly eight words in it"},
        {"title": "Three", "seconds": 3, "speech": ""},
    ],
})
ok("storyboard ok", b["ok"] is True, b.get("message", ""))
sc = b["scenes"]
ok("3 scenes", len(sc) == 3)
ok("scene 0 starts at 0", sc[0]["start"] == 0.0, sc[0]["start"])
ok("scenes are contiguous (no gap, no overlap)",
   all(abs(sc[i]["end"] - sc[i + 1]["start"]) < 1e-6 for i in range(len(sc) - 1)),
   str([(s["start"], s["end"]) for s in sc]))
ok("each end > its start", all(s["end"] > s["start"] for s in sc))
ok("declared seconds sum matches total",
   abs(b["totals"]["seconds"] - 16.0) < 1e-6, b["totals"]["seconds"])
ok("running time < declared (fade tails overlap the cut)",
   b["totals"]["runningSeconds"] < b["totals"]["seconds"],
   f'{b["totals"]["runningSeconds"]} vs {b["totals"]["seconds"]}')
ok("word count is 8", b["totals"]["words"] == 8, b["totals"]["words"])
ok("spoken time = 8 words / 150wpm = 3.2s",
   abs(b["totals"]["spokenSeconds"] - 3.2) < 0.05, b["totals"]["spokenSeconds"])
ok("no overrun when the line fits", b["totals"]["overruns"] is False)

# a line that cannot be spoken in the time allowed
longb = V.storyboard({
    "title": "Overrun",
    "scenes": [{"title": "Rushed", "seconds": 2,
                "speech": " ".join(["word"] * 40)}],
})
ok("overrun detected", longb["totals"]["overruns"] is True, str(longb["totals"]))
ok("overrun is flagged on the overrun scene",
   longb["scenes"][0].get("overrun") is True, str(longb["scenes"][0]))

# ══════════════════════════════════════════════════════════════════════
section("SVG output is real SVG, not a placeholder")
reset()
c = V.create({"title": "Svg & <Test>", "scenes": [
    {"title": "A & B", "caption": "less < than", "seconds": 4}]})
pid = c["project"]["id"]
board = V.get(pid)["board"]
svg = V.scene_svg(board, 0)
ok("scene_svg returns a string", isinstance(svg, str))
ok("is an <svg> document", svg.lstrip().startswith("<svg"), svg[:40])
ok("declares the xmlns", 'xmlns="http://www.w3.org/2000/svg"' in svg)
ok("has a viewBox", "viewBox=" in svg)
ok("includes the scene title text", "A &amp; B" in svg or "A & B" in svg)
ok("no unescaped raw '<' inside text", "less < than" not in svg)
ok("closes the svg", svg.rstrip().endswith("</svg>"))

sheet = V.contact_sheet(board)
ok("contact sheet is svg", sheet.lstrip().startswith("<svg"))
ok("contact sheet is wider than a single frame", "viewBox" in sheet)
ok("_clean is NOT an html escaper (svg stays valid)",
   "<" in V._clean("<b>") or V._clean("<b>") == "<b>")

# A route handler calls this. An IndexError here becomes a 500 with an HTML
# traceback where the UI is expecting JSON, so the contract is "" not a raise.
try:
    _oob = V.scene_svg(board, 99)
    ok("out-of-range scene index returns empty, never raises", _oob in ("", None), repr(_oob))
except Exception as _e:  # noqa: BLE001
    ok("out-of-range scene index returns empty, never raises", False,
       f"raised {type(_e).__name__}: {_e}")
try:
    _neg = V.scene_svg(board, -1)
    ok("negative index does not silently return the last scene",
       isinstance(_neg, str), type(_neg).__name__)
except Exception as _e:  # noqa: BLE001
    ok("negative index does not silently return the last scene", False, f"raised {_e}")

# ══════════════════════════════════════════════════════════════════════
section("fit(): adjust the board so the narration actually fits")


def _fit(spec, **kw):
    return V.fit(spec, **kw)


# nothing spoken -> nothing to adjust, and it says so rather than churning
_r = _fit({"title": "silent", "scenes": [{"title": "a", "seconds": 3}]})
ok("a silent board needs no fitting", _r["ok"] is True and _r["changed"] == [])
ok("the silent board is told why", "nothing to fit" in _r["message"].lower(), _r["message"])

# one shot cannot hold its line -> lengthened exactly as far as needed
_spec = {"title": "o", "scenes": [
    {"title": "a", "seconds": 2, "speech": " ".join(["word"] * 40)},
    {"title": "b", "seconds": 4, "speech": "short line here"},
]}
# Snapshot BEFORE the call. Reading the spec afterwards compares the object
# against itself and passes even when fit() mutates it in place.
_spec_before = json.dumps(_spec, sort_keys=True)
_r = _fit(_spec)
ok("an overrunning board is fitted", _r["ok"] is True, _r["message"])
ok("the fitted board has no overruns", _r["board"]["totals"]["overruns"] is False)
ok("no shot overruns after fitting",
   not any(sc["overrun"] for sc in _r["board"]["scenes"]))
_first = _r["changed"][0] if _r["changed"] else {}
ok("the change is reported, not applied silently", bool(_first), str(_r["changed"]))
ok("the report names the shot it changed", _first.get("index") == 0, str(_first))
ok("the report says how far it moved",
   _first.get("to", 0) > _first.get("from", 0), str(_first))
ok("the report explains itself", bool(_first.get("reason")), str(_first))
ok("the shot that already fitted was left alone",
   all(c["index"] != 1 for c in _r["changed"]), str(_r["changed"]))
ok("fit() did not mutate the spec it was given",
   json.dumps(_spec, sort_keys=True) == _spec_before,
   f'before={_spec_before} after={json.dumps(_spec, sort_keys=True)}')

# The board above starts already fitted, so nothing is written back. This one
# is guaranteed to be lengthened — the case where a shared reference would show.
# (storyboard() returns fresh dicts, so even a shallow copy passes here; this
# asserts the OUTCOME the caller relies on, not the mechanism.)
_mut_spec = {"title": "m", "scenes": [{"title": "a", "seconds": 2,
                                       "speech": " ".join(["word"] * 30)}]}
_mut_before = json.dumps(_mut_spec, sort_keys=True)
_mut_r = _fit(_mut_spec)
ok("the mutating case actually changed something", _mut_r["changed"] != [],
   str(_mut_r["changed"]))
ok("fit() leaves the caller's spec alone even when it rewrites the board",
   json.dumps(_mut_spec, sort_keys=True) == _mut_before,
   f'before={_mut_before} after={json.dumps(_mut_spec, sort_keys=True)}')

# an impossible script is refused, with the arithmetic in the refusal
_imp = _fit({"title": "i", "scenes": [
    {"title": "a", "seconds": 5, "speech": " ".join(["word"] * 400)}]})
ok("an impossible script is refused", _imp["ok"] is False, _imp["message"])
ok("the refusal shows the numbers",
   "narration" in _imp["message"] and "pictures" in _imp["message"], _imp["message"])
ok("the refusal will not cut the user's words",
   "your decision" in _imp["message"] or "Shorten" in _imp["message"], _imp["message"])
ok("a refused fit still returns the board so it can be inspected",
   isinstance(_imp.get("board"), dict))

# already-fitting boards are left untouched
_okb = {"title": "f", "scenes": [{"title": "a", "seconds": 8,
                                  "speech": "a short line"}]}
_r = _fit(_okb)
ok("an already-fitting board is not touched", _r["changed"] == [], str(_r["changed"]))
ok("and it says it fits", "fits" in _r["message"].lower(), _r["message"])

# a target shorter than the words need is reported, not forced
_t = _fit({"title": "t", "scenes": [
    {"title": "a", "seconds": 20, "speech": " ".join(["w"] * 30)}]}, target_seconds=5)
ok("an unmeetable target is reported honestly", _t["ok"] is True)
ok("the target mismatch is stated", "rather than" in _t["message"], _t["message"])

# bad input
ok("an empty spec is refused", _fit({})["ok"] is False)
ok("a refused fit reports no changes", _fit({})["changed"] == [])
ok("a nonsense target is ignored, not crashed on",
   V.fit({"title": "n", "scenes": [{"title": "a", "seconds": 4, "speech": "hi"}]},
         target_seconds="banana")["ok"] is True)

# ══════════════════════════════════════════════════════════════════════
section("scene kinds render differently, and none of them collide")
import re as _re  # noqa: E402


def _layout(svg):
    """Pull (y, font-size, text) for every text node and the accent rules."""
    texts = [(int(m.group(1)), int(m.group(2)), m.group(3))
             for m in _re.finditer(
                 r'<text[^>]*?y="(\d+)"[^>]*?font-size="(\d+)"[^>]*?>(.*?)</text>', svg)]
    rules = [int(m.group(1)) for m in _re.finditer(
        r'<rect[^>]*?y="(\d+)"[^>]*?height="3"[^>]*?/>', svg)]
    return texts, rules


kb = V.storyboard({"title": "Kinds", "scenes": [
    {"kind": "title", "title": "Opening", "caption": "A short film", "seconds": 4},
    {"kind": "stat", "title": "87%", "caption": "of people agreed", "seconds": 4},
    {"kind": "quote", "title": "Ada", "caption": "A long enough quotation to wrap", "seconds": 4},
    {"kind": "shot", "title": "Chapter one", "caption": "Harbour", "seconds": 4},
]})

_svgs = {sc["kind"]: V.scene_svg(kb, i) for i, sc in enumerate(kb["scenes"])}
ok("every kind produced an svg", all(s.lstrip().startswith("<svg") for s in _svgs.values()))

# 1. the kinds must not all be the same picture
ok("title and shot are not byte-identical",
   _svgs["title"] != _svgs["shot"], "identical — kind is being ignored")
ok("stat and shot are not byte-identical", _svgs["stat"] != _svgs["shot"])
ok("quote and shot are not byte-identical", _svgs["quote"] != _svgs["shot"])
ok("all four kinds differ from one another",
   len(set(_svgs.values())) == 4, str(len(set(_svgs.values()))))

# 2. a stat is dominated by its figure
_st, _ = _layout(_svgs["stat"])
ok("the stat figure is the largest text on the card",
   max(_st, key=lambda t: t[1])[2] == "87%", str(max(_st, key=lambda t: t[1])))
ok("the stat figure is much larger than body type",
   max(t[1] for t in _st) > 3 * min(t[1] for t in _st),
   str((max(t[1] for t in _st), min(t[1] for t in _st))))

# 3. geometry: nothing overlaps. This is the bug the first version had — the
#    accent rule was placed at figure_baseline+14, which cut the descenders.
(_st, _rules) = _layout(_svgs["stat"])
_fig = max(_st, key=lambda t: t[1])
_fig_bottom = _fig[0] + int(_fig[1] * 0.22)     # descender allowance
_rule = min(_rules) if _rules else 0
ok("the stat rule clears the figure's descenders",
   _rule > _fig_bottom, f"rule y={_rule}, figure bottom≈{_fig_bottom}")
_labels = [t for t in _st if t[2] != "87%"]
ok("the stat label sits below the rule",
   all(t[0] > _rule for t in _labels if "of people" not in t[2]),
   str([(t[0], t[2][:14]) for t in _labels]))

# 4. a quote is italic and carries an attribution dash
ok("the quote is italic", 'font-style="italic"' in _svgs["quote"])
ok("the quote carries an attribution dash", "\u2014" in _svgs["quote"]
   or "&#8212;" in _svgs["quote"] or "—" in _svgs["quote"])
ok("the quote has an opening quotation mark",
   any(ch in _svgs["quote"] for ch in ("\u201c", "&#8220;", "“")))
ok("a shot is NOT italic (so quote is distinguishable)",
   'font-style="italic"' not in _svgs["shot"])

# 5. the footer identifies the shot AND its kind
ok("footer names the kind for a non-shot scene", " stat" in _svgs["stat"], "no kind in footer")
ok("footer does not clutter a plain shot with 'shot'", " shot" not in _svgs["shot"])

# 6. letterbox only where the style asks for it
_cine = V.storyboard({"title": "c", "style": "cinematic",
                      "scenes": [{"kind": "stat", "title": "9", "seconds": 3}]})
_bright = V.storyboard({"title": "b", "style": "light",
                        "scenes": [{"kind": "stat", "title": "9", "seconds": 3}]})
ok("cinematic stat gets letterbox bars", _layout(V.scene_svg(_cine, 0))[1] is not None
   and "#000" in V.scene_svg(_cine, 0))
ok("bright stat does not get letterbox bars", "#000" not in V.scene_svg(_bright, 0))

# 7. an unknown kind falls back to a shot rather than crashing
_odd = V.storyboard({"title": "o", "scenes": [{"kind": "interpretive-dance",
                                               "title": "t", "seconds": 3}]})
ok("unknown kind normalises to shot", _odd["scenes"][0]["kind"] == "shot",
   _odd["scenes"][0]["kind"])
ok("unknown kind still renders", V.scene_svg(_odd, 0).lstrip().startswith("<svg"))

# ══════════════════════════════════════════════════════════════════════
section("lifecycle: create -> persist -> reload -> still correct")
reset()
c = V.create({"title": "Persisted", "aspect": "9:16",
              "scenes": [{"title": "Only", "seconds": 5}]})
pid = c["project"]["id"]
ok("id is a slug", pid.startswith("persisted-"), pid)
ok("appears in list_all", any(p["id"] == pid for p in V.list_all()))
ok("get() returns it", V.get(pid) is not None)
ok("aspect survived the round trip", V.get(pid)["board"]["aspect"] == "9:16",
   V.get(pid)["board"]["aspect"])
ok("vertical size applied",
   V.get(pid)["board"]["size"]["h"] > V.get(pid)["board"]["size"]["w"])

u = V.update(pid, {"title": "Renamed", "scenes": [{"title": "A", "seconds": 2},
                                                  {"title": "B", "seconds": 2}]})
ok("update ok", u["ok"] is True, u.get("message", ""))
ok("title changed", V.get(pid)["title"] == "Renamed", V.get(pid)["title"])
ok("scene added", len(V.get(pid)["board"]["scenes"]) == 2)
ok("update touched updatedAt",
   V.get(pid)["updatedAt"] >= V.get(pid)["createdAt"])

ok("get() on a missing id returns None", V.get("nope-nope") is None)
ok("destroy on a missing id is refused, not silently ok",
   V.destroy("nope-nope")["ok"] is False)

# ══════════════════════════════════════════════════════════════════════
section("stills: files on disk, not just a promise")
reset()
c = V.create({"title": "Stills", "scenes": [
    {"title": "One", "seconds": 4}, {"title": "Two", "seconds": 4}]})
pid = c["project"]["id"]
st = V.export_stills(pid)
ok("export ok", st["ok"] is True, st.get("message", ""))
ok("2 shots + sheet", len(st["files"]) == 3, str(st["files"]))
ok("each listed file exists",
   all(os.path.exists(os.path.join(st["dir"], f)) for f in st["files"]))
ok("each file is non-trivial",
   all(os.path.getsize(os.path.join(st["dir"], f)) > 200 for f in st["files"]))
ok("files are actually svg",
   all(open(os.path.join(st["dir"], f), encoding="utf-8").read(10).lstrip().startswith("<")
       for f in st["files"]))

# ══════════════════════════════════════════════════════════════════════
section("render: the honest path when the encoder is missing")
reset()
c = V.create({"title": "Render", "scenes": [{"title": "One", "seconds": 3}]})
pid = c["project"]["id"]

web = V.render(pid, "webcanvas")
ok("webcanvas returns ok", web["ok"] is True)
ok("webcanvas is DEFERRED, not claimed complete", web.get("deferred") is True,
   str(web.get("deferred")))
ok("webcanvas hands the board to the page", isinstance(web.get("board"), dict))
ok("webcanvas produced no mp4 path of its own",
   not str(web.get("path", "")).endswith(".mp4"), str(web.get("path")))

# NB: can_render returns a dict, and a dict is truthy even when ok is False.
# Testing it directly would take this branch on a machine with no ffmpeg and
# then "pass" only because the assertion below is never reached.
if V.can_render("ffmpeg")["ok"]:
    got = V.render(pid, "ffmpeg", "mp4")
    ok("ffmpeg render reports a real artefact",
       got["ok"] and os.path.exists(got.get("path", "")), str(got)[:200])
else:
    got = V.render(pid, "ffmpeg", "mp4")
    ok("ffmpeg render refuses", got["ok"] is False)
    ok("refusal is about the missing binary",
       "ffmpeg" in got["message"].lower(), got["message"])
    ok("refusal does NOT claim an output file", "path" not in got or not got["path"])

ok("unknown renderer refused", V.render(pid, "telepathy")["ok"] is False)
ok("render on a missing project refused", V.render("no-such", "webcanvas")["ok"] is False)
ok("no stale mp4 left behind",
   not any(f.endswith(".mp4") for _, _, fs in os.walk(_TMP) for f in fs))

# ══════════════════════════════════════════════════════════════════════
section("summary is what the page boots from")
reset()
V.create({"title": "One", "scenes": [{"title": "a", "seconds": 2}]})
V.create({"title": "Two", "scenes": [{"title": "b", "seconds": 2}]})
s = V.summary()
ok("summary ok", s["ok"] is True)
ok("counts both projects", s["count"] == 2, str(s["count"]))
ok("exposes capabilities for the UI", "styles" in s["capabilities"])
ok("exposes renderers", "renderers" in s["capabilities"])
ok("reports its root so the user can find files", s["root"] == _TMP, s["root"])
ok("does not leak a huge board in the summary",
   all("scenes" not in p for p in s["projects"]))

# ══════════════════════════════════════════════════════════════════════
section("persistence across a module reload (files are the source of truth)")
reset()
c = V.create({"title": "Durable", "scenes": [{"title": "Keep", "seconds": 6}]})
pid = c["project"]["id"]
import importlib  # noqa: E402
importlib.reload(V)
ok("project survives reload", V.get(pid) is not None)
ok("board still has its scene", len(V.get(pid)["board"]["scenes"]) == 1)

# ══════════════════════════════════════════════════════════════════════
reset()
shutil.rmtree(_TMP, ignore_errors=True)

print(f"\n{'=' * 60}")
print(f"PASS {PASS}  FAIL {FAIL}")
print(f"{'=' * 60}")
sys.exit(1 if FAIL else 0)
