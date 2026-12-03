#!/usr/bin/env python3
"""
AURA :: OSINT end-to-end tests (D7 section 7).
==============================================
Scripted runs with stubbed adapters (no network): banner correctness,
labels, evidence-backed links, sorted timeline, JSON/PDF exports,
refused runs attempt zero fetches, degraded runs stay exportable.

    python3 tests/test-osint-e2e.py
"""
import os
import sys
import tempfile
import time

_TMP = tempfile.mkdtemp(prefix="aura-osint-e2e-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "e2e.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.osint import orchestrator, fetcher, safefetch, report  # noqa: E402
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


def payload(data):
    return {"status": 200, "url": "stub", "content_type": "application/json",
            "data": data}


def stub4(source, target, target_type, ctx):
    sid = source["id"]
    if sid == "rdap":
        return payload({
            "handle": "1",
            "entities": [{"roles": ["registrar"],
                          "vcardArray": [[], [["fn", {}, "text", "Example Registrar"]]]}],
            "events": [{"eventAction": "registration",
                        "eventDate": "2019-03-14T00:00:00Z"}],
            "nameservers": [{"ldhName": "ns1.example.net"}], "status": ["active"]})
    if sid == "whois_tcp43":
        return payload({"_raw": "Registrar: Example Registrar\nCreation Date: 2019-03-14\n"
                                "Name Server: NS1.EXAMPLE.NET\n",
                        "server": "whois.example", "referral": None})
    if sid in ("doh_cloudflare", "doh_google"):
        return payload({
            "A": {"Answer": [{"data": "93.184.216.34"}]},
            "MX": {"Answer": [{"data": "10 mail.example.com."}]},
            "TXT": {"Answer": [{"data": "v=spf1 -all"}]}})
    if sid == "crtsh":
        return payload([{"name_value": "api.example.com",
                         "issuer_name": "C=US, O=Test CA",
                         "not_before": "2024-06-02T00:00:00Z", "id": 11}])
    return payload({})


def wait_for(run_id, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        run = osint_repo.get_run(run_id)
        if run["state"] in ("done", "partial", "failed", "cancelled"):
            return run
        time.sleep(0.2)
    return osint_repo.get_run(run_id)


sec("SCRIPTED RUN — entity_infra/domain/scan, 4 stub sources")
fetcher.TRANSPORT_FN = stub4
out = orchestrator.create_run({"targetClass": "entity_infra", "targetType": "domain",
                               "target": "example.com", "depth": "scan",
                               "sources": ["rdap", "whois_tcp43", "doh_cloudflare",
                                           "crtsh"]})
ok("run created", out.get("ok") and out.get("runId"), str(out)[:120])
run = wait_for(out["runId"])
ok("run reaches done", run["state"] == "done", run["state"])
b = run.get("banner") or {}
ok("banner correct (class/target/passive)",
   b.get("targetClass") == "entity_infra" and b.get("target") == "example.com"
   and b.get("activeAuthorized") is False, str(b)[:160])
res = osint_repo.results(out["runId"])
labels = {f["label"] for f in res["findings"]}
ok("authoritative facts confirmed", "confirmed" in labels, str(sorted(labels)))
ok("every finding has ≥1 evidence",
   bool(res["findings"]) and all(len(f["evidence"]) >= 1 for f in res["findings"]),
   "n=%d" % len(res["findings"]))
ok("every link carries an evidence id",
   all(l.get("evidence_id") for l in res["links"]))
times = [e["at"] for e in res["timeline"]]
ok("timeline sorted ascending", times == sorted(times) and len(times) >= 2,
   "n=%d" % len(times))
stats = run.get("stats") or {}
ok("stats complete",
   stats.get("sourcesSucceeded") == 4 and stats.get("findingCount") == len(res["findings"]),
   str({k: stats.get(k) for k in ("sourcesSucceeded", "findingCount", "score")}))

sec("EXPORTS validate (JSON bundle + PDF structure)")
jb = report.json_bytes(out["runId"])
import json as _json  # noqa: E402
bundle = _json.loads(jb.decode("utf-8"))
ok("JSON bundle has all sections",
   all(k in bundle for k in ("banner", "findings", "entities", "links",
                             "timeline", "audit", "attestations", "method")))
pb = report.pdf_bytes(out["runId"])
ok("PDF header/xref/eof", pb.startswith(b"%PDF-1.4") and b"xref" in pb
   and b"%%EOF" in pb)
ok("PDF names target + sources", b"example.com" in pb and b"rdap" in pb)

sec("REFUSED RUN attempts zero fetches")
calls = {"n": 0}


def counting(source, target, target_type, ctx):
    calls["n"] += 1
    return payload({})


fetcher.TRANSPORT_FN = counting
out2 = orchestrator.create_run({"targetClass": "entity_infra", "targetType": "domain",
                                "target": "current location of John Smith", "depth": "scan"})
ok("R-3 refused", out2.get("code") == "scope_refused" and out2.get("rule") == "R-3",
   str(out2)[:120])
time.sleep(0.5)
ok("zero transport calls on refusal", calls["n"] == 0, "n=%d" % calls["n"])

sec("DEGRADED RUN stays partial + exportable")
fetcher.BACKOFF_BASE_S = 0.01


def flaky(source, target, target_type, ctx):
    if source["id"] in ("crtsh", "whois_tcp43"):
        raise safefetch.RateLimited("429")
    return stub4(source, target, target_type, ctx)


fetcher.TRANSPORT_FN = flaky
out3 = orchestrator.create_run({"targetClass": "entity_infra", "targetType": "domain",
                                "target": "example.net", "depth": "scan",
                                "sources": ["rdap", "whois_tcp43", "doh_cloudflare",
                                            "crtsh"]})
run3 = wait_for(out3["runId"])
ok("degraded run is partial", run3["state"] == "partial", run3["state"])
ok("degraded notes name the breakers",
   any("crtsh" in d for d in run3.get("degraded", [])), str(run3.get("degraded"))[:200])
jb3 = report.json_bytes(out3["runId"])
ok("partial run still exports", jb3.startswith(b"{") and b"example.net" in jb3)

fetcher.TRANSPORT_FN = None
fetcher.BACKOFF_BASE_S = 1.0

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
