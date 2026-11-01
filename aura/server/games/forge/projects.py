"""NOVA Game Forge — project store, versions, exports.

Layout: <data>/forge/projects/<id>/
    meta.json              spec, status, provider, versions[], log
    v<N>/                  immutable snapshot of every file at version N
    current/               the working copy the preview serves
    exports/<name>.zip     ZIP exports (source only, never a key, never meta)

Ids are 16 lowercase hex chars and are validated before any path is built, so
neither the preview route nor an action can traverse anywhere.
"""

import json
import os
import re
import secrets
import shutil
import time
import zipfile

_ID_RE = re.compile(r"^[0-9a-f]{16}$")


def valid_id(pid):
    return isinstance(pid, str) and bool(_ID_RE.match(pid))


def new_id():
    return secrets.token_hex(8)


def root_dir():
    try:
        from persistence.db import get_default_db_dir
        base = get_default_db_dir()
    except Exception:
        if "AURA_DATA_DIR" in os.environ:
            base = os.environ["AURA_DATA_DIR"]
        elif os.name == "nt":
            lad = os.environ.get("LOCALAPPDATA") or os.path.expanduser(
                "~\\AppData\\Local")
            base = os.path.join(lad, "AURA")
        else:
            base = os.path.expanduser("~/.aura")
    d = os.path.join(str(base), "forge", "projects")
    os.makedirs(d, exist_ok=True)
    return d


def project_dir(pid):
    if not valid_id(pid):
        raise ValueError("invalid project id")
    return os.path.join(root_dir(), pid)


def _meta_path(pid):
    return os.path.join(project_dir(pid), "meta.json")


