"""Orchestrator: library -> text-to-3D API -> Ollama fallback (last, explicit).

Every attempt is logged into `steps` so the UI can show exactly what was
tried and why the winner won. Nothing is ever faked: a provider without a
key reports needs-key, and total failure returns the honest ladder.
"""

from . import khronos
from . import meshy
from . import net
from . import procedural
from . import sketchfab
from . import store


def _vault_key(provider):
    try:
        from persistence.vault import credential_vault
        return credential_vault.get_key(provider) or None
    except Exception:
        return None


def _ollama_state():
    try:
        from server import ollama_proxy
        st = ollama_proxy.status(timeout=5, with_capabilities=False)
        return {"running": bool(st.get("running")),
                "models": list(st.get("names") or [])}
    except Exception:
        return {"running": False, "models": []}


def capabilities():
    try:
        from server import devtools as _dt
        timeout = _dt.get_ollama_timeout()
    except Exception:
        timeout = 600
    return {"ok": True, "timeoutSec": timeout,
            "providers": {
                "sketchfab": {"label": "Sketchfab library",
                              "needsKey": True,
                              "configured": bool(_vault_key("sketchfab"))},
                "khronos": {"label": "Khronos samples (keyless)",
                            "needsKey": False, "configured": True,
                            "models": len(khronos.CATALOG)},
                "meshy": {"label": "Meshy text-to-3D",
                          "needsKey": True,
                          "configured": bool(_vault_key("meshy"))},
                "ollama": dict({"label": "Ollama procedural (fallback, non-preferred)",
                                "needsKey": False}, **_ollama_state())}}


def _save_result(query, source, provider, entry, files, attrib, steps):
    mid = store.new_id()
    total = sum(len(v) for v in files.values())
    meta = {"id": mid, "name": " ".join((query or "model").split())[:80],
            "query": (query or "")[:200], "source": source,
            "provider": provider, "entry": entry,
            "bytes": total, "created_at": store.stamp(),
            "attribution": attrib or {}, "steps": steps}
    store.save(mid, meta, files)
    meta = dict(meta)
    meta["viewUrl"] = "/models/files/%s/%s" % (mid, entry)
    meta["viewerUrl"] = "/models?m=%s" % mid
    return meta


def search_library(query):
    """Candidates WITHOUT downloading (UI preview). Keyless-safe."""
    out = []
    key = _vault_key("sketchfab")
    if key:
        r = sketchfab.search(key, query)
        if r.get("ok"):
            out.extend(r["results"][:6])
    out.extend([{k: v for k, v in h.items() if k != "url"}
                for h in khronos.search(query)])
    return {"ok": True, "results": out,
            "sketchfab": "keyed" if key else "needs-key"}


def create(query, prefer=None):
    """Build/fetch one model. prefer: None | sketchfab | khronos | meshy | ollama."""
    q = " ".join((query or "").split())[:200]
    if not q:
        return {"ok": False, "code": "bad_query",
                "message": "Describe the model to make.", "steps": []}
    steps = []
    order = [prefer] if prefer in ("sketchfab", "khronos", "meshy", "ollama") else []
    order += [p for p in ("sketchfab", "khronos", "meshy", "ollama")
              if p not in order]

    for provider in order:
        if provider == "sketchfab":
            key = _vault_key("sketchfab")
            if not key:
                steps.append({"source": "sketchfab", "ok": False,
                              "detail": "no API key (3D Models → Keys)"})
                continue
            found = sketchfab.search(key, q)
            if not found.get("ok") or not found.get("results"):
                steps.append({"source": "sketchfab", "ok": False,
                              "detail": found.get("message") or "no matches"})
                continue
            cand = found["results"][0]
            import tempfile
            tmp = tempfile.mkdtemp(prefix="aura-skfb-")
            dl = sketchfab.download(key, cand["id"], tmp)
            if not dl.get("ok"):
                steps.append({"source": "sketchfab", "ok": False,
                              "detail": dl.get("message")})
                continue
            import os
            files = {}
            for rel in dl["files"]:
                with open(os.path.join(tmp, *rel.split("/")), "rb") as f:
                    files[rel] = f.read()
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
            steps.append({"source": "sketchfab", "ok": True,
                          "detail": cand.get("name", cand["id"])})
            meta = _save_result(q, "library", "sketchfab", dl["entry"],
                                files, dl.get("attribution"), steps)
            return {"ok": True, "model": meta, "steps": steps}

        if provider == "khronos":
            hits = khronos.search(q)
            if not hits:
                steps.append({"source": "khronos", "ok": False,
                              "detail": "no keyword match in %d samples"
                                        % len(khronos.CATALOG)})
                continue
            try:
                _s, blob = net.bin_get(hits[0]["url"], {}, timeout=120)
            except net.NetError as e:
                steps.append({"source": "khronos", "ok": False,
                              "detail": "download failed: %s" % e})
                continue
            if blob[:4] != b"glTF" or len(blob) < 32:
                steps.append({"source": "khronos", "ok": False,
                              "detail": "bad file bytes"})
                continue
            steps.append({"source": "khronos", "ok": True,
                          "detail": hits[0]["name"]})
            meta = _save_result(q, "library", "khronos", "model.glb",
                                {"model.glb": blob},
                                {"source": "khronos", "name": hits[0]["name"],
                                 "url": hits[0]["url"]}, steps)
            return {"ok": True, "model": meta, "steps": steps}

        if provider == "meshy":
            key = _vault_key("meshy")
            if not key:
                steps.append({"source": "meshy", "ok": False,
                              "detail": "no API key (3D Models → Keys)"})
                continue
            gen = meshy.generate(key, q)
            if not gen.get("ok"):
                steps.append({"source": "meshy", "ok": False,
                              "detail": gen.get("message")})
                continue
            steps.append({"source": "meshy", "ok": True,
                          "detail": "task %s" % gen.get("task_id")})
            meta = _save_result(q, "generated", "meshy", "model.glb",
                                {"model.glb": gen["blob"]},
                                {"source": "meshy",
                                 "task": gen.get("task_id")}, steps)
            return {"ok": True, "model": meta, "steps": steps}

        if provider == "ollama":
            gen = procedural.generate_via_ollama(q)
            if not gen.get("ok"):
                steps.append({"source": "ollama", "ok": False,
                              "detail": gen.get("message")})
                continue
            steps.append({"source": "ollama", "ok": True,
                          "detail": "procedural fallback, %d parts%s"
                                    % (gen.get("parts", 0),
                                       " (%s)" % gen.get("model")
                                       if gen.get("model") else "")})
            meta = _save_result(q, "procedural-fallback", "ollama",
                                "model.glb", {"model.glb": gen["blob"]},
                                {"source": "ollama-fallback",
                                 "model": gen.get("model", ""),
                                 "notes": gen.get("notes", [])}, steps)
            return {"ok": True, "model": meta, "steps": steps}

    details = "; ".join("%s: %s" % (s["source"], s["detail"]) for s in steps)
    return {"ok": False, "code": "all_failed", "steps": steps,
            "message": "Could not build '%s'. %s" % (q, details)}


