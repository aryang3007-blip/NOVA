"""Model store: <data-dir>/models3d/<id>/{meta.json, files/...}."""

import json
import os
import re
import secrets
import shutil
import time

_ID_RE = re.compile(r"^[0-9a-f]{16}$")


def valid_id(model_id):
    return isinstance(model_id, str) and bool(_ID_RE.match(model_id))


def new_id():
    return secrets.token_hex(8)


def models_dir():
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
    d = os.path.join(str(base), "models3d")
    os.makedirs(d, exist_ok=True)
    return d


def _model_dir(model_id):
    return os.path.join(models_dir(), model_id)


def save(model_id, meta, files):
    """files: {relpath: bytes}. Relpaths are sanitized flat-or-nested."""
    if not valid_id(model_id):
        raise ValueError("invalid model id")
    root = os.path.join(_model_dir(model_id), "files")
    os.makedirs(root, exist_ok=True)
    names = []
    for rel, blob in files.items():
        safe = rel.replace("\\", "/").strip("/")
        parts = safe.split("/")
        if not parts or any(p in ("", ".", "..") for p in parts):
            continue
        dest = os.path.join(root, *parts)
        if os.path.commonpath([root, os.path.abspath(dest)]) != root:
            continue
        os.makedirs(os.path.dirname(dest) or root, exist_ok=True)
        with open(dest, "wb") as f:
            f.write(bytes(blob))
        names.append("/".join(parts))
    meta = dict(meta)
    meta["files"] = sorted(names)
    with open(os.path.join(_model_dir(model_id), "meta.json"), "w",
              encoding="utf-8") as f:
        json.dump(meta, f)
    return meta


def load_meta(model_id):
    if not valid_id(model_id):
        return None
    try:
        with open(os.path.join(_model_dir(model_id), "meta.json"), "r",
                  encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def read_asset(model_id, rel):
    """File bytes for /models/files/<id>/<rel>. None unless safely inside."""
    if not valid_id(model_id):
        return None
    root = os.path.join(_model_dir(model_id), "files")
    safe = (rel or "").replace("\\", "/").strip("/")
    parts = safe.split("/")
    if not parts or any(p in ("", ".", "..") for p in parts):
        return None
    dest = os.path.join(root, *parts)
    if os.path.commonpath([root, os.path.abspath(dest)]) != root:
        return None
    try:
        with open(dest, "rb") as f:
            return f.read()
    except OSError:
        return None


def list_all():
    out = []
    try:
        names = os.listdir(models_dir())
    except OSError:
        return out
    for name in names:
        meta = load_meta(name)
        if meta:
            out.append(meta)
    out.sort(key=lambda m: m.get("created_at", 0), reverse=True)
    return out


def delete(model_id):
    if not valid_id(model_id):
        return {"ok": False, "code": "invalid_id",
                "message": "Not a model id."}
    d = _model_dir(model_id)
    if not os.path.isdir(d):
        return {"ok": False, "code": "not_found",
                "message": "No such model."}
    shutil.rmtree(d, ignore_errors=True)
    return {"ok": True, "id": model_id}


def stamp():
    return int(time.time())
