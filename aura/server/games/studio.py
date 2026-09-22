"""AURA Game Studio — registry, param validation, create/list/delete.

Templates are code (this package), never user input: adding a game means
adding a renderer. AI-generated games (generate()) are the exception:
their bytes are validated self-contained (no external URLs) and run in
the sandboxed preview iframe, full-page only on explicit Play.
Params are coerced + clamped; unknown keys are dropped.
"""

import re

from . import arcade
from . import casual
from . import store
from . import themes

COMMON_PARAMS = (
    {"name": "title", "label": "Title", "type": "str", "default": "",
     "maxlen": 60},
    {"name": "theme", "label": "Theme", "type": "enum", "default": "dark",
     "options": list(themes.THEMES)},
)

_TEMPLATES = {}
for _mod in (arcade, casual):
    for _g in _mod.GAMES:
        _TEMPLATES[_g["id"]] = _g


def templates():
    """Public catalog (renderers stripped — JSON-safe)."""
    out = []
    for gid, g in _TEMPLATES.items():
        params = []
        for spec in ({"name": "title", "label": "Title", "type": "str",
                      "default": g["name"], "maxlen": 60},
                     {"name": "theme", "label": "Theme", "type": "enum",
                      "default": "dark",
                      "options": list(themes.THEMES)}) + tuple(g["params"]):
            params.append(dict(spec))
        out.append({"id": gid, "name": g["name"], "desc": g["desc"],
                    "params": params})
    return out


def get_template(template_id):
    return _TEMPLATES.get(template_id)


def clean_params(template, raw):
    """Coerce + clamp. Never raises on values; drops unknown keys."""
    raw = raw if isinstance(raw, dict) else {}
    specs = list(COMMON_PARAMS) + list(template["params"])
    clean = {}
    for spec in specs:
        name = spec["name"]
        val = raw.get(name, spec.get("default"))
        typ = spec.get("type")
        if typ == "int":
            try:
                num = int(val)
            except (TypeError, ValueError):
                num = spec.get("default", 0)
            lo = spec.get("min", num)
            hi = spec.get("max", num)
            clean[name] = max(lo, min(hi, num))
        elif typ == "enum":
            opts = spec.get("options", [])
            clean[name] = val if val in opts else spec.get("default")
        else:  # str
            text = val if isinstance(val, str) else spec.get("default", "")
            text = " ".join(text.split())[:int(spec.get("maxlen", 60))]
            clean[name] = text or template["name"]
    return clean


def render(template_id, raw_params=None):
    """Render HTML. Raises KeyError on unknown template."""
    template = get_template(template_id)
    if template is None:
        raise KeyError("unknown game template: %r" % (template_id,))
    return template["render"](clean_params(template, raw_params))


def create(template_id, raw_params=None):
    template = get_template(template_id)
    if template is None:
        return {"ok": False, "code": "unknown_template",
                "message": "Unknown game template: %r. Pick one from "
                           "game_capabilities." % (template_id,)}
    clean = clean_params(template, raw_params)
    try:
        html_text = template["render"](clean)
    except Exception as e:
        return {"ok": False, "code": "render_failed",
                "message": "Could not build that game: %s" % e}
    gid = store.new_id()
    meta = {"id": gid, "template": template_id, "title": clean["title"],
            "theme": clean["theme"], "params": clean,
            "created_at": store.stamp(), "bytes": len(html_text)}
    try:
        store.save(gid, html_text, meta)
    except Exception as e:
        return {"ok": False, "code": "save_failed",
                "message": "Could not save that game: %s" % e}
    meta = dict(meta)
    meta["playUrl"] = "/games/go/%s" % gid
    meta["previewUrl"] = "/games/play/%s" % gid
    return {"ok": True, "game": meta}


def list_games():
    games = []
    for meta in store.list_all():
        m = dict(meta)
        m["playUrl"] = "/games/go/%s" % m["id"]
        m["previewUrl"] = "/games/play/%s" % m["id"]
        games.append(m)
    games.sort(key=lambda m: (not m.get("pinned", False),
                              -(m.get("created_at") or 0)))
    return {"ok": True, "games": games}


