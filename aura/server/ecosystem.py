"""
AURA :: Ecosystem  (devices beyond the phone)
=============================================
`/device` started life as a phone companion page. This module makes it what the
user asked for: an ECOSYSTEM — cars, speakers, TVs, watches, vehicles, sensors
and other machines that AURA can address as first-class members of one system.

DESIGN POSITION: AN HONEST DEVICE MODEL
---------------------------------------
The temptation is to promise integrations ("connect your Tesla!") that consist
of a stub returning `ok: true`. That is worse than useless: the user believes
something happened, and nothing did.

So this module does not implement manufacturer APIs. It implements the
TRANSPORT AND THE CONTRACT that any of them reduce to:

  A member has a KIND, a set of CAPABILITIES, an address and a health state.
  A command is a capability + payload. Delivery is attempted through a driver.
  A driver that is not configured reports `configured: false` and the command
  fails with a reason. Nothing is ever reported as delivered without a driver
  actually accepting it.

Two drivers ship:

  http     Any device reachable over HTTP that accepts POST {command, params}.
           This is genuinely universal: a Raspberry Pi speaker, an ESP32 in a
           car, Home Assistant, a Node-RED flow — anything with a webhook. It
           WORKS today with no dependencies.
  companion A paired phone/desktop from the existing pairing registry. Also
           works today.

KINDS are a closed, extensible list. Capabilities are what matter; the kind is
presentation plus a sensible default capability set.

WHY THIS IS THE RIGHT SHAPE
---------------------------
A car and a speaker have nothing in common except that they both receive
commands over a network and report whether they are alive. Modelling that —
instead of modelling seventeen manufacturer SDKs — is what makes the ecosystem
real rather than aspirational.
"""

from __future__ import annotations

import json
import time
import threading
import urllib.request
import urllib.parse

MAX_MEMBERS = 64
HEARTBEAT_STALE = 180          # seconds before a member is shown as offline
_SEND_TIMEOUT = 12

_lock = threading.RLock()
_members: dict[str, dict] = {}
_events: list[dict] = []
_MAX_EVENTS = 300


def _now() -> float:
    return time.time()


def _log(what: str, **extra) -> None:
    # Parameter is `what`, not `kind`: callers legitimately pass kind= as a
    # FIELD, and a positional/keyword collision there is a TypeError.
    _events.append({"kind": what, "at": _now(), **extra})
    if len(_events) > _MAX_EVENTS:
        del _events[: len(_events) - _MAX_EVENTS]


# ── kinds: presentation + a sane default capability set ──────────────────
# These are DEFAULTS only. A member's real capabilities are whatever it
# reports or whatever the user sets; the kind never overrides that.
KINDS = {
    "phone": {
        "label": "Phone", "icon": "📱",
        "caps": ["notify", "open_url", "ring", "vibrate", "camera", "microphone", "status"],
    },
    "desktop": {
        "label": "Computer", "icon": "🖥",
        "caps": ["notify", "open_url", "status", "screen_share"],
    },
    "speaker": {
        "label": "Speaker", "icon": "🔊",
        "caps": ["speak", "volume", "play_media", "stop", "status"],
    },
    "car": {
        "label": "Car", "icon": "🚗",
        "caps": ["status", "locate", "lock", "unlock", "climate", "charge_state", "honk"],
    },
    "tv": {
        "label": "TV", "icon": "📺",
        "caps": ["play_media", "stop", "volume", "power", "status"],
    },
    "watch": {
        "label": "Watch", "icon": "⌚",
        "caps": ["notify", "vibrate", "status", "heart_rate"],
    },
    "tablet": {
        "label": "Tablet", "icon": "📟",
        "caps": ["notify", "open_url", "camera", "microphone", "status"],
    },
    "sensor": {
        "label": "Sensor", "icon": "🌡",
        "caps": ["status", "read"],
    },
    "hub": {
        "label": "Hub", "icon": "🧩",
        "caps": ["status", "relay"],
    },
    "other": {
        "label": "Other", "icon": "◈",
        "caps": ["status"],
    },
}

DRIVERS = {
    "http": {
        "label": "HTTP webhook",
        "configured": True,
        "note": "POSTs {command, params} to the member's address. Works with any "
                "device that speaks HTTP.",
    },
    "companion": {
        "label": "Paired companion",
        "configured": True,
        "note": "A phone or computer paired through Settings → Devices.",
    },
    "manual": {
        "label": "Manual / not wired",
        "configured": True,
        "note": "Registered so it appears in the ecosystem, but it cannot receive "
                "commands. Commands fail honestly.",
    },
}


