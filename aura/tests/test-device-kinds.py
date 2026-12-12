#!/usr/bin/env python3
"""
tests/test-device-kinds.py -- the device-kind ceiling, server vs client.

A companion page that offers a capability the server will trim looks broken to
the user ("I turned on camera and nothing happened"). The two tables must agree
on the *ceiling*, so this suite parses js/phone.js and compares it against
KNOWN_PLATFORMS in server/devices.py. It also proves the server is authoritative
by pairing a device that asks for more than its platform allows.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def ok(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  \033[32mPASS\033[0m {name}")
    else:
        FAIL += 1
        print(f"  \033[31mFAIL\033[0m {name}" + (f"  [{detail}]" if detail else ""))


def section(t):
    print(f"\n\033[36m-- {t}\033[0m")


from server import devices as D  # noqa: E402

JS = open(os.path.join(ROOT, "js", "phone.js"), encoding="utf8").read()
BLOCK = JS[JS.index("const PLATFORMS"):JS.index("\n};", JS.index("const PLATFORMS"))]

# platform id -> set of capabilities the page says are possible
js_caps: dict[str, set] = {}
for pid in re.findall(r"^\s{2}(\w+):\s*\{", BLOCK, re.M):
    start = BLOCK.index(f"  {pid}:")
    body = BLOCK[start:start + 900]
    m = re.search(r"possible:\s*\[(.*?)\]", body, re.S)
    caps = set(re.findall(r"'(\w+)'", m.group(1))) if m else set()
    js_caps[pid] = caps

section("the catalogue covers the ecosystems people actually have")
kinds = {v["kind"] for v in D.KNOWN_PLATFORMS.values()}
for k in ("phone", "desktop", "tv", "speaker", "car", "watch", "sensor", "hub"):
    ok(f"kind '{k}' exists", k in kinds)
ok("more than phone and desktop", len(kinds) >= 8, f"{sorted(kinds)}")
ok("every platform has a label",
   all(v.get("label") for v in D.KNOWN_PLATFORMS.values()))
ok("every platform has a kind",
   all(v.get("kind") for v in D.KNOWN_PLATFORMS.values()))
ok("every platform has a capability set",
   all(isinstance(v.get("caps"), set) for v in D.KNOWN_PLATFORMS.values()))

section("the client table matches the server table")
ok("every server platform is offered in the UI",
   not (set(D.KNOWN_PLATFORMS) - set(js_caps)),
   f"missing from UI: {sorted(set(D.KNOWN_PLATFORMS) - set(js_caps))}")
ok("the UI offers nothing the server rejects",
   not (set(js_caps) - set(D.KNOWN_PLATFORMS)),
   f"UI-only: {sorted(set(js_caps) - set(D.KNOWN_PLATFORMS))}")

mismatched = []
for pid, prof in D.KNOWN_PLATFORMS.items():
    if pid in js_caps and js_caps[pid] != prof["caps"]:
        mismatched.append(f"{pid}: ui={sorted(js_caps[pid])} srv={sorted(prof['caps'])}")
ok("no platform disagrees about its capabilities", not mismatched,
   "; ".join(mismatched)[:160])

section("capability ceilings are sane per kind")
ok("a speaker cannot open a URL",
   "open_url" not in D.KNOWN_PLATFORMS["sonos"]["caps"])
ok("a speaker cannot show a notification",
   "show_notification" not in D.KNOWN_PLATFORMS["sonos"]["caps"])
ok("a sensor only reports status",
   D.KNOWN_PLATFORMS["mqtt"]["caps"] == {"device_status"})
ok("a TV can open a URL", "open_url" in D.KNOWN_PLATFORMS["androidtv"]["caps"])
ok("a watch can vibrate", "vibrate" in D.KNOWN_PLATFORMS["wearos"]["caps"])
ok("a desktop cannot vibrate", "vibrate" not in D.KNOWN_PLATFORMS["windows"]["caps"])
ok("only devices with a camera claim camera",
   all("request_camera" not in v["caps"]
       for k, v in D.KNOWN_PLATFORMS.items()
       if v["kind"] not in ("phone", "desktop")))

section("the server trims an over-eager pairing")
D._devices.clear()
D.start_pairing(8080)
r = D.pair(D._pairing["code"], "Kitchen", "sonos",
           ["open_url", "show_notification", "device_status"])
ok("pairing a speaker succeeds", r.get("ok") is True)
dev = r.get("device", {})
ok("the kind is recorded as speaker", dev.get("kind") == "speaker")
ok("open_url was trimmed", "open_url" not in (dev.get("capabilities") or []))
ok("device_status survived", "device_status" in (dev.get("capabilities") or []))
ok("the label is human-readable", dev.get("platformLabel") == "Sonos")

D.start_pairing(8080)
r = D.pair(D._pairing["code"], "UFO", "spaceship")
ok("an unknown platform is refused", r.get("ok") is False)
ok("the refusal lists what is supported",
   "sonos" in str(r.get("message", "")) or "android" in str(r.get("message", "")))

section("an action outside the ceiling is refused, not silently dropped")
D._devices.clear()
D.start_pairing(8080)
r = D.pair(D._pairing["code"], "Hallway", "mqtt", ["open_url"])
did = r.get("device", {}).get("id")
sent = D.send_action(did, "open_url", {"url": "https://example.com"})
ok("sending an unsupported action fails", sent.get("ok") is False)
ok("it says why", bool(sent.get("message")))

D._devices.clear()
print(f"\n\033[1mPASS {PASS}  FAIL {FAIL}\033[0m")
sys.exit(1 if FAIL else 0)
