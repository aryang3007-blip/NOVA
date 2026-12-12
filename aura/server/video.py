"""
AURA :: Video Production  (studio)
==================================
A video, reduced to what it is: a timeline of shots, each with a duration, a
picture and a sound. Everything else -- codecs, muxers, keyframes -- is a
delivery detail.

WHY THIS MODULE IS SHAPED LIKE THIS
-----------------------------------
The obvious way to build "video production" is to shell out to ffmpeg and call
it a day. That fails twice:

  1. ffmpeg is not installed here and cannot be assumed anywhere. A studio that
     only works with ffmpeg present is a studio that mostly does not work.
  2. "Make me a video" is not ffmpeg's problem. Deciding the SHOTS is.

So the split is deliberate:

  STORYBOARD   pure data. Scenes, durations, narration, on-screen text,
               transitions, a soundtrack. Produced here, editable by the user,
               renderable anywhere. This is the part that carries the value.
  RENDER       delegated to a backend. Renderers are probed, and a renderer
               that is missing reports available:false with the reason. A
               render never reports success it did not achieve.

Three renderers ship:

  webcanvas  The BROWSER draws the frames and MediaRecorder encodes them into
             a real .webm. Genuinely works with no dependencies.
  ffmpeg     Shells out to ffmpeg for MP4/H.264, when ffmpeg exists.
  stills     One SVG per shot plus a contact sheet. Always works.

The narration is never faked. `speech` in a scene is text; whether it is spoken
aloud is the voice subsystem's business, and the storyboard does not claim it.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

MAX_SCENES = 60
MAX_SECONDS = 900
MIN_SCENE_SECONDS = 0.4
MAX_TITLE = 120
MAX_NARRATION = 2000
MAX_FIELD = 800

_lock = threading.RLock()
_projects: dict = {}
_events: list = []
_MAX_EVENTS = 300


def _now() -> float:
    return time.time()


def _log(what: str, **extra) -> None:
    # Name the trace parameter `what`: callers pass kind= as a FIELD, and a
    # positional/keyword collision there is a TypeError.
    _events.append({"kind": what, "at": _now(), **extra})
    if len(_events) > _MAX_EVENTS:
        del _events[: len(_events) - _MAX_EVENTS]


def recent(limit: int = 60) -> list:
    return list(reversed(_events))[: max(1, min(300, int(limit or 60)))]


STYLES = {
    "cinematic": {
        "label": "Cinematic",
        "bg": "#08080c", "fg": "#f2f2f7", "accent": "#f0b429",
        "muted": "#8d8d99", "gradient": ["#08080c", "#1a1420"],
        "font": "Georgia, serif",
        "letterbox": True, "note": "Wide, dark, letterboxed. Gold accent.",
    },
    "documentary": {
        "label": "Documentary",
        "bg": "#0d1117", "fg": "#e6edf3", "accent": "#58a6ff",
        "muted": "#8b949e", "gradient": ["#0d1117", "#161b22"],
        "font": "Helvetica, Arial, sans-serif",
        "letterbox": False, "note": "Clean and neutral, blue accent.",
    },
    "retro": {
        "label": "Retro CRT",
        "bg": "#12070a", "fg": "#ffd9a0", "accent": "#ff5f56",
        "muted": "#a8705a", "gradient": ["#12070a", "#2a0f14"],
        "font": "Courier New, monospace",
        "letterbox": False, "note": "Warm scanline feel, monospace type.",
    },
    "neon": {
        "label": "Neon",
        "bg": "#05010d", "fg": "#f4e8ff", "accent": "#22e6ff",
        "muted": "#9a86c4", "gradient": ["#05010d", "#160a2a"],
        "font": "Menlo, monospace",
        "letterbox": False, "note": "High-contrast cyan on near-black.",
    },
    "light": {
        "label": "Bright",
        "bg": "#f7f7f4", "fg": "#16161a", "accent": "#d1365b",
        "muted": "#6b6b76", "gradient": ["#f7f7f4", "#e8e8e2"],
        "font": "Helvetica, Arial, sans-serif",
        "letterbox": False, "note": "Light background for slides and tutorials.",
    },
}

TRANSITIONS = {
    "cut":   {"label": "Cut",   "seconds": 0.0},
    "fade":  {"label": "Fade",  "seconds": 0.5},
    "slide": {"label": "Slide", "seconds": 0.4},
    "zoom":  {"label": "Zoom",  "seconds": 0.5},
    "wipe":  {"label": "Wipe",  "seconds": 0.4},
}

ASPECTS = {
    "16:9": {"w": 1920, "h": 1080, "label": "Landscape 16:9"},
    "9:16": {"w": 1080, "h": 1920, "label": "Vertical 9:16"},
    "1:1":  {"w": 1080, "h": 1080, "label": "Square 1:1"},
    "4:5":  {"w": 1080, "h": 1350, "label": "Portrait 4:5"},
    "21:9": {"w": 2560, "h": 1080, "label": "Widescreen 21:9"},
}


def _clean(text, limit: int = MAX_FIELD) -> str:
    """
    Collapse whitespace and cap length. Deliberately NOT an HTML escaper: the
    storyboard is data, and whatever draws it is responsible for escaping.
    Doing it here would double-escape in the browser and corrupt drawtext.
    """
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s[:limit]


def _clean_multiline(text, limit: int = MAX_NARRATION) -> str:
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return s[:limit]


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")
    return s[:48] or "untitled"


def _scene(raw: dict, index: int, style: dict) -> dict:
    """Normalise one scene. Every field has a defensible default."""
    dur = raw.get("seconds", raw.get("duration", 4))
    try:
        dur = float(dur)
    except (TypeError, ValueError):
        dur = 4.0
    dur = max(MIN_SCENE_SECONDS, min(120.0, dur))

    trans = str(raw.get("transition") or "fade").lower()
    if trans not in TRANSITIONS:
        trans = "fade"

    kind = str(raw.get("kind") or "shot").lower()
    if kind not in ("shot", "title", "quote", "stat", "outro"):
        kind = "shot"

    return {
        "id": _clean(raw.get("id"), 24) or f"s{index + 1}",
        "kind": kind,
        "title": _clean(raw.get("title"), MAX_TITLE),
        "speech": _clean_multiline(raw.get("speech") or raw.get("narration")),
        "caption": _clean(raw.get("caption"), 300),
        "detail": _clean_multiline(raw.get("detail"), MAX_FIELD),
        "seconds": round(dur, 2),
        "transition": trans,
        "image": _clean(raw.get("image"), 600),
        "accent": _clean(raw.get("accent"), 16) or style["accent"],
    }


def _soundtrack(raw) -> dict:
    r = raw if isinstance(raw, dict) else {}
    mood = str(r.get("mood") or "neutral").lower()
    if mood not in ("neutral", "calm", "tense", "uplifting", "sombre", "playful"):
        mood = "neutral"
    try:
        vol = float(r.get("volume", 0.18))
    except (TypeError, ValueError):
        vol = 0.18
    track = _clean(r.get("track"), 200)
    return {
        "mood": mood,
        "volume": round(max(0.0, min(1.0, vol)), 2),
        "track": track,
        # Honest: this module never synthesises audio. No track means silence,
        # and the board says so rather than implying a score it cannot produce.
        "silent": not track,
    }


def storyboard(spec: dict) -> dict:
    """
    Turn a loose spec into a complete, self-consistent storyboard.

    The spec may be as thin as {"title": "...", "scenes": [{"title": "..."}]};
    everything else is derived. What this does NOT do is invent footage -- a
    scene with no image is a typographic card, and says so via needsImage.
    """
    spec = spec if isinstance(spec, dict) else {}
    style_id = str(spec.get("style") or "cinematic").lower()
    if style_id not in STYLES:
        style_id = "cinematic"
    style = STYLES[style_id]

    aspect = str(spec.get("aspect") or "16:9")
    if aspect not in ASPECTS:
        aspect = "16:9"

    raw_scenes = spec.get("scenes")
    if not isinstance(raw_scenes, list) or not raw_scenes:
        # A one-scene film from a bare title is a valid ask; an empty spec is
        # not -- refuse rather than manufacture a blank video.
        if _clean(spec.get("title")):
            raw_scenes = [{"kind": "title", "title": spec.get("title"),
                           "speech": spec.get("narration") or ""}]
        else:
            return {"ok": False,
                    "message": "A video needs at least one scene, or a title to open with."}

    if len(raw_scenes) > MAX_SCENES:
        # Silently slicing the list would hand back a different video from the
        # one asked for, and the user would only find out at render time. Refuse
        # and say by how much.
        return {"ok": False,
                "message": f"That is {len(raw_scenes)} scenes; the limit is "
                           f"{MAX_SCENES}. Split it into two videos."}

    scenes = []
    for i, s in enumerate(raw_scenes):
        if not isinstance(s, dict):
            continue
        scenes.append(_scene(s, i, style))
    if not scenes:
        return {"ok": False, "message": "None of those scenes could be read."}

    total = sum(s["seconds"] for s in scenes)
    if total > MAX_SECONDS:
        return {"ok": False,
                "message": f"That is {int(total)}s of video; the limit is {MAX_SECONDS}s."}

    timed = 0.0
    for i, s in enumerate(scenes):
        s["start"] = round(timed, 2)
        timed += s["seconds"]
        s["end"] = round(timed, 2)
        # The overlap a transition steals from the NEXT scene. Reported so the
        # renderer and the UI agree on the real running time.
        s["tail"] = TRANSITIONS[s["transition"]]["seconds"] if i < len(scenes) - 1 else 0.0
        s["needsImage"] = not s["image"]
        if s["image"]:
            s["render"] = "image"
        else:
            s["render"] = "card"
        # Per-shot, not just per-board: "the narration is 4s too long" is
        # useless if you cannot see WHICH shot to lengthen.
        s["spokenSeconds"] = round(len(s["speech"].split()) / 150 * 60, 1)
        s["overrun"] = bool(s["speech"]) and s["spokenSeconds"] > s["seconds"] + 0.5

    running = round(timed - sum(s["tail"] for s in scenes), 2)
    words = sum(len(s["speech"].split()) for s in scenes)
    # 150 wpm is a normal narration pace; use it to tell the user whether the
    # script actually fits the time they allocated.
    spoken = round(words / 150 * 60, 1)

    return {
        "ok": True,
        "title": _clean(spec.get("title"), MAX_TITLE) or "Untitled",
        "subtitle": _clean(spec.get("subtitle"), 200),
        "style": style_id,
        "styleSpec": style,
        "aspect": aspect,
        "size": ASPECTS[aspect],
        "scenes": scenes,
        "soundtrack": _soundtrack(spec.get("soundtrack")),
        "totals": {
            "scenes": len(scenes),
            "seconds": round(timed, 2),
            "runningSeconds": running,
            "words": words,
            "spokenSeconds": spoken,
            # If the narration needs more time than the pictures give it, that
            # is a fact the user needs BEFORE rendering, not after.
            "overruns": spoken > running + 0.5,
        },
        "capabilities": capabilities(),
    }


def fit(spec: dict, target_seconds=None, min_scene: float = 1.5) -> dict:
    """Adjust a board so the narration fits, and say exactly what changed.

    A parse that reports "4.2s too long" without offering a fix is only half a
    feature. This is the other half: it either returns a board whose spoken
    length fits its running time, or it refuses and says why.

    Two levers, applied in that order:
      1. LENGTHEN the shots that are too short. Cheapest change, and it does
         not touch the words.
      2. Distribute any remaining shortfall across every shot evenly.

    It never shortens a shot below `min_scene` and never truncates narration —
    cutting the user's words is a decision for the user, not for a duration
    calculator. If the script cannot fit even after lengthening, it refuses.

    Returns {ok, board, changed: [{index, from, to, reason}], message}.
    """
    base = storyboard(spec)
    if not base.get("ok"):
        return {"ok": False, "message": base.get("message", "That board could not be read."),
                "changed": []}

    # Belt and braces: storyboard() already builds fresh scene dicts, so the
    # caller's spec is safe today. This copy keeps that true if _scene() ever
    # starts reusing its input. It is defensive, not load-bearing — a mutation
    # test cannot distinguish it, and pretending otherwise would be a lie.
    board = json.loads(json.dumps(base))
    scenes = board["scenes"]

    if not any(sc["speech"] for sc in scenes):
        return {"ok": True, "board": board, "changed": [],
                "message": "Nothing is spoken in this board, so there is nothing to fit."}

    min_scene = max(MIN_SCENE_SECONDS, float(min_scene or 1.5))
    changed = []

    # ── lever 1: lengthen the shots that cannot hold their own line ──
    for i, sc in enumerate(scenes):
        if not sc["speech"]:
            continue
        need = sc["spokenSeconds"] + 0.5          # a half-second to breathe
        if need > sc["seconds"]:
            new = max(min_scene, min(120.0, round(need, 1)))
            if abs(new - sc["seconds"]) > 0.01:
                changed.append({"index": i, "from": sc["seconds"], "to": new,
                                "reason": f"the line needs {sc['spokenSeconds']}s"})
                sc["seconds"] = new

    # ── lever 2: spread any remaining shortfall evenly ──
    def _spoken(b):
        return sum(len(sc["speech"].split()) for sc in b["scenes"]) / 150 * 60

    def _running(b):
        return sum(sc["seconds"] for sc in b["scenes"]) - sum(sc["tail"] for sc in b["scenes"])

    rebuild = lambda b: storyboard({**spec, "scenes": b["scenes"]})

    # Re-derive timing after lever 1 so the totals are consistent.
    board = rebuild(board)
    if not board.get("ok"):
        return {"ok": False, "message": board.get("message", "That board could not be read."),
                "changed": changed}

    shortfall = board["totals"]["spokenSeconds"] - board["totals"]["runningSeconds"]
    if shortfall > 0.5:
        # Add the shortfall plus a margin, split across every shot, then rebuild
        # so the transition tails are accounted for again.
        bump = (shortfall + 1.0) / max(1, len(board["scenes"]))
        scenes2 = [dict(sc) for sc in board["scenes"]]
        for sc in scenes2:
            sc["seconds"] = round(min(120.0, max(min_scene, sc["seconds"] + bump)), 1)
        board = storyboard({**spec, "scenes": scenes2})
        if not board.get("ok"):
            return {"ok": False, "message": board.get("message"), "changed": changed}
        for i, sc in enumerate(board["scenes"]):
            old = next((c for c in changed if c["index"] == i), None)
            if not old:
                changed.append({"index": i, "from": scenes[i]["seconds"],
                                "to": sc["seconds"],
                                "reason": "spread to cover the remaining narration"})

        # One more pass: the bump may itself have introduced overruns on the
        # longest lines. Lengthening is cheap; refusing is honest.
        for i, sc in enumerate(board["scenes"]):
            if sc["overrun"]:
                target = round(sc["spokenSeconds"] + 0.5, 1)
                if target <= 120.0:
                    fixed = [dict(c) for c in board["scenes"]]
                    fixed[i]["seconds"] = target
                    board = storyboard({**spec, "scenes": fixed})
                    existing = next((c for c in changed if c["index"] == i), None)
                    if existing:
                        existing["to"] = target
                    else:
                        changed.append({"index": i, "from": scenes[i]["seconds"],
                                        "to": target, "reason": "still overran after spreading"})

    over = board["totals"]["overruns"] or any(sc["overrun"] for sc in board["scenes"])
    total = board["totals"]["seconds"]

    if over:
        return {"ok": False, "board": board, "changed": changed,
                "message": (f"Still {board['totals']['spokenSeconds']}s of narration against "
                            f"{board['totals']['runningSeconds']}s of pictures. "
                            f"Shorten the script — lengthening every shot would push the "
                            f"video past {MAX_SECONDS}s, and cutting your words is your "
                            f"decision, not mine.")}
    if total > MAX_SECONDS:
        return {"ok": False, "board": board, "changed": changed,
                "message": f"Fitting the narration would make the video {int(total)}s, "
                           f"past the {MAX_SECONDS}s limit. Split it in two."}

    if target_seconds:
        try:
            target_seconds = float(target_seconds)
        except (TypeError, ValueError):
            target_seconds = None
    if target_seconds and abs(total - target_seconds) > 1.0:
        return {"ok": True, "board": board, "changed": changed,
                "message": (f"Every line now fits, but the board runs {total:.1f}s rather "
                            f"than the {target_seconds:.0f}s you asked for. Lengthening is "
                            f"the only lever that keeps your words intact.")}

    return {"ok": True, "board": board, "changed": changed,
            "message": (f"Fits: {board['totals']['spokenSeconds']}s spoken against "
                        f"{board['totals']['runningSeconds']}s of pictures, "
                        f"{len(changed)} shot(s) changed.")}


def capabilities() -> dict:
    return {
        "styles": {k: {"label": v["label"], "note": v["note"]} for k, v in STYLES.items()},
        "transitions": TRANSITIONS,
        "aspects": ASPECTS,
        "renderers": renderers(),
        "maxScenes": MAX_SCENES,
        "maxSeconds": MAX_SECONDS,
    }


def _ffmpeg_path():
    return shutil.which("ffmpeg")


def renderers() -> dict:
    ff = _ffmpeg_path()
    return {
        "webcanvas": {
            "label": "Browser canvas (WebM)",
            "available": True,
            "outputs": ["webm"],
            "note": "The page draws every frame and MediaRecorder encodes them. "
                    "Needs nothing installed, works today.",
        },
        "ffmpeg": {
            "label": "ffmpeg (MP4 / H.264)",
            "available": bool(ff),
            "outputs": ["mp4", "webm", "gif"] if ff else [],
            "path": ff or "",
            "note": (f"ffmpeg found at {ff}." if ff else
                     "ffmpeg is not installed, so MP4 rendering is unavailable. "
                     "Use the browser canvas renderer, or install ffmpeg."),
        },
        "stills": {
            "label": "Storyboard stills (SVG)",
            "available": True,
            "outputs": ["svg"],
            "note": "One SVG per shot plus a contact sheet. Needs nothing, and "
                    "is the right output for reviewing the board.",
        },
    }


def can_render(target: str) -> dict:
    r = renderers().get(target)
    if not r:
        return {"ok": False, "message": f"Unknown renderer {target!r}. "
                                        f"Known: {', '.join(renderers())}."}
    if not r["available"]:
        return {"ok": False, "renderer": target, "available": False,
                "message": r["note"]}
    return {"ok": True, "renderer": target, "available": True}


def _esc(text) -> str:
    return (str(text or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _wrap(text: str, per_line: int) -> list:
    words = str(text or "").split()
    lines, cur = [], ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= per_line:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _footer(board, sc, index, W, H, pad, small_px, st, accent) -> str:
    """Rule + timecode, so a still is identifiable on its own."""
    return (
        f'<rect x="{pad}" y="{H - pad - 40}" width="{int(W * 0.12)}" '
        f'height="3" fill="{accent}"/>'
        f'<text x="{pad}" y="{H - pad}" fill="{_esc(st["muted"])}" '
        f'font-family="monospace" font-size="{small_px}">'
        f'{index + 1:02d} / {len(board["scenes"]):02d}   '
        f'{sc["start"]:.1f}s-{sc["end"]:.1f}s   {sc["transition"]}'
        f'{(chr(32) + sc["kind"]) if sc.get("kind") not in (None, "shot") else ""}</text>')


def _letterbox(W, H, st) -> list:
    if not st.get("letterbox"):
        return []
    bar = int(H * 0.06)
    return [f'<rect width="{W}" height="{bar}" fill="#000"/>',
            f'<rect y="{H - bar}" width="{W}" height="{bar}" fill="#000"/>']


def scene_svg(board: dict, index: int) -> str:
    """One shot as a standalone SVG at the board's real pixel size.

    Returns "" for an index that does not exist rather than raising: the caller
    is a route handler, and an IndexError there becomes a 500 with an HTML
    traceback where the UI expected JSON.
    """
    scenes = (board or {}).get("scenes") or []
    try:
        sc = scenes[int(index)]
    except (IndexError, TypeError, ValueError):
        return ""
    st = board["styleSpec"]
    W, H = board["size"]["w"], board["size"]["h"]
    pad = int(W * 0.08)
    accent = _esc(sc.get("accent") or st["accent"])

    # Type scale derives from frame width so a 9:16 board does not get 16:9
    # type. Clamped so extremes stay legible.
    title_px = max(28, min(96, int(W * 0.055)))
    body_px = max(16, min(40, int(W * 0.024)))
    small_px = max(11, min(22, int(W * 0.014)))

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="{_esc(sc["title"] or board["title"])}">',
        "<defs>",
        f'<linearGradient id="g{index}" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{_esc(st["gradient"][0])}"/>'
        f'<stop offset="1" stop-color="{_esc(st["gradient"][1])}"/></linearGradient>',
        "</defs>",
        f'<rect width="{W}" height="{H}" fill="url(#g{index})"/>',
    ]

    if sc.get("image"):
        # An explicit image is drawn as a labelled band, not a fake photo.
        bh = int(H * 0.34)
        parts.append(
            f'<rect x="{pad}" y="{pad}" width="{W - 2 * pad}" height="{bh}" '
            f'fill="none" stroke="{accent}" stroke-width="2" '
            f'stroke-dasharray="8 6" opacity="0.55"/>')
        parts.append(
            f'<text x="{W // 2}" y="{pad + bh // 2}" fill="{accent}" '
            f'font-family="monospace" font-size="{small_px}" '
            f'text-anchor="middle" opacity="0.85">'
            f'IMAGE · {_esc(sc["image"])[:70]}</text>')
        top = pad + bh + title_px
    else:
        top = int(H * 0.36)

    # ── kind-aware layout ────────────────────────────────────────────────
    # `kind` was normalised and stored and then ignored, so a "stat" slide and
    # a "quote" slide rendered identically to a plain shot. A statistic needs
    # to be huge and alone; a quote needs quotation marks and an attribution
    # line; a title card needs a rule under the title. These are cheap to draw
    # and they are the difference between a storyboard and a list of headings.
    kind = sc.get("kind") or "shot"

    if kind == "stat":
        # The biggest thing on screen is the number. Title is treated as the
        # figure when no caption says otherwise, because that is how people
        # write it: {"kind":"stat","title":"87%"}.
        figure = (sc["title"] or sc["caption"] or "")[:12]
        label = sc["caption"] if sc["title"] else sc["speech"]
        fig_px = max(64, min(int(W * 0.26), int(H * 0.34)))
        # Geometry, not eyeballing: a 367px figure at baseline b occupies
        # roughly b-0.72*fig .. b+0.20*fig. The first version put the accent
        # rule at b+14, which cut straight through the descenders of "87%".
        # The rule now sits clear of them and the label starts below the rule.
        fig_base = int(H * 0.50)
        rule_y = fig_base + int(fig_px * 0.24) + 10
        parts.append(
            f'<text x="{W // 2}" y="{fig_base}" fill="{accent}" '
            f'font-family="{_esc(st["font"])}" font-size="{fig_px}" '
            f'font-weight="700" text-anchor="middle">{_esc(figure)}</text>')
        parts.append(f'<rect x="{W // 2 - int(W * 0.05)}" y="{rule_y}" '
                     f'width="{int(W * 0.10)}" height="3" fill="{accent}" opacity="0.7"/>')
        if label:
            ly = rule_y + int(body_px * 2.0)
            for line in _wrap(label, 40)[:2]:
                parts.append(
                    f'<text x="{W // 2}" y="{ly}" fill="{_esc(st["muted"])}" '
                    f'font-family="{_esc(st["font"])}" font-size="{body_px}" '
                    f'text-anchor="middle">{_esc(line)}</text>')
                ly += int(body_px * 1.5)
        parts.append(_footer(board, sc, index, W, H, pad, small_px, st, accent))
        parts.extend(_letterbox(W, H, st))
        parts.append("</svg>")
        return "".join(parts)

    if kind == "quote":
        quote_px = max(20, min(52, int(W * 0.032)))
        q = sc["caption"] or sc["title"]
        attribution = sc["title"] if sc["caption"] else sc["speech"]
        ly = int(H * 0.30)
        mark = int(quote_px * 2.4)
        parts.append(
            f'<text x="{pad}" y="{ly - int(quote_px * 0.4)}" fill="{accent}" '
            f'font-family="{_esc(st["font"])}" font-size="{mark}" '
            f'opacity="0.45">\u201c</text>')
        ly += int(quote_px * 0.6)
        for line in _wrap(q, 34)[:5]:
            parts.append(
                f'<text x="{pad}" y="{ly}" fill="{_esc(st["fg"])}" '
                f'font-family="{_esc(st["font"])}" font-size="{quote_px}" '
                f'font-style="italic">{_esc(line)}</text>')
            ly += int(quote_px * 1.4)
        if attribution:
            parts.append(
                f'<text x="{pad}" y="{ly + int(quote_px * 0.5)}" fill="{accent}" '
                f'font-family="{_esc(st["font"])}" font-size="{body_px}">'
                f'\u2014 {_esc(attribution[:70])}</text>')
        parts.append(_footer(board, sc, index, W, H, pad, small_px, st, accent))
        parts.extend(_letterbox(W, H, st))
        parts.append("</svg>")
        return "".join(parts)

    if kind == "title":
        # A title card is centred, with a rule beneath it -- distinct from a
        # shot, which is left-aligned body copy.
        ty = int(H * 0.46)
        for line in _wrap(sc["title"] or board["title"], 24)[:2]:
            parts.append(
                f'<text x="{W // 2}" y="{ty}" fill="{_esc(st["fg"])}" '
                f'font-family="{_esc(st["font"])}" font-size="{title_px}" '
                f'font-weight="700" text-anchor="middle">{_esc(line)}</text>')
            ty += int(title_px * 1.2)
        parts.append(f'<rect x="{W // 2 - int(W * 0.06)}" y="{ty - int(title_px * 0.4)}" '
                     f'width="{int(W * 0.12)}" height="4" fill="{accent}"/>')
        cy = ty + int(body_px * 1.4)
        if sc["caption"]:
            for line in _wrap(sc["caption"], 44)[:2]:
                parts.append(
                    f'<text x="{W // 2}" y="{cy}" fill="{_esc(st["muted"])}" '
                    f'font-family="{_esc(st["font"])}" font-size="{body_px}" '
                    f'text-anchor="middle">{_esc(line)}</text>')
                cy += int(body_px * 1.5)
        parts.append(_footer(board, sc, index, W, H, pad, small_px, st, accent))
        parts.extend(_letterbox(W, H, st))
        parts.append("</svg>")
        return "".join(parts)

    y = top
    if sc["title"]:
        for line in _wrap(sc["title"], 28)[:3]:
            parts.append(
                f'<text x="{pad}" y="{y}" fill="{_esc(st["fg"])}" '
                f'font-family="{_esc(st["font"])}" font-size="{title_px}" '
                f'font-weight="600">{_esc(line)}</text>')
            y += int(title_px * 1.18)
        y += int(title_px * 0.25)

    if sc["caption"]:
        for line in _wrap(sc["caption"], 46)[:3]:
            parts.append(
                f'<text x="{pad}" y="{y}" fill="{accent}" '
                f'font-family="{_esc(st["font"])}" font-size="{body_px}">'
                f'{_esc(line)}</text>')
            y += int(body_px * 1.45)
        y += int(body_px * 0.4)

    if sc["speech"]:
        for line in _wrap(sc["speech"], 52)[:5]:
            parts.append(
                f'<text x="{pad}" y="{y}" fill="{_esc(st["muted"])}" '
                f'font-family="{_esc(st["font"])}" font-size="{small_px}">'
                f'{_esc(line)}</text>')
            y += int(small_px * 1.6)

    parts.append(_footer(board, sc, index, W, H, pad, small_px, st, accent))
    parts.extend(_letterbox(W, H, st))
    parts.append("</svg>")
    return "".join(parts)


def contact_sheet(board: dict, per_row: int = 4) -> str:
    """All shots in one image -- what a storyboard review actually wants."""
    n = len(board["scenes"])
    per_row = max(1, min(6, int(per_row or 4)))
    rows = int(math.ceil(n / per_row))
    tw = board["size"]["w"]
    th = board["size"]["h"]
    cw, ch = 480, int(480 * th / tw)
    gap = 24
    W = per_row * cw + (per_row + 1) * gap
    H = rows * (ch + 46) + (rows + 1) * gap + 90
    st = board["styleSpec"]

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
        f'viewBox="0 0 {W} {H}" role="img" aria-label="Storyboard contact sheet">',
        f'<rect width="{W}" height="{H}" fill="{_esc(st["bg"])}"/>',
        f'<text x="{gap}" y="{gap + 34}" fill="{_esc(st["fg"])}" '
        f'font-family="{_esc(st["font"])}" font-size="28" font-weight="600">'
        f'{_esc(board["title"])}</text>',
        f'<text x="{gap}" y="{gap + 62}" fill="{_esc(st["muted"])}" '
        f'font-family="monospace" font-size="15">'
        f'{n} shots · {board["totals"]["runningSeconds"]:.1f}s · '
        f'{board["style"]} · {board["aspect"]}</text>',
    ]
    for i, sc in enumerate(board["scenes"]):
        r, c = divmod(i, per_row)
        x = gap + c * (cw + gap)
        y = 90 + gap + r * (ch + 46 + gap)
        parts.append(f'<rect x="{x}" y="{y}" width="{cw}" height="{ch}" '
                     f'fill="{_esc(st["gradient"][1])}" '
                     f'stroke="{_esc(st["muted"])}" stroke-width="1"/>')
        parts.append(
            f'<text x="{x + 14}" y="{y + 30}" fill="{_esc(sc["accent"])}" '
            f'font-family="monospace" font-size="13">{i + 1:02d}</text>')
        ty = y + 58
        for line in _wrap(sc["title"] or "(untitled shot)", 30)[:2]:
            parts.append(
                f'<text x="{x + 14}" y="{ty}" fill="{_esc(st["fg"])}" '
                f'font-family="{_esc(st["font"])}" font-size="17">'
                f'{_esc(line)}</text>')
            ty += 22
        parts.append(
            f'<text x="{x + 14}" y="{y + ch - 14}" fill="{_esc(st["muted"])}" '
            f'font-family="monospace" font-size="12">'
            f'{sc["seconds"]:.1f}s · {sc["transition"]}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _ff_escape(s: str) -> str:
    """
    Escape for BOTH levels of quoting ffmpeg imposes: the filtergraph parser
    (commas, colons, brackets) and the argument (quotes, backslashes). Skipping
    either is how a title with an apostrophe becomes a broken render.
    """
    s = str(s or "")
    for ch in ("\\", ":", "'", "[", "]", ",", ";"):
        s = s.replace(ch, "\\" + ch)
    s = s.replace("%", "\\%")
    return s.replace("\n", "\\n")


def _ffmpeg_filter_complex(board: dict) -> str:
    st = board["styleSpec"]
    W, H = board["size"]["w"], board["size"]["h"]
    filters = []
    for i, sc in enumerate(board["scenes"]):
        chain = []
        if sc["title"]:
            chain.append(
                f"drawtext=text='{_ff_escape(sc['title'])}':"
                f"fontcolor={st['fg']}:fontsize=h/16:x=(w-text_w)/2:y=(h/2)-h/12")
        if sc["caption"]:
            chain.append(
                f"drawtext=text='{_ff_escape(sc['caption'])}':"
                f"fontcolor={sc['accent']}:fontsize=h/28:x=(w-text_w)/2:y=(h/2)+h/18")
        if sc["speech"]:
            chain.append(
                f"drawtext=text='{_ff_escape(sc['speech'][:160])}':"
                f"fontcolor={st['muted']}:fontsize=h/40:x=(w-text_w)/2:y=(h/2)+h/9")
        body = ",".join(chain) if chain else "null"
        filters.append(f"color=c={st['bg']}:s={W}x{H}:d={sc['seconds']},"
                       f"{body},format=yuv420p[v{i}]")
    streams = "".join(f"[v{i}]" for i in range(len(board["scenes"])))
    return (";".join(filters)
            + f";{streams}concat=n={len(board['scenes'])}:v=1:a=0[outv]")


def render_ffmpeg(board: dict, out_path, fmt: str = "mp4") -> dict:
    """
    Render a card-only board to a real file. Returns ok:False with ffmpeg's own
    stderr when it fails -- never a fabricated success.
    """
    out_path = Path(out_path)
    ff = _ffmpeg_path()
    if not ff:
        return {"ok": False, "renderer": "ffmpeg",
                "message": "ffmpeg is not installed on this machine. The storyboard "
                           "and SVG stills still work; MP4 needs ffmpeg."}
    if any(sc["render"] == "image" for sc in board["scenes"]):
        return {"ok": False, "renderer": "ffmpeg",
                "message": "This board has image shots, and those paths are not "
                           "readable from the server side. Render the cards only, "
                           "or use the browser canvas renderer."}

    graph = _ffmpeg_filter_complex(board)
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y",
           "-filter_complex", graph,
           "-map", "[outv]", "-t", str(board["totals"]["seconds"])]
    if fmt == "gif":
        cmd += ["-vf", "fps=12,scale=640:-1:flags=lanczos"]
    elif fmt == "webm":
        cmd += ["-c:v", "libvpx-vp9", "-b:v", "2M"]
    else:
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast"]
    cmd.append(str(out_path))

    try:
        p = subprocess.run(cmd, capture_output=True, timeout=180, text=True)
    except FileNotFoundError:
        return {"ok": False, "renderer": "ffmpeg",
                "message": "ffmpeg disappeared mid-render."}
    except subprocess.TimeoutExpired:
        return {"ok": False, "renderer": "ffmpeg",
                "message": "ffmpeg took longer than 180s and was stopped."}
    if p.returncode != 0:
        return {"ok": False, "renderer": "ffmpeg",
                "message": f"ffmpeg failed: {(p.stderr or '').strip()[:400]}"}
    if not out_path.exists() or out_path.stat().st_size == 0:
        return {"ok": False, "renderer": "ffmpeg",
                "message": "ffmpeg reported success but wrote no file."}
    return {"ok": True, "renderer": "ffmpeg", "path": str(out_path),
            "bytes": out_path.stat().st_size, "format": fmt}


def base_root() -> Path:
    root = os.environ.get("AURA_VIDEO_ROOT") or str(Path.home() / ".aura" / "video")
    p = Path(root).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def _project_dir(pid: str) -> Path:
    return base_root() / re.sub(r"[^a-z0-9-]", "", str(pid or "").lower())[:64]


def create(spec: dict) -> dict:
    board = storyboard(spec)
    if not board.get("ok"):
        return board
    pid = f"{_slug(board['title'])}-{uuid.uuid4().hex[:6]}"
    proj = {"id": pid, "title": board["title"],
            "createdAt": _now(), "updatedAt": _now(), "board": board}
    _write(pid, proj)
    with _lock:
        _projects[pid] = proj
    _log("video.create", id=pid, scenes=len(board["scenes"]))
    return {"ok": True, "project": _public(proj)}


def _write(pid: str, proj: dict) -> None:
    d = _project_dir(pid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "board.json").write_text(json.dumps(proj, indent=1), encoding="utf8")


def _public(proj: dict) -> dict:
    b = proj["board"]
    return {"id": proj["id"], "title": proj["title"],
            "createdAt": proj["createdAt"], "updatedAt": proj["updatedAt"],
            "board": b, "totals": b["totals"], "style": b["style"],
            "aspect": b["aspect"], "renders": _existing_renders(proj["id"])}


def _existing_renders(pid: str) -> list:
    d = _project_dir(pid)
    out = []
    for f in sorted(d.glob("render.*")):
        try:
            out.append({"name": f.name, "bytes": f.stat().st_size,
                        "at": f.stat().st_mtime})
        except OSError:
            pass
    return out


def get(pid: str):
    with _lock:
        p = _projects.get(pid)
        if p:
            return p
    f = _project_dir(pid) / "board.json"
    if not f.is_file():
        return None
    try:
        proj = json.loads(f.read_text(encoding="utf8"))
    except Exception:
        return None
    with _lock:
        _projects[proj["id"]] = proj
    return proj


def list_all() -> list:
    out = []
    root = base_root()
    try:
        entries = sorted(root.iterdir())
    except OSError:
        entries = []
    for d in entries:
        if not d.is_dir():
            continue
        p = get(d.name)
        if p:
            out.append(_public(p))
    out.sort(key=lambda x: x.get("updatedAt") or 0, reverse=True)
    return out


def update(pid: str, spec: dict) -> dict:
    proj = get(pid)
    if not proj:
        return {"ok": False, "message": "No such video project."}
    board = storyboard(spec)
    if not board.get("ok"):
        return board
    proj["board"] = board
    proj["title"] = board["title"]
    proj["updatedAt"] = _now()
    _write(pid, proj)
    _log("video.update", id=pid)
    return {"ok": True, "project": _public(proj)}


def destroy(pid: str) -> dict:
    d = _project_dir(pid)
    if not str(pid or "").strip() or not d.is_dir():
        return {"ok": False, "message": "No such video project."}
    try:
        if Path(os.path.commonpath([str(base_root()), str(d.resolve())])) != base_root():
            return {"ok": False, "message": "Refusing to delete outside the video root."}
    except ValueError:
        return {"ok": False, "message": "Refusing to delete outside the video root."}
    shutil.rmtree(d, ignore_errors=True)
    with _lock:
        _projects.pop(pid, None)
    _log("video.destroy", id=pid)
    return {"ok": True}


def export_stills(pid: str) -> dict:
    proj = get(pid)
    if not proj:
        return {"ok": False, "message": "No such video project."}
    board = proj["board"]
    d = _project_dir(pid) / "stills"
    d.mkdir(parents=True, exist_ok=True)
    written = []
    for i in range(len(board["scenes"])):
        f = d / f"shot-{i + 1:02d}.svg"
        f.write_text(scene_svg(board, i), encoding="utf8")
        written.append(f.name)
    sheet = d / "contact-sheet.svg"
    sheet.write_text(contact_sheet(board), encoding="utf8")
    written.append(sheet.name)
    _log("video.stills", id=pid, files=len(written))
    return {"ok": True, "dir": str(d), "files": written,
            "note": f"{len(board['scenes'])} shots plus a contact sheet."}


def render(pid: str, target: str = "webcanvas", fmt: str = "mp4") -> dict:
    """
    Dispatch a render. webcanvas cannot be performed by the server -- the
    browser has the canvas and the MediaRecorder -- so it answers with the plan
    the page needs, which is honest rather than pretending to encode.
    """
    proj = get(pid)
    if not proj:
        return {"ok": False, "message": "No such video project."}

    check = can_render(target)
    if not check.get("ok"):
        return check

    if target == "webcanvas":
        return {"ok": True, "renderer": "webcanvas", "deferred": True,
                "message": "The browser renders this one: it draws each shot to a "
                           "canvas and MediaRecorder encodes the result. The page "
                           "has everything it needs in board.",
                "board": proj["board"], "format": "webm"}

    if target == "stills":
        return export_stills(pid)

    if target == "ffmpeg":
        if fmt not in ("mp4", "webm", "gif"):
            return {"ok": False, "message": f"ffmpeg cannot output {fmt!r} here."}
        out = _project_dir(pid) / f"render.{fmt}"
        res = render_ffmpeg(proj["board"], out, fmt)
        if res.get("ok"):
            proj["updatedAt"] = _now()
            _write(pid, proj)
            _log("video.render", id=pid, renderer="ffmpeg", fmt=fmt)
        return res

    return {"ok": False, "message": f"Renderer {target!r} has no implementation."}


def summary() -> dict:
    projects = list_all()
    return {"ok": True, "projects": projects, "count": len(projects),
            "capabilities": capabilities(), "events": recent(40),
            "root": str(base_root())}