def set_pinned(game_id, pinned):
    """Pin/unpin a game for Quick access. Never raises on bad input."""
    if not store.valid_id(game_id or ""):
        return {"ok": False, "code": "invalid_id",
                "message": "Not a game id."}
    meta = store.load_meta(game_id)
    html_text = store.load_html(game_id)
    if not meta or html_text is None:
        return {"ok": False, "code": "not_found",
                "message": "No such game."}
    meta["pinned"] = bool(pinned)
    store.save(game_id, html_text, meta)
    return {"ok": True, "id": game_id, "pinned": bool(pinned)}


def delete_game(game_id):
    return store.delete(game_id)


OLLAMA_FN = None  # seam: fn(prompt) -> raw LLM text. Tests stub this.

GEN_SYSTEM = (
    "You write tiny self-contained HTML5 games. Follow ALL rules:\n"
    "1. Output ONLY the game: one ```html fenced block, nothing before or after it.\n"
    "2. Single file: inline <style> and <script> only. NO external URLs anywhere\n"
    "   (no http links, no CDN, no images, no fonts, no iframes).\n"
    "3. Vanilla JavaScript, no libraries. Must run by just opening the file.\n"
    "4. Include <title>, an <h1> with the game name, mouse/touch AND keyboard controls.\n"
    "5. Keep it under 400 lines. No alert/prompt/confirm. Wrap localStorage in try/catch."
)

_EXTERNAL_URL = re.compile(r"""\b(src|href)\s*=\s*["']https?://""", re.I)
_FENCE_HTML = re.compile(r"```html\s*(.*?)```", re.S | re.I)
_FENCE_ANY = re.compile(r"```\s*(.*?)```", re.S)


def _extract_html(text):
    m = _FENCE_HTML.search(text)
    if m:
        return m.group(1).strip()
    m = _FENCE_ANY.search(text)
    if m and "<html" in m.group(1).lower():
        return m.group(1).strip()
    i = text.lower().find("<!doctype html")
    if i >= 0:
        return text[i:].strip()
    return ""


def _gen_title(html_text, prompt_text):
    m = re.search(r"<title>(.*?)</title>", html_text, re.S | re.I)
    if m:
        title = " ".join(m.group(1).split())[:60]
        if title:
            return title
    return " ".join(prompt_text.split())[:60] or "AI game"


def generate(prompt_text, model=""):
    """Ask local Ollama for a one-file game. Saved as template 'custom-ai'."""
    prompt_text = " ".join((prompt_text or "").split())[:300]
    if not prompt_text:
        return {"ok": False, "code": "empty_prompt",
                "message": "Describe the game to generate."}
    full_prompt = GEN_SYSTEM + "\n\nGame idea: %s" % prompt_text
    try:
        if OLLAMA_FN is not None:
            raw = OLLAMA_FN(full_prompt)
            used_model = "stub"
        else:
            from server import ollama_proxy
            r = ollama_proxy.generate(model=model or "", prompt=full_prompt)
            if not r.get("ok"):
                return {"ok": False, "code": "ollama_failed",
                        "message": r.get("message", "Ollama request failed.")}
            raw, used_model = r.get("text", ""), r.get("model", "")
    except Exception as e:
        return {"ok": False, "code": "ollama_failed",
                "message": "Ollama request failed: %s" % e}
    html_text = _extract_html(raw or "")
    if len(html_text) > 256 * 1024:
        return {"ok": False, "code": "too_big",
                "message": "The model returned %d KB (limit 256 KB). Ask for something smaller." % (len(html_text) // 1024)}
    if "<html" not in html_text.lower() or "<script" not in html_text.lower():
        return {"ok": False, "code": "bad_output",
                "message": "The model didn't return a game page. Rephrase the idea and try again."}
    if _EXTERNAL_URL.search(html_text):
        return {"ok": False, "code": "external_urls",
                "message": "Rejected: the game loads external URLs (games must be one "
                           "self-contained file). Try again — the prompt forbids them."}
    gid = store.new_id()
    meta = {"id": gid, "template": "custom-ai",
            "title": _gen_title(html_text, prompt_text),
            "theme": "dark", "params": {"prompt": prompt_text},
            "model": used_model, "created_at": store.stamp(),
            "bytes": len(html_text)}
    try:
        store.save(gid, html_text, meta)
    except Exception as e:
        return {"ok": False, "code": "save_failed",
                "message": "Could not save that game: %s" % e}
    meta = dict(meta)
    meta["playUrl"] = "/games/go/%s" % gid
    meta["previewUrl"] = "/games/play/%s" % gid
    return {"ok": True, "game": meta}
