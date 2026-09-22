"""Procedural .glb writer: validated part specs -> binary glTF 2.0.

Pure stdlib (struct/json/math). Parts are rigid primitives (box, sphere,
cylinder, cone) with Euler rotation + translation and flat colors — enough
for the Ollama fallback to build genuinely renderable low-poly models.
Materials are double-sided so winding never matters.
"""

import json
import math
import struct

MAX_PARTS = 24
PRIMITIVES = ("box", "sphere", "cylinder", "cone")
DEFAULT_COLOR = (0.62, 0.63, 0.68)


# ── validation ──────────────────────────────────────────────────────
def _num(x, default, lo, hi):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return max(lo, min(hi, v))


def _vec(x, default, lo, hi, n=3):
    if not isinstance(x, (list, tuple)):
        return list(default)
    out = []
    for i in range(n):
        d = default[i] if i < len(default) else 0.0
        out.append(_num(x[i] if i < len(x) else d, d, lo, hi))
    return out


def parse_color(c):
    notes = []
    s = str(c or "").strip().lstrip("#")
    if len(s) == 3 and all(ch in "0123456789abcdefABCDEF" for ch in s):
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6:
        try:
            return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0,
                    int(s[4:6], 16) / 255.0), notes
        except ValueError:
            pass
    return DEFAULT_COLOR, ["bad color %r -> default gray" % (c,)]


def validate_spec(spec):
    """Lenient: fix + note. Raises ValueError only with zero valid parts."""
    notes = []
    parts = (spec or {}).get("parts") if isinstance(spec, dict) else None
    if not isinstance(parts, list) or not parts:
        raise ValueError("spec needs a non-empty 'parts' list")
    if len(parts) > MAX_PARTS:
        notes.append("truncated %d parts to %d" % (len(parts), MAX_PARTS))
        parts = parts[:MAX_PARTS]
    clean = []
    for i, p in enumerate(parts):
        if not isinstance(p, dict):
            notes.append("part %d: not an object, skipped" % i)
            continue
        prim = p.get("prim")
        if prim not in PRIMITIVES:
            notes.append("part %d: unknown prim %r, skipped" % (i, prim))
            continue
        size = p.get("size", 1.0)
        if prim == "box":
            if isinstance(size, (list, tuple)):
                size = _vec(size, [1, 1, 1], 0.05, 10.0)
            else:
                s = _num(size, 1.0, 0.05, 10.0)
                size = [s, s, s]
        elif prim in ("cylinder", "cone"):
            if isinstance(size, (list, tuple)) and len(size) >= 2:
                size = [_num(size[0], 0.5, 0.05, 10.0),
                        _num(size[1], 1.0, 0.05, 10.0)]
            else:
                size = [_num(size, 0.5, 0.05, 10.0), 1.0]
        else:  # sphere
            size = _num(size, 0.5, 0.05, 10.0)
        color, cnotes = parse_color(p.get("color"))
        notes.extend("part %d: %s" % (i, n) for n in cnotes)
        clean.append({"prim": prim, "size": size,
                      "pos": _vec(p.get("pos"), [0, 0, 0], -20.0, 20.0),
                      "rot": _vec(p.get("rot"), [0, 0, 0], -360.0, 360.0),
                      "color": color})
    if not clean:
        raise ValueError("spec has no usable parts")
    return clean, notes


