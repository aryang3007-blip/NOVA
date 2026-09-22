#!/usr/bin/env python3
"""
AURA :: unified capability registry tests.
==========================================
    python3 tests/test-unicap.py

Every capability behind cap_run: offline determinism, stubbed-online
replies, honest offline failures, game sessions, graceful-degradation
branches (no Pillow, no football key, no paired phone). No network, no
models, no randomness in assertions (ranges/membership only).
"""
import os
import shutil
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="aura-unicap-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "unicap.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.capabilities import registry  # noqa: E402
from server.capabilities import net as capnet  # noqa: E402
from server.capabilities import games as capgames  # noqa: E402

P = F = 0


def ok(name, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print("  \x1b[32m✓\x1b[0m " + name)
    else:
        F += 1
        print("  \x1b[31m✗\x1b[0m " + name + ("  \x1b[90m%s\x1b[0m" % detail if detail else ""))


def run(cap, params=None):
    return registry.cap_run(cap, params or {})


print("\n── registry shape ──")
lst = registry.cap_list()
ok("cap_list ok", lst.get("ok") is True)
ok("42 capabilities", lst.get("count") == 42, str(lst.get("count")))
ok("every cap has description+online+params",
   all(set(c) == {"description", "online", "params"}
       for c in lst["capabilities"].values()))
ok("8 online, 34 offline",
   sum(1 for c in lst["capabilities"].values() if c["online"]) == 8,
   str([n for n, c in lst["capabilities"].items() if c["online"]]))
r = run("nope_nothing")
ok("unknown cap honest", r.get("ok") is False and r.get("code") == "unknown_cap")

print("\n── offline: random ──")
r = run("random_number", {})
ok("default 1-100", r["ok"] and 1 <= r["data"]["picks"][0] <= 100, str(r))
r = run("random_number", {"min": 5, "max": 6, "count": 3})
ok("range+count", r["ok"] and len(r["data"]["picks"]) == 3
   and all(5 <= v <= 6 for v in r["data"]["picks"]), str(r))
r = run("random_number", {"min": 10, "max": 1})
ok("swapped range", r["ok"] and all(1 <= v <= 10 for v in r["data"]["picks"]))
r = run("random_pick", {"items": ["a", "b", "c"], "count": 2})
ok("pick 2 of 3", r["ok"] and len(set(r["data"]["picks"])) == 2)
r = run("random_pick", {"items": "x, y"})
ok("csv items", r["ok"] and r["data"]["picks"][0] in ("x", "y"))
r = run("random_pick", {})
ok("pick needs list", r["ok"] is False and r["code"] == "bad_value")
r = run("random_password", {"length": 16})
ok("password md", r["ok"] and "🔑" in r["markdown"] and len(r["markdown"]) > 20)
r = run("random_password", {"length": 4})
ok("password clamps to 8", r["ok"] and r["data"]["length"] == 8)

print("\n── offline: base/convert ──")
r = run("base_convert", {"value": "255", "to": "hex"})
ok("255 -> hex", r["ok"] and r["data"]["result"] == "0xff", str(r))
r = run("base_convert", {"value": "0xff", "to": "dec"})
ok("0xff autodetect", r["ok"] and r["data"]["value"] == 255)
r = run("base_convert", {"value": "0b101", "to": "dec"})
ok("0b101 -> 5", r["ok"] and r["data"]["value"] == 5)
r = run("base_convert", {"value": "zz", "to": "dec"})
ok("bad digits honest", r["ok"] is False and r["code"] == "bad_value")

print("\n── offline: health math ──")
r = run("bmi", {"weight_kg": 70, "height_cm": 175})
ok("bmi 22.9 healthy", r["ok"] and r["data"]["category"] == "healthy"
   and abs(r["data"]["bmi"] - 22.9) < 0.1, str(r))
ok("bmi disclaimer", "not medical advice" in r["markdown"])
r = run("bmi", {})
ok("bmi needs values", r["ok"] is False and r["code"] == "need_values")
r = run("bmr", {"weight_kg": 70, "height_cm": 175, "age": 30, "sex": "male"})
ok("bmr male 1649", r["ok"] and r["data"]["bmr"] == 1649, str(r))
r = run("bmr", {"weight_kg": 60, "height_cm": 165, "age": 30, "sex": "female"})
ok("bmr female 1320", r["ok"] and r["data"]["bmr"] == 1320, str(r))

print("\n── offline: factor/quadratic/matrix ──")
r = run("factor", {"n": 360})
ok("factor 360", r["ok"] and r["data"]["factors"] == [2, 2, 2, 3, 3, 5], str(r))
r = run("factor", {"n": 13})
ok("factor prime", r["ok"] and r["data"]["factors"] == [13])
r = run("factor", {"n": -6})
ok("factor negative", r["ok"] and r["data"]["factors"] == [-1, 2, 3])
r = run("quadratic", {"a": 1, "b": -5, "c": 6})
ok("quadratic 2,3", r["ok"] and sorted(r["data"]["roots"]) == [2.0, 3.0], str(r))
r = run("quadratic", {"a": 1, "b": 0, "c": 1})
ok("quadratic complex", r["ok"] and "i" in r["markdown"])
r = run("quadratic", {"a": 0, "b": 2, "c": -4})
ok("quadratic linear fallback", r["ok"] and r["data"]["roots"] == [2.0])
r = run("matrix", {"op": "add", "a": [[1, 2], [3, 4]], "b": [[5, 6], [7, 8]]})
ok("matrix add", r["ok"] and r["data"]["result"] == [[6, 8], [10, 12]], str(r))
r = run("matrix", {"op": "mul", "a": [[1, 2], [3, 4]], "b": [[2, 0], [1, 2]]})
ok("matrix mul", r["ok"] and r["data"]["result"] == [[4, 4], [10, 8]])
r = run("matrix", {"op": "det", "a": [[1, 2], [3, 4]]})
ok("matrix det -2", r["ok"] and r["data"]["det"] == -2.0)
r = run("matrix", {"op": "mul", "a": [[1, 2]], "b": [[1, 2]]})
ok("matrix shape error", r["ok"] is False and r["code"] == "bad_value")

print("\n── fun: jokes/facts ──")
for kind in ("general", "dad", "programming"):
    r = run("joke", {"kind": kind})
    ok("joke %s" % kind, r["ok"] and len(r["markdown"]) > 10)
for kind in ("general", "cat", "science"):
    r = run("fact", {"kind": kind})
    ok("fact %s" % kind, r["ok"] and len(r["markdown"]) > 10)

print("\n── fun: cocktail/entertain/health ──")
r = run("cocktail", {"query": "mojito"})
ok("mojito recipe", r["ok"] and "rum" in r["markdown"].lower())
r = run("cocktail", {"ingredients": "rum mint lime"})
ok("by ingredients", r["ok"] and "mojito" in r["markdown"].lower())
r = run("cocktail", {"query": "something made up xyz"})
ok("unknown drink lists known", r["ok"] and "mojito" in r["markdown"].lower())
r = run("entertain", {"kind": "watch"})
ok("entertain watch x3", r["ok"] and len(r["data"]["picks"]) == 3)
r = run("workout", {"level": "desk"})
ok("desk workout", r["ok"] and "chair" in r["markdown"].lower())
r = run("recipe", {"query": "protein"})
ok("protein recipe", r["ok"] and "paneer" in r["markdown"].lower())
r = run("nutrition", {"food": "apple"})
ok("apple kcal", r["ok"] and r["data"]["kcal"] == 52)
r = run("nutrition", {"food": "xyzzy fruit"})
ok("unknown food honest", r["ok"] and "known" in r["data"])

print("\n── chat games ──")
r = run("rps", {"move": "rock"})
ok("rps shape", r["ok"] and r["data"]["you"] == "rock"
   and r["data"]["result"] in ("you win", "I win", "tie"), str(r))
r = run("rps", {})
ok("rps needs move", r["ok"] is False and r["code"] == "need_move")
g0 = run("guess", {})
sid = g0["data"]["session"]
ok("guess starts", g0["ok"] and "1 to **100**" in g0["markdown"])
target = capgames.SESSIONS[sid]["target"]
r = run("guess", {"session": sid, "guess": target + (1 if target < 100 else -1)})
ok("guess hint", r["ok"] and ("higher" in r["markdown"] or "lower" in r["markdown"]))
r = run("guess", {"session": sid, "guess": target})
ok("guess wins + clears", r["ok"] and r["data"]["won"] is True and sid not in capgames.SESSIONS)
h0 = run("hangman", {})
hsid = h0["data"]["session"]
word = capgames.SESSIONS[hsid]["word"]
for ch in sorted(set(word)):
    r = run("hangman", {"session": hsid, "letter": ch})
ok("hangman wins", r["ok"] and r["data"]["won"] is True, str(r))
w0 = run("wordle", {})
wsid = w0["data"]["session"]
wword = capgames.SESSIONS[wsid]["word"]
r = run("wordle", {"session": wsid, "word": "zzzzz"})
ok("wordle miss row", r["ok"] and "⬛" in r["markdown"])
r = run("wordle", {"session": wsid, "word": wword})
ok("wordle wins", r["ok"] and r["data"]["won"] is True)
t0 = run("trivia", {})
tsid = t0["data"]["session"]
score = 0
for i in range(len(capgames.TRIVIA)):
    order = capgames.SESSIONS[tsid]["order"]
    idx = capgames.SESSIONS[tsid]["idx"]
    ans = capgames.TRIVIA[order[idx]][1]
    r = run("trivia", {"session": tsid, "answer": ans})
    score += 1
ok("trivia perfect + final", r["ok"] and r["data"]["score"] == len(capgames.TRIVIA)
   and "Final score" in r["markdown"], str(r))

print("\n── online (stubbed) ──")


def stub_ok(url, timeout=10):
    if "geocoding-api" in url:
        return 200, {"results": [{"name": "Pune", "country": "India",
                                  "latitude": 18.5, "longitude": 73.8}]}
    if "api.open-meteo.com" in url and "current=" in url:
        return 200, {"current": {"temperature_2m": 29.1, "apparent_temperature": 31,
                                 "relative_humidity_2m": 55, "weather_code": 2,
                                 "wind_speed_10m": 12.5}}
    if "daily=" in url:
        return 200, {"daily": {"time": ["2026-09-22", "2026-09-23"],
                               "weather_code": [2, 61],
                               "temperature_2m_max": [30, 29],
                               "temperature_2m_min": [21, 21],
                               "precipitation_probability_max": [10, 80]}}
    if url.startswith("rss:"):
        return 200, {"items": [{"title": "Test headline one", "link": "https://x/1"},
                               {"title": "Tech breakthrough test", "link": ""}]}
    if url.startswith("csv:"):
        return 200, [{"Close": "150.25", "Open": "148.00"}]
    if "coingecko" in url:
        return 200, {"bitcoin": {"usd": 97500.5, "usd_24h_change": 2.35}}
    if "frankfurter" in url:
        return 200, {"rates": {"INR": 83.42}, "date": "2026-09-21"}
    if url.startswith("fd:"):
        return 200, {"standings": [{"table": [
            {"position": 1, "team": {"shortName": "ARS"}, "points": 60,
             "won": 19, "draw": 3, "lost": 2}]}]}
    if "mymemory" in url:
        return 200, {"responseData": {"translatedText": "नमस्ते"}}
    if "official-joke-api" in url:
        return 200, {"setup": "stub setup", "punchline": "stub punch"}
    if "uselessfacts" in url:
        return 200, {"text": "stub fact"}
    if "catfact.ninja" in url:
        return 200, {"fact": "stub cat fact"}
    raise AssertionError("unstubbed " + url)


def stub_down(url, timeout=10):
    raise capnet.NetError("boom")


capnet.JSON_GET = stub_ok
r = run("weather", {"place": "Pune"})
ok("weather stub", r["ok"] and "Pune" in r["markdown"] and "29.1" in r["markdown"], str(r))
r = run("forecast", {"place": "Pune", "days": 2})
ok("forecast stub", r["ok"] and "2026-09-23" in r["markdown"])
r = run("news", {})
ok("news stub", r["ok"] and "Test headline one" in r["markdown"])
r = run("news", {"topic": "tech"})
ok("news topic filter", r["ok"] and "Tech breakthrough" in r["markdown"]
   and "headline one" not in r["markdown"])
r = run("stocks", {"symbol": "aapl"})
ok("stocks stub", r["ok"] and "AAPL" in r["markdown"] and "150.25" in r["markdown"])
r = run("crypto", {"coin": "bitcoin"})
ok("crypto stub", r["ok"] and "97500.5" in r["markdown"] and "24h" in r["markdown"])
r = run("forex", {"currency": "INR"})
ok("forex stub", r["ok"] and "83.42" in r["markdown"])
r = run("translate", {"text": "hello", "target": "hindi"})
ok("translate stub", r["ok"] and "नमस्ते" in r["markdown"])
r = run("joke", {"fresh": "yes"})
ok("fresh joke stub", r["ok"] and "stub setup" in r["markdown"])
r = run("fact", {"kind": "cat", "fresh": "yes"})
ok("fresh cat fact stub", r["ok"] and "stub cat fact" in r["markdown"])

old_key = os.environ.pop("FOOTBALL_DATA_KEY", None)
r = run("sports", {})
ok("sports no-key honest", r["ok"] and r["data"].get("degraded") is True
   and "FOOTBALL_DATA_KEY" in r["markdown"])
os.environ["FOOTBALL_DATA_KEY"] = "test"
r = run("sports", {"competition": "PL"})
ok("sports stub table", r["ok"] and "ARS" in r["markdown"] and "60 pts" in r["markdown"])
if old_key is not None:
    os.environ["FOOTBALL_DATA_KEY"] = old_key
else:
    os.environ.pop("FOOTBALL_DATA_KEY", None)
r = run("sports", {"competition": "CRICKET"})
ok("cricket honest", r["ok"] and "cricket" in r["markdown"].lower()
   and "don't have a live cricket feed" in r["markdown"])

capnet.JSON_GET = stub_down
for cap, params in (("weather", {"place": "Pune"}), ("forecast", {"place": "Pune"}),
                    ("news", {}), ("stocks", {"symbol": "AAPL"}),
                    ("crypto", {}), ("forex", {"currency": "INR"}),
                    ("translate", {"text": "hi", "target": "hindi"})):
    r = run(cap, params)
    ok("%s offline honest" % cap, r["ok"] is False and r["code"] == "offline", str(r))
r = run("joke", {"fresh": "yes"})
ok("fresh joke falls back offline", r["ok"] and "stub" not in r["markdown"])
capnet.JSON_GET = None

print("\n── media (deps absent → honest) ──")
try:
    import PIL  # noqa: F401
    have_pil = True
except ImportError:
    have_pil = False
try:
    import qrcode  # noqa: F401
    have_qr = True
except ImportError:
    have_qr = False
r = run("qr", {"text": "hello"})
if have_qr:
    ok("qr real", r["ok"] and r["data"]["path"].endswith(".png"))
else:
    ok("qr need_dep honest", r["ok"] is False and r["code"] == "need_dep"
       and "pip install" in r["message"])
r = run("image_info", {"path": "whatever.png"})
ok("image_info %s" % ("real" if have_pil else "need_dep"),
   (r["code"] == "no_file") if have_pil else (r["code"] == "need_dep"), str(r))

print("\n── reused backends ──")
r = run("sysinfo", {})
ok("sysinfo", r["ok"] and "CPUs" in r["markdown"], str(r)[:200])
r = run("screenshot", {})
ok("screenshot honest either way",
   (r["ok"] and r["data"].get("path", "").endswith(".png"))
   or (r["ok"] is False and "message" in r), str(r)[:200])
repo = os.path.join(os.path.dirname(__file__), "..")
r = run("files_list", {"path": repo})
ok("files_list repo", r["ok"] and "serve.py" in r["markdown"], str(r)[:200])
r = run("files_find", {"name": "test-unicap.py", "path": os.path.join(repo, "tests")})
ok("files_find self", r["ok"] and "test-unicap.py" in r["markdown"], str(r)[:200])
r = run("files_find", {"name": "definitely-not-here-xyz.txt",
                       "path": os.path.join(repo, "tests")})
ok("files_find miss honest", r["ok"] and r["data"]["hits"] == [])
r = run("files_read", {"path": os.path.join(repo, "requirements.txt")})
ok("files_read", r["ok"] and "psutil" in r["markdown"])
r = run("files_read", {"path": "/etc/shadow"})
ok("files_read outside jail refused", r["ok"] is False, str(r)[:160])

org = os.path.join(os.path.expanduser("~"), "aura-unicap-org")
shutil.rmtree(org, ignore_errors=True)
os.makedirs(org)
open(os.path.join(org, "song.mp3"), "w").write("x")
open(os.path.join(org, "notes.txt"), "w").write("x")
r = run("files_organize", {"folder": org})
tok = (r.get("data") or {}).get("cap_token")
ok("organize plan", r["ok"] and tok and "would move" in r["markdown"], str(r)[:300])
r2 = run("files_organize", {"folder": org, "step": "apply", "token": tok})
ok("organize apply", r2["ok"] and "Organized" in r2["markdown"], str(r2)[:200])
r3 = run("files_organize", {"folder": org, "step": "undo"})
ok("organize undo", r3["ok"] and "Undone" in r3["markdown"], str(r3)[:200])
r4 = run("files_organize", {"folder": org, "step": "apply", "token": "bogus"})
ok("organize stale token", r4["ok"] is False and r4["code"] == "need_plan")
shutil.rmtree(org, ignore_errors=True)

from unittest import mock  # noqa: E402
from server import devices  # noqa: E402
with mock.patch.object(devices, "list_devices", return_value={"devices": []}):
    r = run("photo", {})
ok("photo no-phone honest", r["ok"] and r["data"].get("degraded") is True
   and "Pair one" in r["markdown"])
fake = {"devices": [{"id": "ph1", "name": "Pixel", "capabilities": ["request_camera"]}]}
with mock.patch.object(devices, "list_devices", return_value=fake), \
     mock.patch.object(devices, "send_action",
                       return_value={"ok": True, "actionId": "a1"}) as sa:
    r = run("photo", {})
ok("photo triggers camera", r["ok"] and sa.called and "Pixel" in r["markdown"], str(r))
with mock.patch.object(devices, "list_devices", return_value=fake), \
     mock.patch.object(devices, "send_action",
                       return_value={"ok": False, "offline": True, "message": "Pixel is offline"}):
    r = run("photo", {})
ok("photo offline honest", r["ok"] is False and "offline" in r["message"].lower())

r = run("app_list", {})
ok("app_list", r["ok"] and "markdown" in r, str(r)[:160])

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
