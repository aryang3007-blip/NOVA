"""AURA Game Studio — file store for created games.

Layout: <data-dir>/games/<id>/index.html + meta.json. Ids are 16 lowercase
hex chars; anything else is rejected before touching the filesystem, so
there is no path-traversal vector through /games/play/<id>.
"""

import json
import os
import re
import secrets
import shutil
import time

_ID_RE = re.compile(r"^[0-9a-f]{16}$")


def valid_id(game_id):
    return isinstance(game_id, str) and bool(_ID_RE.match(game_id))


def new_id():
    return secrets.token_hex(8)


def games_dir():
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
    d = os.path.join(str(base), "games")
    os.makedirs(d, exist_ok=True)
    return d


def _game_dir(game_id):
    return os.path.join(games_dir(), game_id)


def save(game_id, html_text, meta):
    if not valid_id(game_id):
        raise ValueError("invalid game id")
    d = _game_dir(game_id)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "index.html"), "w", encoding="utf-8") as f:
        f.write(html_text)
    with open(os.path.join(d, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f)
    return meta


def load_html(game_id):
    if not valid_id(game_id):
        return None
    p = os.path.join(_game_dir(game_id), "index.html")
    try:
        with open(p, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def load_meta(game_id):
    if not valid_id(game_id):
        return None
    p = os.path.join(_game_dir(game_id), "meta.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def list_all():
    out = []
    try:
        names = os.listdir(games_dir())
    except OSError:
        return out
    for name in names:
        meta = load_meta(name)
        if meta:
            out.append(meta)
    out.sort(key=lambda m: m.get("created_at", 0), reverse=True)
    return out


def delete(game_id):
    if not valid_id(game_id):
        return {"ok": False, "code": "invalid_id",
                "message": "Not a game id."}
    d = _game_dir(game_id)
    if not os.path.isdir(d):
        return {"ok": False, "code": "not_found",
                "message": "No such game."}
    shutil.rmtree(d, ignore_errors=True)
    return {"ok": True, "id": game_id}


def stamp():
    return int(time.time())
