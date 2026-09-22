"""Ollama fallback (explicitly NON-preferred): local LLM -> parts JSON -> .glb.

The model never emits geometry — only a small validated JSON spec of rigid
primitives, which gltf.py turns into a real binary glTF. Anything the LLM
invents outside the schema is clamped or dropped.
"""

import json

from . import gltf

# Test seam: fn(prompt) -> text. None = real ollama_proxy.generate.
OLLAMA_FN = None
MAX_PARTS_ASK = 14


def build_prompt(query):
    q = " ".join((query or "").split())[:160] or "a friendly robot"
    return (
        "You build low-poly 3D models from rigid primitives. "
        "Reply with ONLY a JSON object, no prose, no code fences.\n"
        "Schema: {\"parts\": [{\"prim\": \"box\"|\"sphere\"|\"cylinder\"|\"cone\", "
        "\"size\": number or [w,h,d], \"pos\": [x,y,z], \"rot\": [rx,ry,rz] degrees, "
        "\"color\": \"#rrggbb\"}]}.\n"
        "Rules: ground plane is y=0 (nothing below it); model ~2 units tall, "
        "centered near origin; at most %d parts; every part needs a color; "
        "rot is [0,0,0] unless the part must lean or lie down.\n"
        "Build: %s" % (MAX_PARTS_ASK, q))


def parse_response(text):
    """Extract the JSON spec from LLM output. Raises ValueError."""
    t = text or ""
    start, end = t.find("{"), t.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in model output")
    try:
        spec = json.loads(t[start:end + 1])
    except ValueError as e:
        raise ValueError("model output is not valid JSON: %s" % e)
    if not isinstance(spec, dict) or not isinstance(spec.get("parts"), list):
        raise ValueError("model output lacks a 'parts' list")
    return spec


def _ollama_text(prompt, model=""):
    if OLLAMA_FN is not None:
        return {"ok": True, "text": OLLAMA_FN(prompt) or ""}
    try:
        from server import ollama_proxy
    except Exception as e:
        return {"ok": False, "message": "Ollama proxy unavailable: %s" % e}
    r = ollama_proxy.generate(model=model, prompt=prompt)
    if not r.get("ok"):
        return {"ok": False, "message": r.get("message", "Ollama failed")}
    return {"ok": True, "text": r.get("text", ""), "model": r.get("model", "")}


def generate_via_ollama(query, model=""):
    """Full fallback: prompt -> JSON -> validated .glb bytes."""
    prompt = build_prompt(query)
    r = _ollama_text(prompt, model=model)
    if not r.get("ok"):
        return {"ok": False, "code": "ollama_error", "message": r.get("message")}
    try:
        spec = parse_response(r.get("text", ""))
    except ValueError as e:
        return {"ok": False, "code": "bad_spec",
                "message": "Ollama did not emit a usable parts list: %s" % e}
    try:
        blob, notes = gltf.build_glb(spec)
    except ValueError as e:
        return {"ok": False, "code": "bad_spec",
                "message": "Parts list failed validation: %s" % e}
    n = len(gltf.validate_spec(spec)[0])
    return {"ok": True, "blob": blob, "parts": n, "notes": notes,
            "model": r.get("model", "")}
