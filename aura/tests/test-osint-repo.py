#!/usr/bin/env python3
"""
AURA :: OSINT repository tests (D7 section 6).
==============================================
Invariants I-1..I-4, retention purge, delete semantics, cache expiry,
breaker/quota transitions, and the no-raw-SQL-outside-repo grep.

    python3 tests/test-osint-repo.py
"""
import os
import re
import sys
import tempfile
import time

_TMP = tempfile.mkdtemp(prefix="aura-osint-repo-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "repo.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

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


def mk_run(rid="r1", retention=None):
    osint_repo.create_run(rid, "entity_infra", "example.com", "domain", "scan",
                          {"runId": rid}, retention or int(time.time()) + 99999,
                          int(time.time()))


sec("INVARIANTS I-1..I-3 enforced at insert")
mk_run()
try:
    osint_repo.add_finding("f_bad", "r1", "probable", "t", "d", [], [], int(time.time()))
    ok("I-1 finding with zero evidence rejected", False)
except ValueError as e:
    ok("I-1 finding with zero evidence rejected", "I-1" in str(e))
try:
    osint_repo.add_link("r1", "a", "b", "rel", 0.5, "")
    ok("I-2 link without evidence rejected", False)
except ValueError as e:
    ok("I-2 link without evidence rejected", "I-2" in str(e))
try:
    osint_repo.add_evidence("ev_bad", "r1", "x", int(time.time()), "r", "v",
                            "e1", 1.5, [])
    ok("I-3 confidence 1.5 rejected", False)
except ValueError as e:
    ok("I-3 confidence 1.5 rejected", "I-3" in str(e))
osint_repo.add_evidence("ev_ok", "r1", "x", int(time.time()), "r", "v", "e1", 1.0, [])
ok("I-3 boundary 1.0 accepted", True)
osint_repo.add_finding("f_ok", "r1", "probable", "t", "d", ["e1"], ["ev_ok"],
                       int(time.time()))
osint_repo.add_link("r1", "e1", "e2", "rel", 0.5, "ev_ok")
ok("valid finding + link insert", True)

sec("I-4 AUDIT hash chain verifies; tamper is named")
osint_repo.audit_append(kind="run", run_id="r1", summary="one", detail={"n": 1})
osint_repo.audit_append(kind="run", run_id="r1", summary="two", detail={"n": 2})
good, bad = osint_repo.verify_chain()
ok("chain verifies", good and bad is None)
conn = osint_repo._conn()
row = conn.execute("SELECT seq FROM osint_audit ORDER BY seq DESC LIMIT 1").fetchone()
with conn:
    conn.execute("UPDATE osint_audit SET summary = 'TAMPERED' WHERE seq = ?", (row[0],))
good2, bad2 = osint_repo.verify_chain()
ok("tamper detected + seq named", good2 is False and bad2 == row[0],
   "bad=%s" % bad2)
with conn:
    conn.execute("UPDATE osint_audit SET summary = 'two' WHERE seq = ?", (row[0],))
ok("chain heals after restore", osint_repo.verify_chain()[0])

sec("RETENTION purge + DELETE semantics")
mk_run("old", retention=int(time.time()) - 10)
osint_repo.add_evidence("ev_old", "old", "x", int(time.time()), "r", "v", "e9", 0.5, [])
purged = osint_repo.purge_expired()
ok("janitor purges expired run", purged.get("runs") == 1, str(purged))
try:
    osint_repo.get_run("old")
    ok("purged run gone", False)
except KeyError:
    ok("purged run gone", True)
aud = [a for a in osint_repo.audit_list(50) if a.get("kind") == "retention"]
ok("purge audited", len(aud) >= 1)
osint_repo.delete_run("r1")
try:
    osint_repo.get_run("r1")
    ok("deleted run gone", False)
except KeyError:
    ok("deleted run gone", True)
ok("deleted run evidence gone", osint_repo.list_evidence("r1") == [])
ex = [a for a in osint_repo.audit_list(50)
      if a.get("run_id") == "r1" and (a.get("detail") or {}).get("deleted")]
ok("existence record kept, target absent",
   len(ex) == 1 and "example.com" not in (ex[0].get("summary") or ""))

sec("CACHE expiry + BREAKER + QUOTA transitions")
osint_repo.cache_put("k1", "s", "in", "body", 7)
ok("cache hit inside TTL", osint_repo.cache_get("k1") == "body")
osint_repo.cache_put("k0", "s", "in", "body", 0)
ok("ttl 0 reads as expired", osint_repo.cache_get("k0") is None)
for _ in range(3):
    osint_repo.breaker_fail("qb", 3, 300)
st = osint_repo.get_source_state("qb")
ok("3 fails → open", st["breaker"] == "open" and st["breaker_until"] > time.time())
osint_repo.breaker_success("qb")
st = osint_repo.get_source_state("qb")
ok("success → closed + fails reset", st["breaker"] == "closed" and st["fails"] == 0)
ok("quota_remaining full", osint_repo.quota_remaining("qq", 2) == 2)
ok("consume #1", osint_repo.quota_consume("qq", 2) is True)
ok("consume #2", osint_repo.quota_consume("qq", 2) is True)
ok("consume #3 refused", osint_repo.quota_consume("qq", 2) is False)
ok("quota_remaining empty", osint_repo.quota_remaining("qq", 2) == 0)

sec("NO RAW SQL outside osint_repo.py")
root = os.path.join(os.path.dirname(__file__), "..", "server", "osint")
rx = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE)\b\s+(FROM|INTO|\*|OR)", re.IGNORECASE)
violations = []
for fn in sorted(os.listdir(root)):
    if not fn.endswith(".py"):
        continue
    text = open(os.path.join(root, fn), encoding="utf-8").read()
    for m in rx.finditer(text):
        violations.append("%s: %s" % (fn, m.group(0)[:40]))
ok("server/osint/*.py contains no SQL", not violations, str(violations[:3]))

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
