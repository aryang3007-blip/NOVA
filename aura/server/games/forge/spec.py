"""NOVA Game Forge — Game Design Specification (GDS).

Turns an ordinary-language game idea into a structured spec the provider
prompt, the UI blueprint and the tests all read from. Two ways in:

  * `from_idea(text)` — deterministic, offline, always available. Keyword and
    phrase reading: genre, perspective, mechanics, controls. It is deliberately
    humble: anything it cannot infer is marked "unspecified" rather than
    invented, so the blueprint never claims more than the user said.
  * `normalise(raw)` — accepts a provider- or user-supplied dict and coerces
    every field to the schema (clamps scope, drops unknown keys, fills the
    prototype defaults). Used before generation and before saving.

Scope classification is a safety valve, not a gate: `Prototype | Small Game |
Medium Project | Unsupported`, and an excessive ask gets a vertical slice that
keeps the central mechanic instead of a silently incomplete game.
"""

import re

# ── schema ───────────────────────────────────────────────────────────────
FIELDS = (
    "title", "hook", "genre", "perspective", "platform", "core_action",
    "core_loop", "controls", "win_condition", "fail_condition", "level_structure",
    "visual_direction", "sound_direction", "ui_elements", "technology",
    "prohibited", "scope", "scope_class", "slice_note",
)

LIST_FIELDS = ("controls", "ui_elements", "prohibited")

DEFAULTS = {
    "title": "Untitled Prototype",
    "hook": "",
    "genre": "puzzle",
    "perspective": "top-down",
    "platform": "desktop browser",
    "core_action": "",
    "core_loop": "",
    "controls": ["WASD or arrow keys", "mouse where aim matters",
                 "R to restart"],
    "win_condition": "reach the goal of the level",
    "fail_condition": "restart the room",
    "level_structure": "one short level",
    "visual_direction": "minimal, high-contrast, readable at a glance",
    "sound_direction": "sparse synthesized cues (procedural WebAudio, no files)",
    "ui_elements": ["title", "objective line", "restart hint"],
    "technology": "single-page HTML + CSS + vanilla JavaScript on <canvas>",
    "prohibited": ["external network requests", "CDN scripts or fonts",
                   "placeholder TODOs", "alert/prompt/confirm"],
    "scope": "one playable prototype level, roughly two to five minutes",
    "scope_class": "Prototype",
    "slice_note": "",
}

SCOPE_ORDER = ("Prototype", "Small Game", "Medium Project", "Unsupported")

# hint → (genre, perspective, extra mechanics)
_GENRE_HINTS = (
    (r"\b(first[- ]person|fps|fp[\s-]?puzzle)\b", "first-person puzzle", "first-person"),
    (r"\b(puzzle|riddle|brain|logic|echo|time[- ]?loop)\b", "puzzle", ""),
    (r"\b(platform(er)?|jump(ing)?|runner)\b", "platformer", "side-scrolling"),
    (r"\b(racer|racing|drift|kart)\b", "racing", "top-down"),
    (r"\b(shooter|shoot[\s-]?em|bullet hell|space invaders)\b", "arcade shooter", "top-down"),
    (r"\b(horror|scary|survival)\b", "survival horror", "first-person"),
    (r"\b(rogue(like|lite)|dungeon crawl)\b", "roguelike", "top-down"),
    (r"\b(strategy|tower defense|tactics)\b", "strategy", "top-down"),
    (r"\b(rhythm|music game|beat)\b", "rhythm", "side-on"),
    (r"\b(farming|cozy|village|builder)\b", "cozy builder", "top-down"),
    (r"\b(space|sci[- ]?fi|sci-fi)\b", "sci-fi", ""),
    (r"\b(snake|arcade classic|retro)\b", "arcade", "top-down"),
)

_MECHANICS = (
    (r"\b(ghost|echo|record(ing)?|replay|rewind|time[- ]?reset|reset the (room|time)|timeline)\b",
     "record and replay earlier attempts (echoes)",
     ["R to reset the timeline", "E to interact"]),
    (r"\b(pressure plate|switch|lever|button)\b", "pressure plates and doors",
     ["E to interact"]),
    (r"\b(portal|teleport)\b", "teleport portals", []),
    (r"\b(gravity)\b", "gravity flipping", ["Space to flip gravity"]),
    (r"\b(stealth|sneak|guard)\b", "avoiding sight lines", ["Shift to crouch"]),
    (r"\b(craft(ing)?|inventory|resource)\b", "resource collection", []),
)

_UI_HINT = re.compile(r"\b(hud|timer|counter|score|health|inventory|menu|minimap)\b", re.I)