# ── geometry (positions, normals, indices per primitive) ─────────────
def _box(w, h, d):
    x, y, z = w / 2.0, h / 2.0, d / 2.0
    faces = [
        ((1, 0, 0), [(x, -y, -z), (x, y, -z), (x, y, z), (x, -y, z)]),
        ((-1, 0, 0), [(-x, -y, z), (-x, y, z), (-x, y, -z), (-x, -y, -z)]),
        ((0, 1, 0), [(-x, y, -z), (-x, y, z), (x, y, z), (x, y, -z)]),
        ((0, -1, 0), [(-x, -y, z), (-x, -y, -z), (x, -y, -z), (x, -y, z)]),
        ((0, 0, 1), [(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]),
        ((0, 0, -1), [(x, -y, -z), (-x, -y, -z), (-x, y, -z), (x, y, -z)]),
    ]
    v, n, idx = [], [], []
    for ni, (normal, corners) in enumerate(faces):
        base = ni * 4
        v.extend(corners)
        n.extend([normal] * 4)
        idx.extend([base, base + 1, base + 2, base, base + 2, base + 3])
    return v, n, idx


def _sphere(r, lat=10, lon=14):
    v, n, idx = [], [], []
    for i in range(lat + 1):
        th = math.pi * i / lat
        st, ct = math.sin(th), math.cos(th)
        for j in range(lon + 1):
            ph = 2.0 * math.pi * j / lon
            d = (st * math.cos(ph), ct, st * math.sin(ph))
            v.append((r * d[0], r * d[1], r * d[2]))
            n.append(d)
    for i in range(lat):
        for j in range(lon):
            a = i * (lon + 1) + j
            b = a + lon + 1
            idx.extend([a, b, a + 1, b, b + 1, a + 1])
    return v, n, idx


def _disc_ring(r, y, seg, flip):
    ring = [(r * math.cos(2 * math.pi * j / seg), y,
             r * math.sin(2 * math.pi * j / seg)) for j in range(seg)]
    if flip:
        ring.reverse()
    return ring


def _cylinder(r, h, seg=14):
    y0, y1 = -h / 2.0, h / 2.0
    v, n, idx = [], [], []
    # side
    for y in (y0, y1):
        for j in range(seg):
            a = 2 * math.pi * j / seg
            v.append((r * math.cos(a), y, r * math.sin(a)))
            n.append((math.cos(a), 0.0, math.sin(a)))
    for j in range(seg):
        a, b = j, (j + 1) % seg
        idx.extend([a, a + seg, b, b, a + seg, b + seg])
    # caps
    for y, ny in ((y1, 1.0), (y0, -1.0)):
        base = len(v)
        v.append((0.0, y, 0.0))
        n.append((0.0, ny, 0.0))
        ring = _disc_ring(r, y, seg, ny < 0)
        v.extend(ring)
        n.extend([(0.0, ny, 0.0)] * seg)
        for j in range(seg):
            idx.extend([base, base + 1 + j, base + 1 + (j + 1) % seg])
    return v, n, idx


def _cone(r, h, seg=14):
    y0, y1 = -h / 2.0, h / 2.0
    v, n, idx = [], [], []
    slope = h / max(r, 1e-6)
    inv = 1.0 / math.sqrt(1.0 + slope * slope)
    for j in range(seg):  # base ring with sloped normals
        a = 2 * math.pi * j / seg
        ca, sa = math.cos(a), math.sin(a)
        v.append((r * ca, y0, r * sa))
        n.append((ca * inv, slope * inv, sa * inv))
    apex = seg  # apex fan (own verts so normals stay smooth-ish)
    for j in range(seg):
        a = 2 * math.pi * j / seg
        ca, sa = math.cos(a), math.sin(a)
        v.append((0.0, y1, 0.0))
        n.append((ca * inv, slope * inv, sa * inv))
    for j in range(seg):
        idx.extend([j, apex + j, apex + (j + 1) % seg])
    base = len(v)  # base cap
    v.append((0.0, y0, 0.0))
    n.append((0.0, -1.0, 0.0))
    ring = _disc_ring(r, y0, seg, True)
    v.extend(ring)
    n.extend([(0.0, -1.0, 0.0)] * seg)
    for j in range(seg):
        idx.extend([base, base + 1 + j, base + 1 + (j + 1) % seg])
    return v, n, idx


def _euler_matrix(rx, ry, rz):
    ax, ay, az = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx, cy, sy, cz, sz = (math.cos(ax), math.sin(ax), math.cos(ay),
                              math.sin(ay), math.cos(az), math.sin(az))
    # M = Rz * Ry * Rx
    return (
        (cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
        (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
        (-sy, cy * sx, cy * cx),
    )


def _apply(m, pos, verts, norms):
    px, py, pz = pos
    ov = [(m[0][0] * x + m[0][1] * y + m[0][2] * z + px,
           m[1][0] * x + m[1][1] * y + m[1][2] * z + py,
           m[2][0] * x + m[2][1] * y + m[2][2] * z + pz)
          for x, y, z in verts]
    on = []
    for x, y, z in norms:
        nx = m[0][0] * x + m[0][1] * y + m[0][2] * z
        ny = m[1][0] * x + m[1][1] * y + m[1][2] * z
        nz = m[2][0] * x + m[2][1] * y + m[2][2] * z
        inv = 1.0 / max(math.sqrt(nx * nx + ny * ny + nz * nz), 1e-9)
        on.append((nx * inv, ny * inv, nz * inv))
    return ov, on


_BUILDERS = {"box": lambda s: _box(*s), "sphere": lambda s: _sphere(s),
             "cylinder": lambda s: _cylinder(*s),
             "cone": lambda s: _cone(*s)}


# ── glb assembly ────────────────────────────────────────────────────
def _pad4(buf):
    while len(buf) % 4:
        buf += b"\x00"
    return buf


def build_glb(spec):
    """spec -> (glb bytes, notes). Raises ValueError when unusable."""
    parts, notes = validate_spec(spec)
    blob = b""
    views, accessors, primitives, materials = [], [], [], []
    for i, p in enumerate(parts):
        verts, norms, idx = _BUILDERS[p["prim"]](p["size"])
        m = _euler_matrix(*p["rot"])
        verts, norms = _apply(m, p["pos"], verts, norms)
        if len(verts) >= 65536:
            raise ValueError("part %d too large" % i)
        pos_data = struct.pack("<%df" % (len(verts) * 3),
                               *[c for v in verts for c in v])
        nor_data = struct.pack("<%df" % (len(norms) * 3),
                               *[c for v in norms for c in v])
        idx_data = struct.pack("<%dH" % len(idx), *idx)
        base = len(accessors)
        chunks = [(pos_data, 34962), (nor_data, 34962), (idx_data, 34963)]
        for data, target in chunks:
            blob = _pad4(blob)
            views.append({"buffer": 0, "byteOffset": len(blob),
                          "byteLength": len(data), "target": target})
            blob += data
        xs = [v[0] for v in verts]
        ys = [v[1] for v in verts]
        zs = [v[2] for v in verts]
        accessors.append({"bufferView": base, "componentType": 5126,
                          "count": len(verts), "type": "VEC3",
                          "min": [min(xs), min(ys), min(zs)],
                          "max": [max(xs), max(ys), max(zs)]})
        accessors.append({"bufferView": base + 1, "componentType": 5126,
                          "count": len(norms), "type": "VEC3"})
        accessors.append({"bufferView": base + 2, "componentType": 5123,
                          "count": len(idx), "type": "SCALAR"})
        r, g, b = p["color"]
        materials.append({"name": "part%d_%s" % (i, p["prim"]),
                          "doubleSided": True,
                          "pbrMetallicRoughness": {
                              "baseColorFactor": [r, g, b, 1.0],
                              "metallicFactor": 0.0,
                              "roughnessFactor": 0.9}})
        primitives.append({"attributes": {"POSITION": base, "NORMAL": base + 1},
                           "indices": base + 2, "material": i})
    blob = _pad4(blob)
    doc = {"asset": {"version": "2.0", "generator": "AURA-models3d"},
           "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"mesh": 0, "name": "model"}],
           "meshes": [{"name": "model", "primitives": primitives}],
           "materials": materials, "accessors": accessors,
           "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    js = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    while len(js) % 4:
        js += b" "
    total = 12 + 8 + len(js) + 8 + len(blob)
    out = struct.pack("<III", 0x46546C67, 2, total)
    out += struct.pack("<II", len(js), 0x4E4F534A) + js
    out += struct.pack("<II", len(blob), 0x004E4942) + blob
    return out, notes
