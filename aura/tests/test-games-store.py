#!/usr/bin/env python3
"""
AURA :: Game Studio store tests.
=================================
Create/get/list/delete roundtrip in an isolated data dir, id validation
(traversal-proof), unknown-template honesty, and save/load roundtrips.

    python3 tests/test-games-store.py
"""
import json
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="aura-games-store-")
os.environ["AURA_DATA_DIR"] = _TMP
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.games import store, studio  # noqa: E402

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


sec("ISOLATION")
ok("games dir lands under tmp data dir",
   store.games_dir().startswith(_TMP), store.games_dir())

sec("ID VALIDATION — traversal-proof")
ok("fresh ids are valid", store.valid_id(store.new_id()))
for bad in ("", "x", "abc", "a" * 15, "b" * 17, "A" * 16, "../play/x",
            "..", "12/34", "g那些", None, 123, "a b c d e f 1 2"):
    ok("rejects %r" % (bad,), not store.valid_id(bad))
ok("load_html(traversal) → None",
   store.load_html("../../etc/passwd") is None)
ok("load_meta(traversal) → None",
   store.load_meta("..\\..\\x") is None)
ok("delete(traversal) → invalid_id",
   store.delete("../x") == {"ok": False, "code": "invalid_id",
                            "message": "Not a game id."})

sec("CREATE")
r = studio.create("snake", {"title": "Slinky <b>", "speed": 5})
ok("create ok", r.get("ok") is True, str(r)[:120])
g = r["game"]
ok("meta shape",
   all(k in g for k in ("id", "template", "title", "theme", "params",
                        "created_at", "bytes", "playUrl", "previewUrl")),
   str(sorted(g))[:120])
ok("id valid", store.valid_id(g["id"]), g["id"])
ok("title stored raw (escaped at render)",
   g["title"] == "Slinky <b>", g["title"])
ok("play/preview urls",
   g["playUrl"] == "/games/go/%s" % g["id"]
   and g["previewUrl"] == "/games/play/%s" % g["id"])
p = os.path.join(store.games_dir(), g["id"])
ok("files on disk",
   os.path.isfile(os.path.join(p, "index.html"))
   and os.path.isfile(os.path.join(p, "meta.json")))
saved = open(os.path.join(p, "index.html"), encoding="utf-8").read()
ok("saved html escapes title", "Slinky &lt;b&gt;" in saved)
meta_disk = json.load(open(os.path.join(p, "meta.json"), encoding="utf-8"))
ok("meta.json roundtrips id+template",
   meta_disk["id"] == g["id"] and meta_disk["template"] == "snake")
r2 = studio.create("nope", {})
ok("unknown template → honest error",
   r2.get("ok") is False and r2.get("code") == "unknown_template",
   str(r2)[:100])

sec("LIST + LOAD")
r3 = studio.create("mines", {"title": "Boomfield"})
ok("second create ok", r3.get("ok") is True)
listed = studio.list_games()
ok("list ok with 2 games",
   listed.get("ok") is True and len(listed["games"]) == 2,
   str(len(listed.get("games", []))))
ok("list carries urls",
   all("playUrl" in m and "previewUrl" in m for m in listed["games"]))
ok("list holds both ids",
   {m["id"] for m in listed["games"]} == {g["id"], r3["game"]["id"]})
ok("load_html roundtrip",
   store.load_html(g["id"]) == saved)
ok("load_meta roundtrip",
   (store.load_meta(g["id"]) or {}).get("title") == "Slinky <b>")
ok("load missing → None",
   store.load_html("0" * 16) is None and store.load_meta("0" * 16) is None)

sec("DELETE")
d = studio.delete_game(g["id"])
ok("delete ok", d == {"ok": True, "id": g["id"]}, str(d))
ok("dir gone", not os.path.exists(p))
ok("list shrinks to 1", len(studio.list_games()["games"]) == 1)
d2 = studio.delete_game(g["id"])
ok("double delete → not_found",
   d2.get("code") == "not_found", str(d2))
d3 = studio.delete_game("bogus")
ok("delete bad id → invalid_id", d3.get("code") == "invalid_id", str(d3))

g1 = studio.create("snake", {"title": "pin me"})
g2 = studio.create("pong", {"title": "stay loose"})
ok("pin on",
   studio.set_pinned(g1["game"]["id"], True).get("pinned") is True)
_pinned_first = studio.list_games()["games"]
ok("pinned sorts first + flag survives reload",
   _pinned_first[0]["id"] == g1["game"]["id"]
   and _pinned_first[0]["pinned"] is True)
ok("pin off",
   studio.set_pinned(g1["game"]["id"], False).get("pinned") is False)
ok("pin missing → not_found",
   studio.set_pinned("0123456789abcdef", True).get("code") == "not_found")
ok("pin bad id → invalid_id",
   studio.set_pinned("bogus", True).get("code") == "invalid_id")

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
