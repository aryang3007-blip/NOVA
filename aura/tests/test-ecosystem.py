#!/usr/bin/env python3
"""
tests/test-ecosystem.py -- server/ecosystem.py.

The failure mode this suite exists to catch is a fake success: telling the user
"spoken on Living Room" when nothing was sent anywhere. Almost every test below
asserts that a command that cannot work reports ok:False with a reason that
names the actual problem.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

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


from server import ecosystem as E  # noqa: E402


def reset():
    E._members.clear()
    E._events.clear()


# ── a real device on a real socket, so the http driver is genuinely exercised
RECEIVED = []
FAIL_MODE = {"on": False}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n).decode()
        RECEIVED.append((self.path, body))
        if FAIL_MODE["on"]:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b'{"ok":false,"why":"device busy"}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true,"played":true}')

    def log_message(self, *a):
        pass


SRV = HTTPServer(("127.0.0.1", 0), Handler)
PORT = SRV.server_address[1]
threading.Thread(target=SRV.serve_forever, daemon=True).start()
DEV = f"http://127.0.0.1:{PORT}/hook"

# ══════════════════════════════════════════════════════════════
section("the kind catalogue")
# ══════════════════════════════════════════════════════════════
ok("kinds exist", isinstance(E.KINDS, dict) and len(E.KINDS) >= 8)
for k in ("phone", "desktop", "speaker", "car", "tv", "watch", "sensor", "hub"):
    ok(f"kind '{k}' is known", k in E.KINDS)
ok("every kind has a label", all(v.get("label") for v in E.KINDS.values()))
ok("every kind has an icon", all(v.get("icon") for v in E.KINDS.values()))
ok("every kind declares capabilities",
   all(isinstance(v.get("caps"), list) for v in E.KINDS.values()))
r = E.register({"name": "X", "kind": "spaceship"})
ok("an unknown kind is refused", r.get("ok") is False)
ok("the refusal lists the known kinds", "speaker" in (r.get("message") or ""))
ok("nothing was registered under a fallback kind", E.get("x") is None)
ok("the drivers list is documented", isinstance(E.DRIVERS, dict))
for d in ("http", "companion", "manual"):
    ok(f"driver '{d}' exists", d in E.DRIVERS)

# ══════════════════════════════════════════════════════════════
section("registration")
# ══════════════════════════════════════════════════════════════
reset()
r = E.register({"name": "Living Room", "kind": "speaker", "room": "lounge"})
ok("register reports ok", r.get("ok") is True)
m = r.get("member", {})
M1 = m.get("id")
ok("id is slugged from the name", M1 == "living-room")
ok("the member reports its kind", m.get("kind") == "speaker")
ok("the room is kept", m.get("room") == "lounge")
ok("default capabilities are applied", "speak" in (m.get("capabilities") or []))
ok("a fresh member reports state unknown", m.get("state") == "unknown")
ok("a fresh member has no lastSeen", not m.get("lastSeen"))

r = E.get(M1)
ok("get finds it by id", (r or {}).get("name") == "Living Room")

ok("a blank name is refused", E.register({"name": "", "kind": "speaker"}).get("ok") is False)
r = E.register({"name": "Living Room", "kind": "speaker"})
ok("a duplicate id is refused", r.get("ok") is False)
ok("the refusal tells you how to update", "update" in (r.get("message") or ""))
ok("an explicit update is allowed",
   E.register({"name": "Living Room", "kind": "speaker", "update": True}).get("ok") is True)
ok("an overlong name is refused, not truncated",
   E.register({"name": "x" * 200, "kind": "speaker"}).get("ok") is False)

# capacity
for i in range(E.MAX_MEMBERS + 5):
    E.register({"name": f"filler {i}", "kind": "sensor"})
ok("the registry is capped", len(E._members) <= E.MAX_MEMBERS)
reset()

# ══════════════════════════════════════════════════════════════
section("honest failure -- this is the point of the module")
# ══════════════════════════════════════════════════════════════
reset()
E.register({"name": "Mute Box", "kind": "speaker", "driver": "manual"})
r = E.dispatch("mute-box", "speak")
ok("manual dispatch is refused", r.get("ok") is False)
msg = (r.get("message") or "").lower()
ok("the refusal explains there is no driver", "no driver" in msg or "visibility only" in msg)
ok("the refusal does not claim delivery",
   "sent" not in msg.replace("nothing was sent", ""))

r = E.dispatch("ghost", "speak")
ok("dispatching to an unknown member is refused", r.get("ok") is False)
ok("the refusal names the member", bool(r.get("message")))

E.register({"name": "Car", "kind": "car"})
r = E.dispatch("car", "speak")
ok("an unclaimed capability is refused", r.get("ok") is False)
ok("the refusal lists the capabilities it does have",
   "locate" in (r.get("message") or "") or "lock" in (r.get("message") or ""))

r = E.dispatch("car", "")
ok("an empty command is refused", r.get("ok") is False)

reset()
E.register({"name": "Nowhere", "kind": "speaker", "driver": "http",
            "address": "http://127.0.0.1:1/none"})
r = E.dispatch("nowhere", "speak")
ok("an unreachable device is refused", r.get("ok") is False)
ok("the refusal says it could not reach it",
   "could not reach" in (r.get("message") or "").lower())
m = E.get("nowhere")
ok("the failure is recorded on the member", bool(m.get("lastError")))

# ══════════════════════════════════════════════════════════════
section("honest success -- a real device actually receives it")
# ══════════════════════════════════════════════════════════════
reset()
RECEIVED.clear()
FAIL_MODE["on"] = False
E.register({"name": "Kitchen Pi", "kind": "speaker", "driver": "http",
            "address": DEV, "capabilities": ["speak", "volume"]})
r = E.dispatch("kitchen-pi", "speak", {"text": "hello"})
ok("dispatch reports ok", r.get("ok") is True)
ok("the device received exactly one POST", len(RECEIVED) == 1)
path, body = RECEIVED[0]
payload = json.loads(body)
ok("the payload carries the command", payload.get("command") == "speak")
ok("the payload carries the params", payload.get("params", {}).get("text") == "hello")
ok("the payload says who sent it", payload.get("from") == "nova/aura")
ok("the payload is timestamped", isinstance(payload.get("at"), (int, float)))
ok("the device response is passed back", r.get("status") == 200)
ok("the response body is surfaced", "played" in str(r.get("response")))
m = E.get("kitchen-pi")
ok("a successful dispatch clears the last error", not m.get("lastError"))
ok("the command counter went up", m.get("commandsSent") == 1)

FAIL_MODE["on"] = True
r = E.dispatch("kitchen-pi", "volume", {"level": 3})
ok("a device that answers 500 is reported as a failure", r.get("ok") is False)
ok("the device's own reason is surfaced",
   "device busy" in str(r.get("message")) or "device busy" in str(r.get("response")))
FAIL_MODE["on"] = False

# ══════════════════════════════════════════════════════════════
section("group dispatch counts what actually happened")
# ══════════════════════════════════════════════════════════════
reset()
RECEIVED.clear()
E.register({"name": "S1", "kind": "speaker", "driver": "http", "address": DEV})
E.register({"name": "S2", "kind": "speaker", "driver": "manual"})
E.register({"name": "S3", "kind": "speaker", "driver": "http", "address": DEV})
r = E.dispatch_group("speaker", "speak", {"text": "all"})
ok("group dispatch reports ok when something landed", r.get("ok") is True)
ok("two of three were sent", r.get("sent") == 2)
ok("one of three failed", r.get("failed") == 1)
ok("exactly two devices received it", len(RECEIVED) == 2)
ok("the failures are itemised", isinstance(r.get("results"), list) and len(r["results"]) == 3)

r = E.dispatch_group("speaker", "nonexistent-cap")
ok("a group command nobody declares fails honestly", r.get("ok") is False)
ok("nothing was sent", r.get("sent") == 0)

r = E.dispatch_group("car", "speak")
ok("an empty group is refused", r.get("ok") is False)

# ══════════════════════════════════════════════════════════════
section("health is derived, never asserted")
# ══════════════════════════════════════════════════════════════
import time
reset()
E.register({"name": "Beacon", "kind": "sensor"})
def health(mid):
    return next((m["health"] for m in E.list_members()["members"] if m["id"] == mid), None)

ok("a new member is unknown", health("beacon") == "unknown")
E.heartbeat("beacon", {})
ok("a heartbeat makes it online", health("beacon") == "online")
ok("the heartbeat stamps a time", isinstance(E.get("beacon").get("lastSeen"), (int, float)))
E._members["beacon"]["lastSeen"] = time.time() - (E.HEARTBEAT_STALE + 60)
ok("an old heartbeat reads as offline", health("beacon") == "offline")
ok("heartbeat for an unknown member is refused",
   E.heartbeat("ghost", {}).get("ok") is False)

# ══════════════════════════════════════════════════════════════
section("summary, groups, events")
# ══════════════════════════════════════════════════════════════
reset()
E.register({"name": "Lamp A", "kind": "sensor"})
E.register({"name": "Lamp B", "kind": "sensor"})
E.register({"name": "Car", "kind": "car"})
s = E.summary()
ok("summary is ok", s.get("ok") is True)
ok("summary counts members", s.get("count") == 3)
ok("summary reports online count", s.get("online") == 0)
ok("summary lists groups with members", any(g["kind"] == "sensor" and len(g["members"]) == 2
                                           for g in s["groups"]))
ok("summary carries the kind catalogue", isinstance(s.get("kinds"), dict))
ok("summary carries the event log", isinstance(s.get("events"), list))
ok("events were recorded", len(s.get("events", [])) > 0)

EV = E.recent(5)
ok("recent() is newest-first", len(EV) <= 5)
if len(EV) >= 2:
    ok("recent() is ordered", EV[0].get("at") >= EV[-1].get("at"))

# ══════════════════════════════════════════════════════════════
section("unregister")
# ══════════════════════════════════════════════════════════════
r = E.unregister("lamp-a")
ok("unregister reports ok", r.get("ok") is True)
ok("unregister removes it", E.get("lamp-a") is None)
ok("unregistering something unknown is refused", E.unregister("ghost").get("ok") is False)
ok("the others survive", E.get("lamp-b") is not None)

# ══════════════════════════════════════════════════════════════
section("a broken device record never crashes the summary")
# ══════════════════════════════════════════════════════════════
reset()
E.register({"name": "Fine", "kind": "sensor"})
E._members["corrupt"] = {"id": "corrupt", "name": "Corrupt", "kind": "nonsense"}
try:
    s = E.summary()
    ok("summary survives a corrupt record", s.get("ok") is True)
    ok("the corrupt record is still listed, labelled from a safe default",
       any(m["id"] == "corrupt" and m["kindLabel"] for m in s["members"]))
except Exception as e:
    ok("summary survives a corrupt record", False, f"{type(e).__name__}: {e}")
try:
    r = E.dispatch("corrupt", "status")
    ok("a corrupt record cannot be dispatched", r.get("ok") is False)
    ok("and it says why rather than raising", bool(r.get("message")))
except Exception as e:
    ok("a corrupt record cannot be dispatched", False, f"{type(e).__name__}: {e}")

SRV.shutdown()
reset()
print(f"\n\033[1mPASS {PASS}  FAIL {FAIL}\033[0m")
sys.exit(1 if FAIL else 0)
