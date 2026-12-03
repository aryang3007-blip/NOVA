#!/usr/bin/env python3
"""
AURA :: models3d studio tests (chain, providers, store).
=========================================================
Everything stubbed (net.JSON_GET/POST/BIN_GET, procedural.OLLAMA_FN):
zero network, zero ollama, zero vault writes.

    python3 tests/test-models3d-studio.py
"""
import io
import os
import sys
import tempfile
import zipfile

_TMP = tempfile.mkdtemp(prefix="aura-m3d-studio-")
os.environ["AURA_DATA_DIR"] = _TMP
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "m3d.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.models3d import khronos, meshy, net, procedural  # noqa: E402
from server.models3d import sketchfab, store, studio  # noqa: E402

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


FAKE_GLB = b"glTF" + b"\x00" * 64


def reset_net():
    net.JSON_GET = net.JSON_POST = net.BIN_GET = None
    procedural.OLLAMA_FN = None


sec("KHRONOS (keyless, pure)")
ok("12 samples", len(khronos.CATALOG) == 12)
ok("radio matches boombox",
   khronos.search("red retro radio")[0]["id"] == "boombox")
ok("single word needs 1", khronos.search("duck")[0]["id"] == "duck")
ok("weak multi-word skips",
   khronos.search("iron man mark 42") == [])
ok("empty query -> []", khronos.search("  ") == [])

sec("SKETCHFAB (stubbed)")
reset_net()
ok("search without key -> needs-key",
   sketchfab.search("", "robot")["code"] == "needs-key")
net.JSON_GET = lambda u, h, t: (200, {"results": [
    {"uid": "a1", "name": "Robot", "isDownloadable": True,
     "user": {"displayName": "Ann"}},
    {"uid": "b2", "name": "Locked", "isDownloadable": False},
    {"uid": "", "name": "NoUid"},
    "junk",
    {"uid": "c3", "name": "NoFlag"},
]})
r = sketchfab.search("tok", "robot")
ok("filters + shapes",
   r.get("ok") and [x["id"] for x in r["results"]] == ["a1", "c3"],
   str(r)[:140])
ok("author + viewer url",
   r["results"][0]["author"] == "Ann"
   and r["results"][0]["viewerUrl"].endswith("/a1"))
def _boom_get(url, headers, timeout):
    raise net.NetError("down")


net.JSON_GET = _boom_get
ok("search net error honest",
   sketchfab.search("t", "q")["code"] == "net_error")

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w") as z:
    z.writestr("scene.gltf", b'{"asset":{}}')
    z.writestr("tex/d.png", b"\x89PNG....")
    z.writestr("../../evil.txt", b"x")
    z.writestr("a/b/c/d/e/f/deep.bin", b"y")
ZIP = buf.getvalue()


def _skfb_get(url, headers, timeout):
    if url.endswith("/download"):
        return 200, {"gltf": {"url": "https://cdn/x.zip"}}
    return 200, {"name": "Robot", "user": {"displayName": "Ann"},
                 "license": {"label": "CC-BY", "url": "https://l"}}


net.JSON_GET = _skfb_get
net.BIN_GET = lambda u, h, t, m: (200, ZIP)
d = sketchfab.download("tok", "a1", os.path.join(_TMP, "dl1"))
ok("zip download ok", d.get("ok") and d["entry"] == "scene.gltf",
   str(d)[:120])
ok("zip-slip + depth contained",
   "evil.txt" not in str(d["files"]) and "deep.bin" not in str(d["files"]))
ok("attribution captured",
   d["attribution"].get("author") == "Ann"
   and d["attribution"].get("license") == "CC-BY")
net.BIN_GET = lambda u, h, t, m: (200, FAKE_GLB)
d2 = sketchfab.download("tok", "a1", os.path.join(_TMP, "dl2"))
ok("bare .glb accepted", d2.get("ok") and d2["entry"] == "model.glb")
ok("bad uid rejected", sketchfab.download("t", "../x", _TMP)["code"] == "bad_uid")
net.JSON_GET = lambda u, h, t: (200, {})
ok("no archive url honest",
   sketchfab.download("t", "a1", _TMP)["code"] == "not_downloadable")

sec("MESHY (stubbed)")
reset_net()
ok("create without key -> needs-key",
   meshy.create("", "x")["code"] == "needs-key")
net.JSON_POST = lambda u, p, h, t: (200, {"result": "task-9"})
c = meshy.create("k", "a robot")
ok("create ok", c == {"ok": True, "task_id": "task-9"}, str(c))
net.JSON_GET = lambda u, h, t: (200, {"status": "SUCCEEDED",
                                      "model_urls": {"glb": "https://cdn/m.glb"}})
sleeps = []
p = meshy.poll("k", "task-9", sleep_fn=sleeps.append)
ok("poll succeeded", p.get("glb_url") == "https://cdn/m.glb")
net.JSON_GET = lambda u, h, t: (200, {"status": "FAILED",
                                      "task_error": {"message": "no credits"}})
p2 = meshy.poll("k", "task-9", sleep_fn=sleeps.append)
ok("poll failed honest",
   p2["code"] == "task_failed" and "no credits" in p2["message"])
net.JSON_GET = lambda u, h, t: (200, {"status": "PENDING"})
p3 = meshy.poll("k", "t", tries=3, interval=0, sleep_fn=sleeps.append)
ok("poll timeout honest + bounded",
   p3["code"] == "timeout" and len(sleeps) == 3, str(p3)[:80])
