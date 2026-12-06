#!/usr/bin/env python3
"""
AURA :: host / voice / database security regression
===================================================
Adapted for this tree from the upstream stabilization work, which assumed the
old `aura/serve.py` layout. This version boots the real `server/serve.py`
against a TEMPORARY database (AURA_DB_PATH), so it never touches ~/.aura.

What it proves:
  1. /api/token, /api/db/token, /api/voice/token answer ONLY on loopback and
     only with a loopback Host header (DNS-rebinding defence).
  2. /api/db/* (including the vault) refuses requests without the host token,
     on GET, POST and DELETE.
  3. /api/voice/wake and /api/voice/events refuse requests without the voice
     token — and the host token is NOT accepted as a voice token.
  4. The legitimate loopback paths still work: token -> db read/write,
     voice token -> wake POST -> events poll.
  5. /api/health returns 200 (it used to die on devices.PAIRED).

Run:  python3 tests/test-host-voice-security.py
Skip: set AURA_SKIP_HTTP=1
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = 0
FAIL = 0
FAILURES = []


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  \u2713 {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  \u2717 {name}  {detail}")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def req(url, method="GET", body=None, headers=None, timeout=8):
    """Return (status, parsed-or-raw body). Never raises on HTTP errors."""
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Content-Type": "application/json"} if body is not None else {}
    hdrs.update(headers or {})
    r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:  # connection refused, timeout, ...
        return None, str(e).encode()


def j(raw):
    try:
        return json.loads(raw.decode() or "{}")
    except Exception:
        return {}


def main():
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    tmpdir = tempfile.mkdtemp(prefix="aura_sec_")
    env = dict(os.environ)
    env["AURA_DB_PATH"] = os.path.join(tmpdir, "aura.db")
    env["PYTHONUNBUFFERED"] = "1"

    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT, "serve.py"), str(port), "--allow-actions"],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        # wait for the port
        up = False
        for _ in range(60):
            if proc.poll() is not None:
                break
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    up = True
                    break
            except OSError:
                time.sleep(0.25)
        check("server booted on an isolated database", up)
        if not up:
            out = proc.stdout.read() if proc.stdout else ""
            print(out[-1500:])
            return 1

        print("\n\u25b8 TOKENS ARE LOOPBACK-ONLY")
        for ep in ("/api/token", "/api/db/token", "/api/voice/token"):
            st, _ = req(base + ep)
            check(f"{ep} issues on loopback", st == 200, f"got {st}")
            st, _ = req(base + ep, headers={"Host": "attacker.example"})
            check(f"{ep} refuses a non-loopback Host (rebinding)", st == 403, f"got {st}")

        st, raw = req(base + "/api/db/token")
        db_token = j(raw).get("token") or ""
        st, raw = req(base + "/api/voice/token")
        voice_token = j(raw).get("token") or ""
        check("db token is a non-empty secret", len(db_token) >= 20, f"len={len(db_token)}")
        check("voice token is a non-empty secret", len(voice_token) >= 20, f"len={len(voice_token)}")
        check("voice token differs from the host token", voice_token != db_token)

        print("\n\u25b8 DATABASE REQUIRES THE HOST TOKEN (GET/POST/DELETE)")
        for ep in ("/api/db/vault", "/api/db/settings", "/api/db/schema",
                   "/api/db/osint/runs", "/api/db/memory/episodes"):
            st, _ = req(base + ep)
            check(f"GET {ep} without a token -> 401", st == 401, f"got {st}")
        st, _ = req(base + "/api/db/settings", method="POST",
                    body={"key": "sec.test", "value": "x"})
        check("POST /api/db/settings without a token -> 401", st == 401, f"got {st}")
        st, _ = req(base + "/api/db/memory/conversation", method="DELETE")
        check("DELETE /api/db/memory/conversation without a token -> 401", st == 401, f"got {st}")

        auth = {"X-AURA-Token": db_token}
        print("\n\u25b8 ... AND WORKS WITH IT (no false lockout)")
        for ep in ("/api/db/vault", "/api/db/settings", "/api/db/schema",
                   "/api/db/osint/runs", "/api/db/osint/sources"):
            st, _ = req(base + ep, headers=auth)
            check(f"GET {ep} with the token -> 200", st == 200, f"got {st}")
        st, raw = req(base + "/api/db/settings", method="POST",
                      body={"key": "sec.test", "value": "roundtrip"}, headers=auth)
        check("POST /api/db/settings with the token -> 200", st == 200, f"got {st}")
        st, raw = req(base + "/api/db/settings", headers=auth)
        check("the write actually persisted", j(raw).get("settings", {}).get("sec.test") == "roundtrip")

        print("\n\u25b8 VOICE EVENTS REQUIRE THE VOICE TOKEN")
        st, _ = req(base + "/api/voice/wake", method="POST", body={"phrase": "Hey Nova"})
        check("POST /api/voice/wake without a token -> 401", st == 401, f"got {st}")
        st, _ = req(base + "/api/voice/events")
        check("GET /api/voice/events without a token -> 401", st == 401, f"got {st}")
        st, _ = req(base + "/api/voice/wake", method="POST", body={"phrase": "x"},
                    headers={"X-AURA-Token": db_token})
        check("the host token is NOT accepted for voice -> 401", st == 401, f"got {st}")
        st, _ = req(base + "/api/voice/wake", method="POST", body={"phrase": "x"},
                    headers={"X-AURA-Voice-Token": "wrong"})
        check("a wrong voice token -> 401", st == 401, f"got {st}")

        print("\n\u25b8 ... AND THE WAKE PIPELINE STILL WORKS")
        vt = {"X-AURA-Voice-Token": voice_token}
        st, raw = req(base + "/api/voice/wake", method="POST",
                      body={"phrase": "Hey Nova", "score": 0.93}, headers=vt)
        check("wake event accepted with the voice token", st == 200 and j(raw).get("ok") is True,
              f"got {st} {raw[:120]}")
        st, raw = req(base + "/api/voice/events", headers=vt, timeout=12)
        ev = j(raw).get("event") or {}
        check("the event is delivered to a polling client",
              ev.get("type") == "wake_detected" and ev.get("phrase") == "Hey Nova", str(ev)[:140])
        st, _ = req(base + "/api/voice/wake", method="POST",
                    body={"phrase": "x", "score": "not-a-number"}, headers=vt)
        check("a non-numeric score is a 400, not a dropped connection", st == 400, f"got {st}")

        print("\n\u25b8 /api/health NO LONGER CRASHES")
        st, raw = req(base + "/api/health")
        body = j(raw)
        check("/api/health -> 200", st == 200, f"got {st}")
        check("/api/health reports devices.pairedCount",
              isinstance(body.get("services", {}).get("devices", {}).get("pairedCount"), int),
              str(raw[:200]))

        print("\n\u25b8 PHONE PAIRING IS UNAFFECTED")
        st, _ = req(base + "/api/device/pair", method="POST", body={"code": "000000"})
        check("pairing stays reachable without a host token", st in (403, 400), f"got {st}")

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    print("\n" + "-" * 52)
    print(f"  PASS {PASS}   FAIL {FAIL}")
    if FAILURES:
        for f in FAILURES:
            print(f"  FAILED: {f}")
        return 1
    print("  HOST / VOICE / DATABASE SECURITY: PASSED")
    return 0


if __name__ == "__main__":
    if os.environ.get("AURA_SKIP_HTTP") == "1":
        print("SKIP: AURA_SKIP_HTTP=1")
        sys.exit(0)
    sys.exit(main())
