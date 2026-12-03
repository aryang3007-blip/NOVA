"""Keyless fallback library: curated Khronos glTF-Sample-Models (.glb).

No API key, no account — plain HTTPS downloads. Small by design; it only
answers when keywords genuinely match, otherwise the chain moves on.
"""

BASE = ("https://raw.githubusercontent.com/KhronosGroup/"
        "glTF-Sample-Models/main/2.0")

CATALOG = (
    {"id": "duck", "name": "Duck",
     "file": "Duck/glTF-Binary/Duck.glb",
     "keywords": "duck bird rubber bath toy yellow"},
    {"id": "damaged-helmet", "name": "Damaged Helmet",
     "file": "DamagedHelmet/glTF-Binary/DamagedHelmet.glb",
     "keywords": "helmet armor sci-fi scifi warrior soldier head gear"},
    {"id": "boombox", "name": "BoomBox",
     "file": "BoomBox/glTF-Binary/BoomBox.glb",
     "keywords": "boombox radio music speaker retro ghetto blaster"},
    {"id": "lantern", "name": "Lantern",
     "file": "Lantern/glTF-Binary/Lantern.glb",
     "keywords": "lantern lamp light lamp japanease japanese paper"},
    {"id": "avocado", "name": "Avocado",
     "file": "Avocado/glTF-Binary/Avocado.glb",
     "keywords": "avocado fruit food green"},
    {"id": "fish", "name": "Barramundi Fish",
     "file": "BarramundiFish/glTF-Binary/BarramundiFish.glb",
     "keywords": "fish barramundi animal sea ocean water swim"},
    {"id": "fox", "name": "Fox",
     "file": "Fox/glTF-Binary/Fox.glb",
     "keywords": "fox animal wild orange animated walk"},
    {"id": "cesium-man", "name": "Cesium Man",
     "file": "CesiumMan/glTF-Binary/CesiumMan.glb",
     "keywords": "man human person character rigged walk astronaut"},
    {"id": "brainstem", "name": "BrainStem",
     "file": "BrainStem/glTF-Binary/BrainStem.glb",
     "keywords": "robot brainstem character cute rigged"},
    {"id": "camera", "name": "Antique Camera",
     "file": "AntiqueCamera/glTF-Binary/AntiqueCamera.glb",
     "keywords": "camera antique photo photography vintage retro"},
    {"id": "toy-car", "name": "Toy Car",
     "file": "ToyCar/glTF-Binary/ToyCar.glb",
     "keywords": "car toy vehicle automobile drive wheel"},
    {"id": "corset", "name": "Corset",
     "file": "Corset/glTF-Binary/Corset.glb",
     "keywords": "corset clothing fashion garment dress"},
)


def _tokens(text):
    return {t for t in "".join(ch.lower() if ch.isalnum() else " "
                               for ch in (text or "")).split()
            if len(t) > 2}


def search(query, limit=4):
    """Keyword match. Returns [{entry..., score, url}].

    Single-word queries need 1 overlap; multi-word queries need 2+, so
    "iron man mark 42" does not match a generic manikin on "man" alone —
    the chain moves on to real generation instead.
    """
    want = _tokens(query)
    if not want:
        return []
    need = 1 if len(want) == 1 else 2
    out = []
    for e in CATALOG:
        have = _tokens(e["name"] + " " + e["keywords"])
        hit = want & have
        if len(hit) < need:
            continue
        out.append({"provider": "khronos", "id": e["id"], "name": e["name"],
                    "detail": "Khronos sample model (CC0-ish, keyless)",
                    "url": BASE + "/" + e["file"], "score": len(hit)})
    out.sort(key=lambda r: -r["score"])
    return out[:max(1, limit)]
