"""Sketchfab provider (keyed): search + glTF archive download.

API: GET /v3/search?type=models&q=…&downloadable=true and
GET /v3/models/{uid}/download, both with `Authorization: Token <api-token>`.
The download call returns a short-lived archive URL (no caching it).
"""

import io
import os
import zipfile

from . import net

API = "https://api.sketchfab.com/v3"


def _headers(token):
    return {"Authorization": "Token %s" % token}


def search(token, query, count=6):
    if not token:
        return {"ok": False, "code": "needs-key",
                "message": "Sketchfab needs an API token (3D Models → Keys)."}
    q = (query or "").strip()
    if not q:
        return {"ok": False, "code": "bad_query",
                "message": "Say what to look for."}
    from urllib.parse import quote_plus
    url = "%s/search?type=models&downloadable=true&count=%d&q=%s" % (
        API, max(1, min(int(count or 6), 24)), quote_plus(q[:120]))
    try:
        _status, data = net.json_get(url, _headers(token), timeout=30)
    except net.NetError as e:
        return {"ok": False, "code": "net_error",
                "message": "Sketchfab search failed: %s" % e}
    out = []
    for r in (data or {}).get("results", []) or []:
        if not isinstance(r, dict):
            continue
        if "isDownloadable" in r and not r.get("isDownloadable"):
            continue
        uid = r.get("uid") or ""
        if not uid:
            continue
        user = r.get("user") or {}
        out.append({"provider": "sketchfab", "id": uid,
                    "name": r.get("name") or uid,
                    "author": user.get("displayName") or user.get("username") or "",
                    "viewerUrl": "https://sketchfab.com/3d-models/%s" % uid,
                    "downloadable": True})
    return {"ok": True, "results": out}


def _pick_entry(names):
    low = [(n.lower(), n) for n in names]
    for n, orig in low:
        if n.endswith(".glb"):
            return orig
    for n, orig in low:
        if n.endswith(".gltf"):
            return orig
    return None


def download(token, uid, dest_dir):
    """Fetch + unzip the glTF archive into dest_dir. Returns file map."""
    if not token:
        return {"ok": False, "code": "needs-key",
                "message": "Sketchfab needs an API token."}
    uid = (uid or "").strip()
    if not uid or "/" in uid or len(uid) > 64:
        return {"ok": False, "code": "bad_uid", "message": "Bad model id."}
    try:
        _s, meta = net.json_get("%s/models/%s/download" % (API, uid),
                                _headers(token), timeout=30)
    except net.NetError as e:
        return {"ok": False, "code": "net_error",
                "message": "Sketchfab download request failed: %s" % e}
    arch = ((meta or {}).get("gltf") or {}).get("url") or ""
    if not arch:
        return {"ok": False, "code": "not_downloadable",
                "message": "That model is not downloadable (author disabled it)."}
    try:
        _s, blob = net.bin_get(arch, {}, timeout=300)
    except net.NetError as e:
        return {"ok": False, "code": "net_error",
                "message": "Archive download failed: %s" % e}
    files = {}
    if blob[:2] == b"PK":
        try:
            zf = zipfile.ZipFile(io.BytesIO(blob))
        except Exception:
            return {"ok": False, "code": "bad_archive",
                    "message": "Sketchfab sent an unreadable archive."}
        for info in zf.infolist():
            if info.is_dir() or info.file_size > (100 << 20):
                continue
            name = info.filename.replace("\\", "/").strip("/")
            raw = name.split("/")
            if not raw or any(p in ("", ".", "..") for p in raw):
                continue
            parts = raw
            if len(parts) > 6:
                continue
            files["/".join(parts)] = zf.read(info.filename)
    elif blob[:4] == b"glTF":
        files["model.glb"] = blob
    else:
        return {"ok": False, "code": "bad_archive",
                "message": "Sketchfab sent an unknown file type."}
    entry = _pick_entry(files)
    if not entry:
        return {"ok": False, "code": "no_entry",
                "message": "Archive has no .glb/.gltf entry."}
    attrib = {"source": "sketchfab", "uid": uid}
    try:
        _s, detail = net.json_get("%s/models/%s" % (API, uid),
                                  _headers(token), timeout=30)
        user = (detail or {}).get("user") or {}
        lic = (detail or {}).get("license") or {}
        attrib.update({
            "name": (detail or {}).get("name") or uid,
            "author": user.get("displayName") or user.get("username") or "",
            "authorUrl": user.get("profileUrl") or "",
            "license": lic.get("label") or "",
            "licenseUrl": lic.get("url") or "",
            "viewerUrl": "https://sketchfab.com/3d-models/%s" % uid})
    except net.NetError:
        attrib["viewerUrl"] = "https://sketchfab.com/3d-models/%s" % uid
    try:
        os.makedirs(dest_dir, exist_ok=True)
        for rel, data in files.items():
            dest = os.path.join(dest_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(dest) or dest_dir, exist_ok=True)
            with open(dest, "wb") as f:
                f.write(data)
    except OSError as e:
        return {"ok": False, "code": "save_failed",
                "message": "Could not save the model: %s" % e}
    return {"ok": True, "entry": entry, "files": sorted(files),
            "bytes": sum(len(v) for v in files.values()),
            "attribution": attrib}
