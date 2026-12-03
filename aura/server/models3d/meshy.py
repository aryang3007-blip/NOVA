"""Meshy provider (keyed): text-to-3D task lifecycle.

POST /openapi/v2/text-to-3d {mode: preview, prompt, art_style} -> task id,
then poll GET …/{id} until SUCCEEDED (model_urls.glb) or FAILED.
"""

import time

from . import net

BASE = "https://api.meshy.ai/openapi/v2/text-to-3d"
STYLES = ("realistic", "cartoon", "low-poly", "sculpture", "pbr")


def _headers(key):
    return {"Authorization": "Bearer %s" % key}


def create(key, prompt, art_style="realistic"):
    if not key:
        return {"ok": False, "code": "needs-key",
                "message": "Meshy needs an API key (3D Models → Keys)."}
    p = (prompt or "").strip()
    if not p:
        return {"ok": False, "code": "bad_prompt",
                "message": "Describe the model to build."}
    style = art_style if art_style in STYLES else "realistic"
    try:
        _s, data = net.json_post(
            BASE, {"mode": "preview", "prompt": p[:1000],
                   "art_style": style},
            _headers(key), timeout=60)
    except net.NetError as e:
        return {"ok": False, "code": "net_error",
                "message": "Meshy task creation failed: %s" % e}
    task = (data or {}).get("result") or ""
    if not task:
        return {"ok": False, "code": "bad_response",
                "message": "Meshy did not return a task id."}
    return {"ok": True, "task_id": task}


def poll(key, task_id, tries=60, interval=10, sleep_fn=None):
    """Poll until SUCCEEDED/FAILED. tries*interval bounds the wait."""
    if not key or not task_id:
        return {"ok": False, "code": "bad_args",
                "message": "Meshy poll needs a key and task id."}
    sleep = sleep_fn or time.sleep
    last = None
    for _ in range(max(1, tries)):
        try:
            _s, data = net.json_get("%s/%s" % (BASE, task_id),
                                    _headers(key), timeout=60)
        except net.NetError as e:
            return {"ok": False, "code": "net_error",
                    "message": "Meshy poll failed: %s" % e}
        last = data or {}
        status = last.get("status") or ""
        if status == "SUCCEEDED":
            glb = (last.get("model_urls") or {}).get("glb") or ""
            if not glb:
                return {"ok": False, "code": "no_output",
                        "message": "Meshy finished but gave no .glb URL."}
            return {"ok": True, "status": status, "glb_url": glb,
                    "task": last}
        if status in ("FAILED", "CANCELED", "EXPIRED"):
            err = (last.get("task_error") or {}).get("message") or status
            return {"ok": False, "code": "task_failed",
                    "message": "Meshy task %s: %s" % (status, err)}
        sleep(max(0, interval))
    return {"ok": False, "code": "timeout",
            "message": "Meshy is still working after %d checks — try again later."
                       % max(1, tries)}


def download(glb_url, max_bytes=200 << 20):
    if not (glb_url or "").startswith("https://"):
        return {"ok": False, "code": "bad_url",
                "message": "Meshy gave an unusable download URL."}
    try:
        _s, blob = net.bin_get(glb_url, {}, timeout=300,
                               max_bytes=max_bytes)
    except net.NetError as e:
        return {"ok": False, "code": "net_error",
                "message": "Meshy download failed: %s" % e}
    if blob[:4] != b"glTF" or len(blob) < 32:
        return {"ok": False, "code": "bad_file",
                "message": "Meshy sent bytes that are not a .glb."}
    return {"ok": True, "blob": blob}


def generate(key, prompt, art_style="realistic", tries=60, interval=10,
             sleep_fn=None):
    """One-shot: create -> poll -> download. Returns {ok, blob?, steps}."""
    steps = []
    c = create(key, prompt, art_style)
    steps.append({"stage": "create", "ok": c.get("ok") is True,
                  "detail": c.get("task_id") or c.get("message")})
    if not c.get("ok"):
        return {"ok": False, "steps": steps, "message": c.get("message")}
    p = poll(key, c["task_id"], tries=tries, interval=interval,
             sleep_fn=sleep_fn)
    steps.append({"stage": "poll", "ok": p.get("ok") is True,
                  "detail": p.get("status") or p.get("message")})
    if not p.get("ok"):
        return {"ok": False, "steps": steps, "message": p.get("message")}
    d = download(p["glb_url"])
    steps.append({"stage": "download", "ok": d.get("ok") is True,
                  "detail": "%d bytes" % len(d.get("blob") or b"")
                  if d.get("ok") else d.get("message")})
    if not d.get("ok"):
        return {"ok": False, "steps": steps, "message": d.get("message")}
    return {"ok": True, "steps": steps, "blob": d["blob"],
            "task_id": c["task_id"]}