net.BIN_GET = lambda u, h, t, m: (200, FAKE_GLB)
ok("download magic-checks",
   meshy.download("https://cdn/m.glb").get("ok") is True)
net.BIN_GET = lambda u, h, t, m: (200, b"nope")
ok("download rejects non-glb",
   meshy.download("https://cdn/m.glb")["code"] == "bad_file")
ok("download rejects bad url",
   meshy.download("http://x")["code"] == "bad_url")
net.JSON_POST = lambda u, p, h, t: (200, {"result": "t1"})
net.JSON_GET = lambda u, h, t: (200, {"status": "SUCCEEDED",
                                      "model_urls": {"glb": "https://c/m.glb"}})
net.BIN_GET = lambda u, h, t, m: (200, FAKE_GLB)
g = meshy.generate("k", "robot", sleep_fn=lambda s: None)
ok("one-shot ok", g.get("ok") and len(g["blob"]) == len(FAKE_GLB))

sec("PROCEDURAL (stubbed ollama)")
reset_net()
procedural.OLLAMA_FN = lambda p: (
    '{"parts": [{"prim": "box", "size": 1, "pos": [0, 0.5, 0], '
    '"color": "#123456"}]}')
g2 = procedural.generate_via_ollama("robot")
ok("stub builds glb",
   g2.get("ok") and g2["blob"][:4] == b"glTF" and g2["parts"] == 1)
procedural.OLLAMA_FN = lambda p: "i am a teapot, no json here"
g3 = procedural.generate_via_ollama("robot")
ok("prose -> bad_spec", g3["code"] == "bad_spec", g3["message"][:70])
procedural.OLLAMA_FN = lambda p: '{"parts": []}'
g4 = procedural.generate_via_ollama("robot")
ok("empty parts -> bad_spec", g4["code"] == "bad_spec")

sec("CHAIN (studio.create, stubbed)")
reset_net()
studio._vault_key = lambda provider: None  # dev-machine keys stay out
net.BIN_GET = lambda u, h, t, m: (200, FAKE_GLB)
r = studio.create("retro radio music box")
ok("khronos wins on keywords",
   r.get("ok") and r["model"]["provider"] == "khronos", str(r)[:100])
ok("meta urls",
   r["model"]["viewUrl"].startswith("/models/files/")
   and r["model"]["viewerUrl"].startswith("/models?m="))
procedural.OLLAMA_FN = lambda p: '{"parts": [{"prim": "sphere"}]}'
net.BIN_GET = lambda u, h, t, m: (200, FAKE_GLB)
r2 = studio.create("iron man mark 42")
ok("ollama fallback last",
   r2.get("ok") and [s["source"] for s in r2["steps"]] ==
   ["sketchfab", "khronos", "meshy", "ollama"], str(r2["steps"])[:160])
r3 = studio.create("iron man mark 42", prefer="ollama")
ok("prefer jumps the queue",
   [s["source"] for s in r3["steps"]][0] == "ollama")
def _boom_bin(url, headers, timeout, max_bytes):
    raise net.NetError("down")


procedural.OLLAMA_FN = lambda p: "garbage"
net.BIN_GET = _boom_bin
r4 = studio.create("retro radio music box")
ok("all-fail honest",
   r4.get("ok") is False and r4["code"] == "all_failed"
   and len(r4["steps"]) == 4, str(r4["message"])[:130])
ok("empty query honest",
   studio.create("   ")["code"] == "bad_query")

sec("FETCH (single candidate)")
reset_net()
net.BIN_GET = lambda u, h, t, m: (200, FAKE_GLB)
f1 = studio.fetch("khronos", "duck")
ok("khronos fetch ok",
   f1.get("ok") and f1["model"]["provider"] == "khronos"
   and f1["model"]["name"] == "Duck", str(f1)[:100])
ok("khronos fetch miss",
   studio.fetch("khronos", "nope")["code"] == "not_found")
ok("sketchfab fetch needs key",
   studio.fetch("sketchfab", "a1")["code"] == "needs-key")
ok("bad provider honest",
   studio.fetch("meshy", "x")["code"] == "bad_provider")

sec("STORE + CAPABILITIES")
reset_net()
ids = {m["id"] for m in studio.list_models()["models"]}
ok("chain + fetch saved 4 models",
   ids == {r["model"]["id"], r2["model"]["id"], r3["model"]["id"],
           f1["model"]["id"]}, str(ids))
g = studio.get_model(r["model"]["id"])
ok("get ok", g.get("ok") and "viewUrl" in g["model"])
ok("get missing", studio.get_model("0" * 16)["code"] == "not_found")
mid = r["model"]["id"]
ok("read asset",
   store.read_asset(mid, "model.glb") == FAKE_GLB)
ok("read traversal -> None",
   store.read_asset(mid, "../../x") is None
   and store.read_asset("../x", "model.glb") is None)
ok("delete ok", studio.delete_model(mid)["ok"] is True)
ok("double delete honest",
   studio.delete_model(mid)["code"] == "not_found")
caps = studio.capabilities()
ok("capabilities shape",
   caps.get("ok") and set(caps["providers"]) == {"sketchfab", "khronos",
                                                 "meshy", "ollama"})
ok("khronos count + ollama flags",
   caps["providers"]["khronos"]["models"] == 12
   and isinstance(caps["providers"]["ollama"]["running"], bool))
reset_net()

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
