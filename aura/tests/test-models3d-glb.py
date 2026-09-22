#!/usr/bin/env python3
"""
AURA :: models3d procedural .glb tests.
========================================
Writer structure (parsed back), determinism, validation/clamping,
spec parsing, and the Ollama prompt contract. No network, no ollama.

    python3 tests/test-models3d-glb.py
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.models3d import gltf, procedural  # noqa: E402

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


def parse_glb(blob):
    magic, ver, total = struct.unpack("<III", blob[:12])
    assert (magic, ver, total) == (0x46546C67, 2, len(blob)), "header"
    jl, jt = struct.unpack("<II", blob[12:20])
    assert jt == 0x4E4F534A, "json chunk type"
    doc = json.loads(blob[20:20 + jl])
    bl, bt = struct.unpack("<II", blob[20 + jl:28 + jl])
    assert bt == 0x004E4942, "bin chunk type"
    assert bl == doc["buffers"][0]["byteLength"], "bin length"
    for v in doc["bufferViews"]:
        assert v["byteOffset"] + v["byteLength"] <= bl, "view in bounds"
    return doc


sec("PRIMITIVES — each builds valid .glb")
specs = {
    "box": {"prim": "box", "size": [1, 2, 1], "pos": [0, 1, 0],
            "color": "#ff0000"},
    "sphere": {"prim": "sphere", "size": 0.5, "color": "#00ff00"},
    "cylinder": {"prim": "cylinder", "size": [0.3, 1.5],
                 "rot": [0, 0, 90], "color": "#0000ff"},
    "cone": {"prim": "cone", "size": [0.4, 1], "color": "#ff00ff"},
}
for prim, part in specs.items():
    try:
        blob, notes = gltf.build_glb({"parts": [part]})
        doc = parse_glb(blob)
        ok("%s: valid container" % prim,
           doc["asset"]["version"] == "2.0"
           and len(doc["meshes"][0]["primitives"]) == 1
           and len(doc["materials"]) == 1)
        ok("%s: double-sided + opaque" % prim,
           doc["materials"][0].get("doubleSided") is True
           and doc["materials"][0]["pbrMetallicRoughness"][
               "baseColorFactor"][3] == 1.0)
    except Exception as e:
        ok("%s builds" % prim, False, "%s: %s" % (type(e).__name__, e))

sec("MULTI-PART + TRANSFORMS + DETERMINISM")
blob, _ = gltf.build_glb({"parts": list(specs.values())})
doc = parse_glb(blob)
ok("4 prims -> 4 primitives + 4 materials",
   len(doc["meshes"][0]["primitives"]) == 4
   and len(doc["materials"]) == 4)
ok("12 accessors + 12 views",
   len(doc["accessors"]) == 12 and len(doc["bufferViews"]) == 12)
b2, _ = gltf.build_glb({"parts": list(specs.values())})
ok("byte-identical rebuild", blob == b2)
moved, _ = gltf.build_glb({"parts": [dict(specs["box"], pos=[5, 0, 0])]})
still, _ = gltf.build_glb({"parts": [specs["box"]]})
ok("pos changes bytes", moved != still)
red, _ = gltf.build_glb({"parts": [dict(specs["box"], color="#00ff00")]})
ok("color changes bytes", red != still)

sec("VALIDATION — lenient, never silent")
parts, notes = gltf.validate_spec(
    {"parts": [{"prim": "box"} for _ in range(30)]})
ok("30 parts truncate to 24", len(parts) == 24 and notes)
parts, notes = gltf.validate_spec(
    {"parts": [{"prim": "teapot"}, {"prim": "box", "size": 999,
                                    "pos": [99, 0, 0], "color": "notacolor"}]})
ok("unknown prim skipped, survivor kept", len(parts) == 1)
ok("size clamped to 10", parts[0]["size"] == [10.0, 10.0, 10.0])
ok("pos clamped to 20", parts[0]["pos"][0] == 20.0)
ok("bad color -> default gray", parts[0]["color"] == gltf.DEFAULT_COLOR)
ok("notes explain fixes", len(notes) >= 2, str(notes)[:120])
for bad in ({}, {"parts": []}, {"parts": [{"prim": "nope"}]}, None, []):
    try:
        gltf.validate_spec(bad)
        ok("rejects %r" % (bad,), False)
    except ValueError:
        ok("rejects %r" % (bad,), True)
ok("#fff parses", gltf.parse_color("#fff")[0] == (1.0, 1.0, 1.0))
ok("#123456 exact",
   gltf.parse_color("#123456")[0] == (0x12 / 255.0, 0x34 / 255.0, 0x56 / 255.0))

sec("SPEC PARSING + PROMPT CONTRACT")
spec = procedural.parse_response('Here you go:\n{"parts": [{"prim": "box"}]}\nDone.')
ok("extracts JSON from prose", spec == {"parts": [{"prim": "box"}]})
for bad in ("no braces here", "{oops", '{"nope": 1}'):
    try:
        procedural.parse_response(bad)
        ok("parse rejects %r" % bad[:20], False)
    except ValueError:
        ok("parse rejects %r" % bad[:20], True)
prompt = procedural.build_prompt("iron man mark 42")
ok("prompt demands JSON-only",
   "ONLY" in prompt and "no code fences" in prompt)
ok("prompt carries query + cap",
   "iron man mark 42" in prompt and "14 parts" in prompt)
ok("empty query -> default subject",
   "friendly robot" in procedural.build_prompt("   "))

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
