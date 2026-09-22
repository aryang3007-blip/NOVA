#!/usr/bin/env python3
"""
AURA :: OSINT LIVE tests (D7 section 8, opt-in).
=================================================
Real rdap / doh / crtsh / bgpview against example.com + 93.184.216.34.
Asserts SHAPES, never values (registration data changes). Skipped unless
AURA_OSINT_LIVE=1. Failures here never block merges.

    AURA_OSINT_LIVE=1 python3 tests/test-osint-live.py
"""
import os
import sys
import tempfile

if os.environ.get("AURA_OSINT_LIVE") != "1":
    print("SKIP: set AURA_OSINT_LIVE=1 to run live source tests.")
    sys.exit(0)

_TMP = tempfile.mkdtemp(prefix="aura-osint-live-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "live.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.osint import registry, transports  # noqa: E402

P = F = 0


def ok(name, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print("  \x1b[32m✓\x1b[0m " + name)
    else:
        F += 1
        print("  \x1b[31m✗\x1b[0m " + name + ("  \x1b[90m%s\x1b[0m" % detail if detail else ""))


CTX = {"run_id": "live", "depth": "scan"}
REG = registry.load()

for sid, target, ttype, keys in (
        ("rdap", "example.com", "domain", ("handle",)),
        ("doh_cloudflare", "example.com", "domain", ("A",)),
        ("crtsh", "example.com", "domain", ()),
        ("bgpview", "93.184.216.34", "ip", ("data",))):
    try:
        out = transports.dispatch(REG[sid], target, ttype, CTX)
        data = out.get("data")
        shape_ok = isinstance(data, (dict, list)) and all(
            (k in data) if isinstance(data, dict) else True for k in keys)
        if sid == "crtsh":
            shape_ok = isinstance(data, list)
        ok("LIVE %s shape" % sid, out.get("status") == 200 and shape_ok,
           str(out.get("url"))[:80])
    except Exception as e:
        ok("LIVE %s shape" % sid, False, "%s: %s" % (type(e).__name__, e))

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
