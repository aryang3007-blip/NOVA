#!/usr/bin/env python3
"""
AURA :: OSINT confidence-math tests (D7 section 1).
===================================================
label_for() cases C-1..C-9, run_score() bands, determinism + boundary fuzz.
Pure functions — no DB, no network.

    python3 tests/test-osint-confidence.py
"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.osint import confidence  # noqa: E402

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


def ev(source, upstream=None, stance="supports"):
    d = {"source": source}
    if upstream:
        d["upstream"] = upstream
    if stance != "supports":
        d["stance"] = stance
    return d


sec("label_for C-1..C-9")
ok("C-1 single source → unverified",
   confidence.label_for([ev("doh_cloudflare")]) == "unverified")
ok("C-2 authoritative → confirmed",
   confidence.label_for([ev("rdap")], {"rdap"}) == "confirmed")
ok("C-3 two independent agreeing → probable",
   confidence.label_for([ev("doh_cloudflare"), ev("bgpview")]) == "probable")
ok("C-4 same source twice but authoritative → confirmed",
   confidence.label_for([ev("rdap"), ev("rdap")], {"rdap"}) == "confirmed")
same_up = [ev("rdap", "registry:com"), ev("whois_tcp43", "registry:com")]
ok("C-5 shared upstream collapses (keys equal)",
   confidence.independence_key(same_up[0]) == confidence.independence_key(same_up[1]))
ok("C-5 shared upstream is NOT independent-probable",
   confidence.label_for(same_up, set()) == "unverified")
ok("C-6 otx+virustotal agree → probable",
   confidence.label_for([ev("otx"), ev("virustotal")]) == "probable")
ok("C-7 authoritative contradiction → refuted",
   confidence.label_for([ev("otx"), ev("rdap", stance="contradicts")], {"rdap"}) == "refuted")
non_auth = [ev("otx"), ev("grepapp", stance="contradicts")]
ok("C-8 non-authoritative contradiction → unverified + contested",
   confidence.label_for(non_auth) == "unverified" and confidence.contested(non_auth))
maj = [ev("otx"), ev("virustotal"), ev("grepapp", stance="contradicts")]
ok("C-9 majority + contest → probable + contested",
   confidence.label_for(maj) == "probable" and confidence.contested(maj))
ok("empty evidence → unverified", confidence.label_for([]) == "unverified")
ok("junk entries ignored", confidence.label_for([None, "x", 42]) == "unverified")

sec("run_score bands")
s, v, f, b = confidence.run_score([{"label": "confirmed"}] * 3)
ok("all-confirmed ≥85 HIGH", s >= 85 and v.startswith("HIGH"), "%d %s" % (s, v))
s, v, f, b = confidence.run_score([{"label": "probable"}] * 3)
ok("mixed probable 50–74 MEDIUM", 50 <= s <= 74 and v.startswith("MEDIUM"), "%d %s" % (s, v))
s, v, f, b = confidence.run_score([{"label": "unverified"}] * 4)
ok("all-unverified LOW/SPECULATIVE", v.split(" ")[0] in ("LOW", "SPECULATIVE"), "%d %s" % (s, v))
s, v, f, b = confidence.run_score([{"label": "confirmed"}, {"label": "refuted"}])
ok("any refuted → CONTESTED", v.startswith("CONTESTED"), "%d %s" % (s, v))
s, v, f, b = confidence.run_score([])
ok("empty → 0 NO EVIDENCE", s == 0 and v.startswith("NO EVIDENCE"), "%d %s" % (s, v))
s, v, f, b = confidence.run_score([{"label": "confirmed"}, {"label": "bogus"}, {}])
ok("bad labels do not crash scoring", isinstance(s, int) and 0 <= s <= 100, "%d" % s)

sec("determinism + boundary fuzz (10k multisets)")
random.seed(20260921)
pool = ["rdap", "whois_tcp43", "doh_cloudflare", "doh_google", "crtsh", "otx",
        "virustotal", "grepapp", "web_search"]
auth = {"rdap", "whois_tcp43", "doh_cloudflare", "doh_google", "crtsh"}
bad = 0
first = None
for i in range(10000):
    n = random.randint(0, 5)
    es = []
    for _ in range(n):
        src = random.choice(pool)
        up = None
        if random.random() < 0.4:
            up = "shared:%d" % random.randint(0, 2)
        st = "contradicts" if random.random() < 0.15 else "supports"
        es.append(ev(src, up, st))
    label = confidence.label_for(es, auth)
    if label not in ("unverified", "probable", "confirmed", "refuted"):
        bad += 1
    if i == 0:
        first = (es, label)
ok("10k labels all in enum", bad == 0, "bad=%d" % bad)
ok("deterministic (same input → same label)",
   confidence.label_for(first[0], auth) == first[1])
s1 = confidence.run_score([{"label": "probable"}, {"label": "confirmed"}])
s2 = confidence.run_score([{"label": "probable"}, {"label": "confirmed"}])
ok("run_score deterministic", s1 == s2)

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
