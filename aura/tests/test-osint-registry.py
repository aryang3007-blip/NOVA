#!/usr/bin/env python3
"""
AURA :: OSINT registry tests (D7 section 5).
============================================
Schema validation fails fast with names; a source added via CONFIG ONLY
flows through planner → fetcher → normalize with zero code changes;
active probes ship disabled AND need attestation even when force-enabled;
orchestrator/planner/fetcher reference no source-specific ids.

    python3 tests/test-osint-registry.py
"""
import copy
import json
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="aura-osint-reg-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "reg.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.osint import registry, planner, fetcher  # noqa: E402
from persistence.repositories import osint_repo  # noqa: E402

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


def write_tmp(entries):
    fd, path = tempfile.mkstemp(prefix="osint-reg-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(entries, f)
    return path


BASE = {"id": "x_probe", "name": "X", "classes": ["entity_infra"], "kind": "api",
        "contact": "none", "endpoint": "https://example.com/?q={target}",
        "auth": "none", "rate_limit": "1/s", "concurrency": 1,
        "cost_per_call": 0.0, "ttl_cache_days": 1,
        "allowed_targets": ["domain"], "legal_notes": "test"}

sec("SCHEMA validation fails fast, names the entry")
for mutate, why in (
        (lambda e: e.pop("contact"), "missing contact"),
        (lambda e: e.update(kind="telepathy"), "bad kind"),
        (lambda e: e.update(endpoint=""), "api without endpoint"),
        (lambda e: e.update(auth="api_key"), "auth without vault_key"),
        (lambda e: e.update(classes=["doxxing"]), "bad class"),
        (lambda e: e.update(id="UPPER Bad"), "bad id")):
    e = dict(BASE)
    mutate(e)
    try:
        registry.load(write_tmp([e]))
        ok("rejected: %s" % why, False)
    except registry.RegistryError as ex:
        ok("rejected: %s" % why, "x_probe" in str(ex) or "entry #0" in str(ex),
           str(ex)[:100])
try:
    registry.load(write_tmp([dict(BASE), dict(BASE)]))
    ok("duplicate id rejected", False)
except registry.RegistryError as ex:
    ok("duplicate id rejected", "duplicate" in str(ex), str(ex)[:80])
real = registry.load()
ok("shipped registry loads: 29 entries", len(real) == 29, "n=%d" % len(real))

sec("ACTIVE probes ship disabled + need attestation even when force-enabled")
ok("port_scan ships enabled:false", real["port_scan"]["enabled"] is False)
ok("dir_enum ships enabled:false", real["dir_enum"]["enabled"] is False)
osint_repo.set_enabled("port_scan", True)  # force-enable at runtime…
plan = planner.build("entity_infra", "ip", "93.184.216.34", "scan",
                     ["port_scan"], None, None, False)
skipped = [s for s in plan["skipped"] if s["id"] == "port_scan"]
ok("…yet planner skips without attestation",
   not [e for e in plan["included"] if e["id"] == "port_scan"]
   and skipped and skipped[0]["reason"] == "needs-attestation", str(plan["skipped"])[:140])
plan2 = planner.build("entity_infra", "ip", "93.184.216.34", "scan",
                      ["port_scan"], None, None, True)
ok("…and includes WITH attestation",
   any(e["id"] == "port_scan" for e in plan2["included"]))
osint_repo.set_enabled("port_scan", False)

sec("CONFIG-ONLY source flows end-to-end (zero code changes)")
fake = dict(BASE)
fake.update(id="fake_config_only", name="Fake Config Source",
            classes=["entity_infra"], allowed_targets=["domain"])
patched = dict(real)
patched["fake_config_only"] = dict(registry._DEFAULTS, **fake)
registry._CACHE = patched
try:
    plan = planner.build("entity_infra", "domain", "example.com", "scan",
                         ["fake_config_only"], None, None, False)
    inc = [e for e in plan["included"] if e["id"] == "fake_config_only"]
    ok("planner includes config-only source", len(inc) == 1,
       str(plan["skipped"])[:120])
    fetcher.TRANSPORT_FN = lambda s, t, tt, c: {
        "status": 200, "url": "stub", "content_type": "application/json",
        "data": {"signal": "fake-ok", "count": 3}}
    r = fetcher.fetch_one(inc[0], "example.com", "domain",
                          {"run_id": "t", "depth": "scan"})
    evs = (r.get("result") or {}).get("evidences") or []
    ok("fetcher + generic extractor emit evidence",
       r.get("ok") and len(evs) >= 1 and evs[0]["source"] == "fake_config_only",
       str(r)[:140])
finally:
    fetcher.TRANSPORT_FN = None
    registry._CACHE = None

sec("ORCHESTRATOR has zero source-specific knowledge")
import pathlib  # noqa: E402
root = pathlib.Path(__file__).resolve().parent.parent / "server" / "osint"
ids = list(registry.load().keys())
for mod in ("orchestrator.py", "planner.py", "fetcher.py"):
    text = (root / mod).read_text(encoding="utf-8")
    leaked = [i for i in ids if ("'%s'" % i) in text or ('"%s"' % i) in text]
    ok("%s references no source id" % mod, not leaked, str(leaked[:3]))
    if mod in ("orchestrator.py", "planner.py"):
        ok("%s does not touch transports" % mod, "transports" not in text)

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