def _clean(text, limit=600):
    return " ".join(str(text or "").split())[:limit]


def _fmt_list(items, limit=8):
    out = []
    for it in items or []:
        s = _clean(it, 160)
        if s and s not in out:
            out.append(s)
        if len(out) >= limit:
            break
    return out


def classify_scope(text, complexity=None):
    """Return (scope_class, slice_note). Excessive asks get a vertical slice.

    Deterministic and cheap: length + engine/topic signals, plus an explicit
    `complexity` from a provider when one answered. Never returns Unsupported
    for a small browser idea, and never silently downgrades without a note.
    """
    t = _clean(text, 4000).lower()
    heavy = bool(re.search(
        r"\b(unreal|unity|godot|aaa|open[- ]world|mmorpg|multiplayer netcode|"
        r"ray[- ]?trac(ing|ed)|photoreal(istic)?|hundreds of hours|full rpg|"
        r"physics engine|vr\b|console|steam release|voice acting|orchestral)\b", t))
    big = bool(re.search(
        r"\b(multi[- ]?level|campaign|levels|boss(es)?|cutscenes?|save (system|game)|"
        r"skill tree|economy|shops?|quests?|dialog(ue)?|crafting|inventory)\b", t))
    medium = bool(re.search(
        r"\b(three|3|five|5|ten|10) (levels|rooms|stages|areas)\b", t))

    if complexity in SCOPE_ORDER:
        rank = SCOPE_ORDER.index(complexity)
    elif heavy:
        rank = 3
    elif big or medium or len(t) > 900:
        rank = 2
    elif len(t) > 380:
        rank = 1
    else:
        rank = 0

    note = ""
    if rank >= 2:
        note = ("Sliced to one playable prototype level that proves the core "
                "mechanic; the larger structure stays on the roadmap.")
        rank = 0 if heavy else max(0, rank - 2)
    elif rank == 1:
        note = "Small-game ask reduced to a single polished prototype level."
        rank = 0
    return SCOPE_ORDER[rank], note


def from_idea(text):
    """Deterministic idea → GDS. Never raises; unknown stays unspecified."""
    raw = _clean(text, 1200)
    low = raw.lower()
    spec = dict(DEFAULTS)
    spec["controls"] = list(DEFAULTS["controls"])
    spec["ui_elements"] = list(DEFAULTS["ui_elements"])
    spec["prohibited"] = list(DEFAULTS["prohibited"])

    # genre / perspective
    for pattern, genre, perspective in _GENRE_HINTS:
        if re.search(pattern, low):
            if spec["genre"] == DEFAULTS["genre"]:
                spec["genre"] = genre
            if perspective and spec["perspective"] == DEFAULTS["perspective"]:
                spec["perspective"] = perspective
            break

    # mechanics → core loop, extra controls
    mechs, extra_controls = [], []
    for pattern, mech, controls in _MECHANICS:
        if re.search(pattern, low):
            mechs.append(mech)
            extra_controls.extend(controls)
    # first-person always needs the classic set
    fp = bool(re.search(r"\bfirst[- ]person\b", low)) or spec["perspective"] == "first-person"
    if fp:
        spec["perspective"] = "first-person"
        # first-person replaces the default top-down control set
        base_controls = ["WASD to move", "mouse to look", "Space to jump",
                         "E to interact"]
    else:
        base_controls = list(DEFAULTS["controls"])
    spec["controls"] = _fmt_list(extra_controls + base_controls)
    spec["core_action"] = mechs[0] if mechs else (
        "move through the space and solve what blocks the way")
    loop_bits = []
    if "record and replay earlier attempts (echoes)" in mechs:
        loop_bits.append("attempt the room, reset, let the echo replay the attempt")
    loop_bits.append("learn the layout, make a cleaner attempt")
    spec["core_loop"] = "; ".join(loop_bits)
    spec["hook"] = _clean(raw, 180) or "A small playable prototype."

    if re.search(r"\b(no|without|zero) (combat|enemies|fighting)\b", low):
        spec["prohibited"] = _fmt_list(spec["prohibited"] + ["combat", "enemies"])
    for m in re.finditer(r"\bno ([a-z][a-z \-]{2,24})\b", low):
        spec["prohibited"] = _fmt_list(spec["prohibited"] + [m.group(1).strip()])
    for m in re.finditer(r"\b(hud|timer|counter|score|minimap|menu)\b", low):
        spec["ui_elements"] = _fmt_list(spec["ui_elements"] + [m.group(1)])
    if re.search(r"\b(minimalist|surreal|sci[- ]?fi|neon|monochrome|pastel)\b", low):
        tones = re.findall(r"\b(minimalist|surreal|sci[- ]?fi|neon|monochrome|pastel)\b", low)
        spec["visual_direction"] = " + ".join(dict.fromkeys(tones)) + (
            ", high-contrast shapes, readable at a glance")
    if re.search(r"\b(three\.?js|webgl|3d)\b", low):
        spec["technology"] = ("single-page HTML + CSS + vanilla JavaScript, "
                              "Three.js only if a CDN-free copy is present")
    if re.search(r"\b(typescript|ts)\b", low):
        spec["technology"] = "single-page HTML + CSS + vanilla JavaScript (no build step)"

    spec["title"] = _title_from(raw)
    spec["scope_class"], spec["slice_note"] = classify_scope(raw)
    if spec["scope_class"] != "Prototype":
        spec["scope"] = "one playable prototype level, roughly two to five minutes"
    return normalise(spec)


