#!/usr/bin/env python3
"""
AURA :: OSINT fetcher tests (D7 section 3).
===========================================
Cache/TTL, backoff, breaker, kill switch, concurrency caps, quotas,
needs-key — all against stubbed transports (no network).

    python3 tests/test-osint-fetch.py
"""
import os
import sys
import tempfile
import threading
import time

_TMP = tempfile.mkdtemp(prefix="aura-osint-fetch-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "fetch.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.osint import fetcher, safefetch  # noqa: E402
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


def src(sid, **kw):
    d = {"id": sid, "auth": "none", "rate_limit": "100/s", "concurrency": 4,
         "ttl_cache_days": 7, "timeout_s": 5, "max_bytes": 65536}
    d.update(kw)
    return d


CTX = {"run_id": "test", "depth": "scan"}
_calls = {"n": 0}


def payload(data=None):
    return {"status": 200, "url": "stub", "content_type": "application/json",
            "data": data if data is not None else {"pong": 1}}


sec("CACHE — identical input inside TTL never re-hits")
_calls["n"] = 0
fetcher.TRANSPORT_FN = lambda s, t, tt, c: (_calls.__setitem__("n", _calls["n"] + 1),
                                            payload())[1]
r1 = fetcher.fetch_one(src("cache_src"), "Example.COM ", "domain", CTX)
r2 = fetcher.fetch_one(src("cache_src"), "example.com", "domain", CTX)
ok("first fetch hits transport", r1.get("ok") and not r1.get("cached"))
ok("second fetch served from cache", r2.get("ok") and r2.get("cached") is True)
ok("transport called exactly once", _calls["n"] == 1, "n=%d" % _calls["n"])
r3 = fetcher.fetch_one(src("cache_src_b"), "example.com", "domain", CTX)
ok("cache key includes source id", r3.get("cached") is not True and _calls["n"] == 2)

sec("CACHE — TTL 0 never caches; expiry re-hits")
_calls["n"] = 0
fetcher.fetch_one(src("nocache_src", ttl_cache_days=0), "example.com", "domain", CTX)
fetcher.fetch_one(src("nocache_src", ttl_cache_days=0), "example.com", "domain", CTX)
ok("ttl 0 hits transport twice", _calls["n"] == 2, "n=%d" % _calls["n"])
key = fetcher.cache_key("exp_src", "domain", "example.com")
osint_repo.cache_put(key, "exp_src", "example.com", '{"evidences":[]}', 7)
conn = osint_repo._conn()
with conn:
    conn.execute("UPDATE osint_fetch_cache SET expires_at = ? WHERE cache_key = ?",
                 (int(time.time()) - 1, key))
fetcher.fetch_one(src("exp_src"), "example.com", "domain", CTX)
ok("expired entry re-hits transport", _calls["n"] == 3, "n=%d" % _calls["n"])

sec("BACKOFF — 429 then 200 succeeds, breaker stays closed")
fetcher.BACKOFF_BASE_S = 0.01
attempts = {"n": 0}


def flaky_429(s, t, tt, c):
    attempts["n"] += 1
    if attempts["n"] == 1:
        raise safefetch.RateLimited("429 slow down")
    return payload()


fetcher.TRANSPORT_FN = flaky_429
r = fetcher.fetch_one(src("backoff_src", rate_limit="100/s"), "example.com", "domain", CTX)
ok("recovers after 429", r.get("ok") and attempts["n"] == 2, str(r)[:100])
st = osint_repo.get_source_state("backoff_src")
ok("breaker closed after success", st.get("breaker") == "closed" and st.get("fails") == 0,
   str(st))

sec("BREAKER — 3 consecutive failures open it; cooldown probes")
def always_429(s, t, tt, c):
    raise safefetch.RateLimited("429")


fetcher.TRANSPORT_FN = always_429
for _ in range(3):
    fetcher.fetch_one(src("brk_src", rate_limit="100/s"), "example.com", "domain", CTX)
st = osint_repo.get_source_state("brk_src")
ok("opens after 3 consecutive fails", st.get("breaker") == "open", str(st))
calls = {"n": 0}


def counting(s, t, tt, c):
    calls["n"] += 1
    return payload()


fetcher.TRANSPORT_FN = counting
r = fetcher.fetch_one(src("brk_src", rate_limit="100/s"), "example.com", "domain", CTX)
ok("open breaker short-circuits (no transport call)",
   r.get("skipped") and r.get("reason") == "breaker-open" and calls["n"] == 0, str(r)[:120])
with osint_repo._conn() as conn:
    conn.execute("UPDATE osint_source_state SET breaker_until = ? WHERE source_id = ?",
                 (int(time.time()) - 1, "brk_src"))
r = fetcher.fetch_one(src("brk_src", rate_limit="100/s"), "example.com", "domain", CTX)
ok("cooldown expiry allows a probe", r.get("ok") and calls["n"] == 1, str(r)[:120])
st = osint_repo.get_source_state("brk_src")
ok("probe success closes breaker", st.get("breaker") == "closed", str(st))

sec("REFUSED (policy) never trips the breaker")
def refuse(s, t, tt, c):
    raise safefetch.Refused("credential-missing")


fetcher.TRANSPORT_FN = refuse
r = fetcher.fetch_one(src("ref_src", rate_limit="100/s"), "example.com", "domain", CTX)
ok("refused surfaces honestly", not r.get("ok") and r.get("reason") == "refused", str(r)[:100])
st = osint_repo.get_source_state("ref_src")
ok("no breaker trip on policy refusal", st.get("breaker") == "closed" and st.get("fails") == 0)

sec("KILL SWITCH re-checked before every attempt")
fetcher.TRANSPORT_FN = lambda s, t, tt, c: payload()
r = fetcher.fetch_one(src("kill_src", rate_limit="100/s"), "example.com", "domain", CTX)
ok("enabled source fetches", r.get("ok"))
osint_repo.set_enabled("kill_src", False)
r = fetcher.fetch_one(src("kill_src", rate_limit="100/s", ttl_cache_days=0),
                      "other.com", "domain", CTX)
ok("disabled mid-run abandons with honest reason",
   r.get("skipped") and r.get("reason") == "source-disabled-mid-run", str(r)[:140])
osint_repo.set_enabled("kill_src", True)

sec("CONCURRENCY cap enforced")
live = {"cur": 0, "max": 0}
lock = threading.Lock()


def slow(s, t, tt, c):
    with lock:
        live["cur"] += 1
        live["max"] = max(live["max"], live["cur"])
    time.sleep(0.15)
    with lock:
        live["cur"] -= 1
    return payload()


fetcher.TRANSPORT_FN = slow
threads = [threading.Thread(target=fetcher.fetch_one,
                            args=(src("conc_src", concurrency=2, ttl_cache_days=0,
                                      rate_limit="100/s"),
                                  "h%d.example" % i, "domain", CTX)) for i in range(8)]
[t.start() for t in threads]
[t.join() for t in threads]
ok("max parallel ≤ cap (2)", live["max"] <= 2, "max=%d" % live["max"])

sec("QUOTA + NEEDS-KEY skips")
fetcher.TRANSPORT_FN = lambda s, t, tt, c: payload()
q1 = fetcher.fetch_one(src("quota_src", quota_per_day=2, ttl_cache_days=0,
                           rate_limit="100/s"), "a.com", "domain", CTX)
q2 = fetcher.fetch_one(src("quota_src", quota_per_day=2, ttl_cache_days=0,
                           rate_limit="100/s"), "b.com", "domain", CTX)
q3 = fetcher.fetch_one(src("quota_src", quota_per_day=2, ttl_cache_days=0,
                           rate_limit="100/s"), "c.com", "domain", CTX)
ok("quota allows 2 then skips with quota-spent",
   q1.get("ok") and q2.get("ok") and q3.get("reason") == "quota-spent", str(q3)[:100])
k = fetcher.fetch_one(src("key_src", auth="api_key", vault_key="osint_test_missing",
                          rate_limit="100/s"), "a@b.com", "email", CTX)
ok("missing credential skips needs-key (no fetch)",
   k.get("skipped") and k.get("reason") == "needs-key", str(k)[:120])

sec("RATE-LIMIT parsing")
ok("8/s → 0.125", abs(fetcher.min_interval("8/s") - 0.125) < 1e-9)
ok("1 / 1.5s → 1.5", abs(fetcher.min_interval("1 / 1.5s") - 1.5) < 1e-9)
ok("45/min → 1.333", abs(fetcher.min_interval("45/min") - 60 / 45) < 1e-9)
ok("100/mo → month/100", abs(fetcher.min_interval("100/mo") - 25920) < 1e-9)
ok("garbage → polite 1.0", fetcher.min_interval("whenever") == 1.0)

fetcher.TRANSPORT_FN = None
fetcher.BACKOFF_BASE_S = 1.0

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