def fetch(provider, ref):
    """Fetch one library candidate by id (from search_library)."""
    if provider == "khronos":
        hits = [e for e in khronos.CATALOG if e["id"] == ref]
        if not hits:
            return {"ok": False, "code": "not_found",
                    "message": "No such Khronos sample."}
        try:
            _s, blob = net.bin_get(khronos.BASE + "/" + hits[0]["file"], {},
                                   timeout=120)
        except net.NetError as e:
            return {"ok": False, "code": "net_error",
                    "message": "Download failed: %s" % e}
        if blob[:4] != b"glTF" or len(blob) < 32:
            return {"ok": False, "code": "bad_file",
                    "message": "Bad file bytes."}
        steps = [{"source": "khronos", "ok": True,
                  "detail": "picked: " + hits[0]["name"]}]
        meta = _save_result(hits[0]["name"], "library", "khronos",
                            "model.glb", {"model.glb": blob},
                            {"source": "khronos", "name": hits[0]["name"]},
                            steps)
        return {"ok": True, "model": meta, "steps": steps}
    if provider == "sketchfab":
        key = _vault_key("sketchfab")
        if not key:
            return {"ok": False, "code": "needs-key",
                    "message": "Sketchfab needs an API token (3D Models → Keys)."}
        import os
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="aura-skfb-")
        dl = sketchfab.download(key, ref, tmp)
        if not dl.get("ok"):
            shutil.rmtree(tmp, ignore_errors=True)
            return {"ok": False, "code": dl.get("code", "fetch_failed"),
                    "message": dl.get("message")}
        files = {}
        for rel in dl["files"]:
            with open(os.path.join(tmp, *rel.split("/")), "rb") as f:
                files[rel] = f.read()
        shutil.rmtree(tmp, ignore_errors=True)
        steps = [{"source": "sketchfab", "ok": True,
                  "detail": "picked: %s" % ref}]
        meta = _save_result((dl.get("attribution") or {}).get("name") or ref,
                            "library", "sketchfab", dl["entry"], files,
                            dl.get("attribution"), steps)
        return {"ok": True, "model": meta, "steps": steps}
    return {"ok": False, "code": "bad_provider",
            "message": "Fetch supports sketchfab + khronos ids."}


def list_models():
    out = []
    for m in store.list_all():
        d = dict(m)
        d["viewUrl"] = "/models/files/%s/%s" % (m["id"], m.get("entry", ""))
        d["viewerUrl"] = "/models?m=%s" % m["id"]
        out.append(d)
    return {"ok": True, "models": out}


def get_model(model_id):
    m = store.load_meta(model_id)
    if not m:
        return {"ok": False, "code": "not_found",
                "message": "No such model."}
    d = dict(m)
    d["viewUrl"] = "/models/files/%s/%s" % (m["id"], m.get("entry", ""))
    d["viewerUrl"] = "/models?m=%s" % m["id"]
    return {"ok": True, "model": d}


def delete_model(model_id):
    return store.delete(model_id)