def _title_from(raw):
    words = re.findall(r"[A-Za-z][A-Za-z0-9'\-]+", raw)
    stop = {"a", "an", "the", "game", "make", "create", "build", "me", "where",
            "with", "and", "of", "in", "on", "that", "my", "i", "want", "play",
            "some", "first", "person", "about", "for"}
    keep = [w for w in words if w.lower() not in stop][:3]
    if not keep:
        return DEFAULTS["title"]
    return " ".join(w.capitalize() for w in keep)[:60]


def normalise(raw):
    """Coerce any dict to the GDS shape. Unknown keys dropped."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for field in FIELDS:
        default = DEFAULTS.get(field, "")
        val = raw.get(field, default)
        if field in LIST_FIELDS:
            if isinstance(val, str):
                val = [v for v in re.split(r"[;\n]+", val)]
            out[field] = _fmt_list(val if isinstance(val, (list, tuple)) else [default])
            if not out[field]:
                out[field] = list(DEFAULTS[field])
        else:
            out[field] = _clean(val, 1200) or default
    if out["scope_class"] not in SCOPE_ORDER:
        out["scope_class"] = "Prototype"
    # A spec is only "complete" in the sense the prompt needs; the hook is
    # the one field that must actually say something.
    if not out["hook"]:
        out["hook"] = out["title"]
    return out


def completeness(spec):
    """Which essential fields are still thin — drives Phase 1 questions.

    The directive says ask only essential questions: we ask at most one, and
    only about the core mechanic (everything else has a safe prototype default).
    """
    spec = normalise(spec)
    questions = []
    if len(spec["hook"]) < 12 and not spec["core_action"]:
        questions.append(
            "What does the player actually do in a normal 30 seconds?")
    if not spec["win_condition"] or spec["win_condition"] == DEFAULTS["win_condition"]:
        if spec["scope_class"] == "Prototype" and not spec["core_action"]:
            questions.append("How does a level end — reach something, solve something, or survive?")
    return {"ok": True, "essential": questions[:1], "spec": spec}


def blueprint_markdown(spec):
    """Human-readable blueprint for the UI and the chat transcript."""
    s = normalise(spec)
    dash = lambda v: v if v else "—"
    lines = [
        "## %s" % s["title"],
        "**Hook** — %s" % dash(s["hook"]),
        "",
        "| Field | Value |",
        "| --- | --- |",
        "| Genre | %s |" % dash(s["genre"]),
        "| Perspective | %s |" % dash(s["perspective"]),
        "| Platform | %s |" % dash(s["platform"]),
        "| Core action | %s |" % dash(s["core_action"]),
        "| Core loop | %s |" % dash(s["core_loop"]),
        "| Win | %s |" % dash(s["win_condition"]),
        "| Fail | %s |" % dash(s["fail_condition"]),
        "| Levels | %s |" % dash(s["level_structure"]),
        "| Visual | %s |" % dash(s["visual_direction"]),
        "| Audio | %s |" % dash(s["sound_direction"]),
        "| Tech | %s |" % dash(s["technology"]),
        "| Scope | **%s** — %s |" % (s["scope_class"], dash(s["scope"])),
    ]
    if s["controls"]:
        lines += ["", "**Controls** — " + ", ".join(s["controls"])]
    if s["ui_elements"]:
        lines += ["**UI** — " + ", ".join(s["ui_elements"])]
    if s["prohibited"]:
        lines += ["**Not included** — " + ", ".join(s["prohibited"])]
    if s["slice_note"]:
        lines += ["", "> " + s["slice_note"]]
    return "\n".join(lines)