def load_meta(pid):
    try:
        with open(_meta_path(pid), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_meta(pid, meta):
    meta["updated"] = int(time.time())
    tmp = _meta_path(pid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    os.replace(tmp, _meta_path(pid))
    return meta


def create(spec, provider="", model="", title=""):
    pid = new_id()
    os.makedirs(project_dir(pid), exist_ok=True)
    meta = {
        "id": pid,
        "title": " ".join((title or spec.get("title") or "Untitled").split())[:60],
        "spec": spec,
        "status": "planned",
        "provider": provider,
        "model": model,
        "created": int(time.time()),
        "updated": int(time.time()),
        "versions": [],
        "currentVersion": 0,
        "log": [],
        "usage": {},
        "exports": [],
    }
    save_meta(pid, meta)
    return meta


def add_log(pid, line, kind="info"):
    meta = load_meta(pid)
    if not meta:
        return None
    meta.setdefault("log", []).append(
        {"t": int(time.time()), "kind": kind, "text": str(line)[:500]})
    meta["log"] = meta["log"][-120:]
    return save_meta(pid, meta)


def save_version(pid, files, label="", status="generated_untested", report=None,
                 provider="", model="", usage=None):
    """Snapshot files as version N (immutable) and refresh `current/`."""
    meta = load_meta(pid)
    if not meta:
        raise ValueError("no such project")
    from . import files as files_mod
    n = len(meta.get("versions") or []) + 1
    vdir = os.path.join(project_dir(pid), "v%d" % n)
    os.makedirs(vdir, exist_ok=True)
    files_mod.write_tree(vdir, files)
    cur = os.path.join(project_dir(pid), "current")
    shutil.rmtree(cur, ignore_errors=True)
    shutil.copytree(vdir, cur)

    entry = {
        "n": n,
        "label": " ".join((label or ("v%d" % n)).split())[:80],
        "created": int(time.time()),
        "status": status,
        "files": sorted(files),
        "bytes": sum(len((v or "").encode("utf-8")) for v in files.values()),
        "provider": provider or meta.get("provider", ""),
        "model": model or meta.get("model", ""),
    }
    if report is not None:
        entry["report"] = _trim_report(report)
    meta.setdefault("versions", []).append(entry)
    meta["currentVersion"] = n
    meta["status"] = status
    if provider:
        meta["provider"] = provider
    if model:
        meta["model"] = model
    if usage:
        meta["usage"] = usage
    save_meta(pid, meta)
    return entry


def _trim_report(report):
    """Keep reports useful in JSON without ballooning meta.json."""
    if not isinstance(report, dict):
        return {}
    out = {}
    insp = report.get("inspect") or {}
    out["inspect"] = {k: insp.get(k) for k in
                      ("ok", "errors", "warnings", "approvals", "bytes", "files")}
    launch = report.get("launch") or {}
    out["launch"] = {k: launch.get(k) for k in ("ok", "ms", "error", "requests")}
    out["smoke"] = report.get("smoke") or {}
    return out


def list_files(pid, version=None):
    d = _version_dir(pid, version)
    if not d:
        return {}
    from . import files as files_mod
    return files_mod.read_tree(d)


def _version_dir(pid, version=None):
    meta = load_meta(pid)
    if not meta:
        return None
    n = version if version else meta.get("currentVersion") or 0
    if not n:
        return None
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    if n < 1 or n > len(meta.get("versions") or []):
        return None
    return os.path.join(project_dir(pid), "v%d" % n)


def read_file(pid, path, version=None):
    d = _version_dir(pid, version)
    if not d:
        return None
    rel = str(path or "").replace("\\", "/").lstrip("/")
    if ".." in rel.split("/"):
        return None
    target = os.path.abspath(os.path.join(d, rel))
    if not target.startswith(os.path.abspath(d) + os.sep):
        return None
    try:
        with open(target, "r", encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def read_asset(pid, rel, version=None):
    """Raw bytes for the preview/preview-asset routes. None if unsafe/missing."""
    d = _version_dir(pid, version)
    if not d:
        return None
    rel = str(rel or "index.html").replace("\\", "/").lstrip("/")
    if not rel or rel.endswith("/"):
        rel += "index.html"
    if ".." in rel.split("/"):
        return None
    target = os.path.abspath(os.path.join(d, rel))
    if not target.startswith(os.path.abspath(d) + os.sep):
        return None
    try:
        with open(target, "rb") as f:
            return f.read()
    except OSError:
        return None


def restore(pid, version=None):
    """Checkpoint the current state, then restore an older version as new."""
    meta = load_meta(pid)
    if not meta:
        return {"ok": False, "message": "No such project."}
    versions = meta.get("versions") or []
    if not versions:
        return {"ok": False, "message": "Nothing saved yet."}
    if version is None:
        version = versions[-2]["n"] if len(versions) > 1 else versions[-1]["n"]
    try:
        version = int(version)
    except (TypeError, ValueError):
        return {"ok": False, "message": "Not a version number."}
    if version < 1 or version > len(versions):
        return {"ok": False, "message": "No such version."}
    old = list_files(pid, version)
    if not old:
        return {"ok": False, "message": "No such version."}
    entry = save_version(pid, old, label="restored v%s" % version,
                         status=versions[version - 1].get("status",
                                                          "generated_untested"))
    return {"ok": True, "version": entry["n"], "restoredFrom": version,
            "meta": load_meta(pid)}


def checkpoint(pid, label=""):
    files = list_files(pid)
    if not files:
        return {"ok": False, "message": "Nothing to checkpoint yet."}
    entry = save_version(pid, files, label=label or "checkpoint",
                         status=load_meta(pid).get("status", "generated_untested"))
    return {"ok": True, "version": entry}


def export_zip(pid, version=None):
    """Source-only ZIP. Never meta.json, never log, never a credential."""
    meta = load_meta(pid)
    if not meta:
        return {"ok": False, "message": "No such project."}
    files = list_files(pid, version)
    if not files:
        return {"ok": False, "message": "Nothing exported yet — build the game first."}
    n = int(version or meta.get("currentVersion") or 1)
    safe_title = re.sub(r"[^A-Za-z0-9 _\-]", "", meta.get("title") or "game")
    safe_title = (" ".join(safe_title.split()) or "game").replace(" ", "-")[:40]
    exports = os.path.join(project_dir(pid), "exports")
    os.makedirs(exports, exist_ok=True)
    name = "%s-v%d.zip" % (safe_title, n)
    path = os.path.join(exports, name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(files):
            info = zipfile.ZipInfo(rel, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, files[rel])
        z.writestr("NOVA-FORGE-SPEC.json", json.dumps(meta.get("spec") or {}, indent=1))
    meta.setdefault("exports", []).append(
        {"n": n, "name": name, "t": int(time.time()),
         "bytes": os.path.getsize(path)})
    meta["status"] = "exported"
    save_meta(pid, meta)
    return {"ok": True, "path": path, "name": name, "version": n,
            "bytes": os.path.getsize(path), "files": sorted(files)}


def delete(pid):
    if not valid_id(pid):
        return {"ok": False, "message": "Not a project id."}
    d = project_dir(pid)
    if not os.path.isdir(d):
        return {"ok": False, "message": "No such project."}
    shutil.rmtree(d, ignore_errors=True)
    return {"ok": True, "id": pid}


def list_all():
    out = []
    try:
        names = os.listdir(root_dir())
    except OSError:
        return out
    for name in names:
        meta = load_meta(name)
        if meta:
            out.append(public_meta(meta))
    out.sort(key=lambda m: -(m.get("updated") or 0))
    return out


def public_meta(meta):
    if not meta:
        return None
    pid = meta["id"]
    return {
        "id": pid,
        "title": meta.get("title", "Untitled"),
        "status": meta.get("status", "planned"),
        "provider": meta.get("provider", ""),
        "model": meta.get("model", ""),
        "created": meta.get("created"),
        "updated": meta.get("updated"),
        "currentVersion": meta.get("currentVersion", 0),
        "versions": [{k: v.get(k) for k in ("n", "label", "created", "status",
                                            "bytes", "provider", "model")}
                     for v in (meta.get("versions") or [])],
        "spec": meta.get("spec") or {},
        "usage": meta.get("usage") or {},
        "exports": meta.get("exports") or [],
        "previewUrl": "/forge/preview/%s/" % pid,
        "playUrl": "/forge/play/%s/" % pid,
        "exportUrl": "/forge/export/%s.zip" % pid,
        "log": (meta.get("log") or [])[-40:],
    }