def _clean_id(raw: str) -> str:
    # Spaces become hyphens so "Living Room" and its id "living-room" agree —
    # a user who types the id from the UI should not have to guess that the
    # space was silently dropped.
    s = str(raw or "").strip().lower().replace(" ", "-")
    s = "".join(c for c in s if c.isalnum() or c in ("-", "_"))
    s = "-".join(p for p in s.split("-") if p)
    return s[:48]


def register(info: dict) -> dict:
    """Add or update an ecosystem member."""
    with _lock:
        name = str(info.get("name") or "").strip()
        if not name:
            return {"ok": False, "message": "A member needs a name."}
        if len(name) > 60:
            return {"ok": False, "message": "That name is too long (60 characters max)."}
        mid = _clean_id(info.get("id") or name)
        if not mid:
            return {"ok": False, "message": "That name cannot form an id."}
        if mid not in _members and len(_members) >= MAX_MEMBERS:
            return {"ok": False, "message": f"Ecosystem is full ({MAX_MEMBERS} members)."}
        # Adding a member whose id already exists used to silently overwrite
        # the old one, which is how you lose a device's settings by typo.
        # Re-registering is legitimate, so require it to be said out loud.
        if mid in _members and not info.get("update"):
            return {"ok": False,
                    "message": f"There is already a member called {mid!r}. "
                               f"Pass update:true to change it, or rename this one."}

        kind = str(info.get("kind") or "other").lower()
        # Refuse, do not degrade. Silently registering a "spaceship" as "other"
        # gives the user a member that looks fine and behaves as nothing.
        if kind not in KINDS:
            return {"ok": False,
                    "message": f"Unknown kind {kind!r}. Known kinds: "
                               + ", ".join(sorted(KINDS)) + "."}
        driver = str(info.get("driver") or "manual").lower()
        if driver not in DRIVERS:
            driver = "manual"

        caps = info.get("capabilities")
        if not isinstance(caps, list) or not caps:
            caps = list(KINDS[kind]["caps"])
        caps = [str(c) for c in caps][:24]

        prev = _members.get(mid, {})
        m = {
            "id": mid,
            "name": name[:60],
            "kind": kind,
            "driver": driver,
            "capabilities": caps,
            "address": str(info.get("address") or "")[:400],
            "room": str(info.get("room") or "")[:40],
            "notes": str(info.get("notes") or "")[:400],
            "registeredAt": prev.get("registeredAt", _now()),
            "lastSeen": prev.get("lastSeen", 0),
            "state": prev.get("state", "unknown"),
            "lastError": prev.get("lastError", ""),
            "commandsSent": prev.get("commandsSent", 0),
        }
        _members[mid] = m
        _log("ecosystem.register", id=mid, kind=kind, driver=driver)
        return {"ok": True, "member": dict(m)}


def unregister(mid: str) -> dict:
    with _lock:
        if mid not in _members:
            return {"ok": False, "message": "No such member."}
        _members.pop(mid)
        _log("ecosystem.unregister", id=mid)
        return {"ok": True}


def get(mid: str) -> dict | None:
    with _lock:
        return _members.get(mid)


def _health(m: dict) -> str:
    seen = m.get("lastSeen") or 0
    if not seen:
        return "unknown"
    if _now() - seen > HEARTBEAT_STALE:
        return "offline"
    return "online"


def list_members() -> dict:
    with _lock:
        out = []
        for m in _members.values():
            item = dict(m)
            item["health"] = _health(m)
            k = KINDS.get(m.get("kind") or "", KINDS["other"])
            item["kindLabel"] = k["label"]
            item["icon"] = k["icon"]
            # .get() throughout: a record restored from an older file, or a
            # hand-edited one, must not take the whole summary down.
            item["driverConfigured"] = DRIVERS.get(
                m.get("driver") or "manual", DRIVERS["manual"])["configured"]
            out.append(item)
        out.sort(key=lambda x: (x.get("kind") or "", x.get("name") or ""))
        return {
            "ok": True,
            "members": out,
            "count": len(out),
            "kinds": KINDS,
            "drivers": DRIVERS,
            "online": sum(1 for x in out if x["health"] == "online"),
        }


def heartbeat(mid: str, info: dict | None = None) -> dict:
    with _lock:
        m = _members.get(mid)
        if not m:
            return {"ok": False, "message": "No such member."}
        m["lastSeen"] = _now()
        m["state"] = "online"
        m["lastError"] = ""
        if isinstance(info, dict):
            if isinstance(info.get("capabilities"), list):
                m["capabilities"] = [str(c) for c in info["capabilities"]][:24]
            if info.get("battery") is not None:
                m["battery"] = info.get("battery")
            if info.get("state"):
                m["state"] = str(info["state"])[:40]
        return {"ok": True, "member": dict(m)}


# ── command delivery ─────────────────────────────────────────────────────
def _send_http(m: dict, command: str, params: dict) -> dict:
    addr = (m.get("address") or "").strip()
    if not addr:
        return {"ok": False, "message": "This member has no address to send to."}
    try:
        u = urllib.parse.urlsplit(addr)
    except Exception:
        return {"ok": False, "message": "That address is not a valid URL."}
    if u.scheme.lower() not in ("http", "https"):
        return {"ok": False, "message": "Only http and https addresses may be used."}

    payload = json.dumps({
        "command": command,
        "params": params or {},
        "from": "nova/aura",
        "at": _now(),
    }).encode("utf-8")
    req = urllib.request.Request(addr, data=payload, method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": "NOVA-AURA/1.0 (ecosystem)",
    })
    try:
        with urllib.request.urlopen(req, timeout=_SEND_TIMEOUT) as r:
            body = r.read(4000).decode("utf-8", "replace")
            return {"ok": 200 <= r.status < 300, "status": r.status,
                    "response": body[:1000]}
    except urllib.error.HTTPError as e:
        # The device usually explains itself in the body ("device busy"). That
        # explanation is far more useful than the status code alone.
        try:
            why = e.read(2000).decode("utf-8", "replace").strip()
        except Exception:
            why = ""
        msg = f"Device replied {e.code}."
        if why:
            msg += f" It said: {why[:400]}"
        return {"ok": False, "status": e.code, "message": msg, "response": why[:1000]}
    except Exception as e:
        return {"ok": False, "message": f"Could not reach {u.hostname}: {e}"}


def dispatch(mid: str, command: str, params: dict | None = None) -> dict:
    """
    Send `command` to a member. Never reports success it did not observe.
    """
    with _lock:
        m = _members.get(mid)
        if not m:
            return {"ok": False, "message": "No such member."}
        # A record restored from an older file may predate the driver field.
        # Treat a missing driver as "manual" -- the honest state -- rather than
        # raising a KeyError out of an HTTP handler.
        driver = m.get("driver") or "manual"
        if not command:
            return {"ok": False, "message": "No command given."}
        if command not in (m.get("capabilities") or []):
            return {"ok": False,
                    "message": f"“{m['name']}” does not declare the “{command}” "
                               f"capability. It has: {', '.join(m.get('capabilities') or []) or 'none'}."}
        m["commandsSent"] = int(m.get("commandsSent") or 0) + 1

    if driver == "manual":
        with _lock:
            m["lastError"] = "no driver"
        return {"ok": False, "message":
                f"“{m['name']}” is registered for visibility only — it has no "
                f"driver, so nothing was sent. Give it an HTTP address to make it real."}

    if driver == "http":
        res = _send_http(m, command, params or {})
    elif driver == "companion":
        try:
            from server import devices as _devices
            res = _devices.send_action(mid, command, params or {})
        except Exception as e:
            res = {"ok": False, "message": f"Companion transport unavailable: {e}"}
    else:
        res = {"ok": False, "message": f"Unknown driver {driver!r}."}

    with _lock:
        m = _members.get(mid)
        if m is not None:
            if res.get("ok"):
                m["lastSeen"] = _now()
                m["state"] = "online"
                m["lastError"] = ""
            else:
                m["lastError"] = str(res.get("message") or "failed")[:200]
    _log("ecosystem.dispatch", id=mid, command=command, ok=bool(res.get("ok")))
    return {**res, "member": mid, "command": command}


def broadcasts() -> list[dict]:
    """Groups a user can address in one command (e.g. all speakers)."""
    with _lock:
        by_kind: dict[str, list[str]] = {}
        for m in _members.values():
            # An unrecognised kind still forms a group, labelled safely, so a
            # stale record is visible rather than silently dropped.
            by_kind.setdefault(m.get("kind") or "other", []).append(m["id"])
        return [{"kind": k,
                 "label": KINDS.get(k, KINDS["other"])["label"],
                 "icon": KINDS.get(k, KINDS["other"])["icon"],
                 "members": v} for k, v in sorted(by_kind.items())]


def dispatch_group(kind: str, command: str, params: dict | None = None) -> dict:
    """Send to every member of a kind. Reports per-member outcomes honestly."""
    with _lock:
        ids = [m["id"] for m in _members.values() if m["kind"] == kind]
    if not ids:
        return {"ok": False, "message": f"No “{kind}” members in the ecosystem."}
    results = [dispatch(i, command, params) for i in ids]
    ok = [r for r in results if r.get("ok")]
    return {"ok": bool(ok), "sent": len(ok), "failed": len(results) - len(ok),
            "results": results}


def recent(limit: int = 40) -> list[dict]:
    return list(reversed(_events[-limit:]))


def summary() -> dict:
    data = list_members()
    data["events"] = recent(15)
    data["groups"] = broadcasts()
    return data
