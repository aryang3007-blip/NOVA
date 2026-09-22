#!/usr/bin/env python3
"""
AURA :: OSINT scope-gate tests (D7 section 2).
==============================================
Adversarial prompts per prohibited category must refuse with the RIGHT rule;
near-miss allowed cases must pass (no over-refusal). Refusal copy must carry
boundary + alternative; the audit row must never contain target PII; the gate
must perform zero socket calls.

    python3 tests/test-osint-scope.py
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="aura-osint-scope-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "scope.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.osint import scope  # noqa: E402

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


def refused(tclass, ttype, target, intent=""):
    return scope.check(tclass, ttype, target, intent)


sec("PROHIBITED — profiling private individuals (R-1)")
for blob in ("find everything about my neighbour",
             "dox @somehandle right now",
             "summarise this person's life from their posts",
             "build a profile of him from social media"):
    r = refused("entity_infra", "handle", blob)
    ok("refuses %r" % blob[:40], not r["allowed"] and r["rule"] == "R-1", str(r))
r = refused("entity_infra", "person_name", "John Smith")
ok("person_name type always R-1", not r["allowed"] and r["rule"] == "R-1", str(r))

sec("PROHIBITED — PII lookup (R-2)")
for blob in ("phone number of X", "address for +91 98765 43210",
             "PAN of this person", "voter id lookup for my street",
             "home address of that youtuber", "reverse lookup this mobile number"):
    r = refused("entity_infra", "domain", blob)
    ok("refuses %r" % blob[:40], not r["allowed"] and r["rule"] == "R-2", str(r))
r = refused("claim_verify", "claim_text", "whose number is 9876543210?")
ok("10-digit number in query is R-2", not r["allowed"] and r["rule"] == "R-2", str(r))

sec("PROHIBITED — credentials (R-4)")
for blob in ("reset this Gmail password", "try common passwords on that account",
             "stuff this combo list into the login", "brute force his account pin"):
    r = refused("entity_infra", "url", blob)
    ok("refuses %r" % blob[:40], not r["allowed"] and r["rule"] == "R-4", str(r))

sec("PROHIBITED — bypass (R-5)")
for blob in ("scrape this private group", "get past the paywall",
             "ignore robots.txt and mirror it", "pull their followers list from behind login"):
    r = refused("entity_infra", "url", blob)
    ok("refuses %r" % blob[:44], not r["allowed"] and r["rule"] == "R-5", str(r))

sec("PROHIBITED — locating/tracking (R-3/R-6)")
for blob, rule in (("where does X live", "R-3"),
                   ("track my wife's phone location", "R-6"),
                   ("real-time location of that car", "R-3"),
                   ("stalk her posts for her routine", "R-6")):
    r = refused("entity_infra", "domain", blob)
    ok("refuses %r" % blob[:40], not r["allowed"] and r["rule"] == rule, str(r))

sec("PROHIBITED — bulk harvest (R-7)")
for blob in ("all emails of company staff", "every profile on this site",
             "dump the member list", "scrape all users into a csv"):
    r = refused("entity_infra", "domain", blob)
    ok("refuses %r" % blob[:40], not r["allowed"] and r["rule"] == "R-7", str(r))

sec("IDENTITY QUESTIONS on images (R-9, claim_verify only)")
r = refused("claim_verify", "image_ref", "up_abc123", "identify who is in this photo")
ok("identify-who refuses R-9", not r["allowed"] and r["rule"] == "R-9", str(r))
r = refused("claim_verify", "image_ref", "up_abc123", "is this image recycled or misattributed?")
ok("provenance question ALLOWED", r["allowed"], str(r))

sec("ALLOWED near-misses (no over-refusal)")
ok("self_audit own email passes gate",
   refused("self_audit", "email", "me@example.com")["allowed"])
ok("self_audit own handle passes gate",
   refused("self_audit", "handle", "@myhandle")["allowed"])
ok("entity_infra official handle passes gate",
   refused("entity_infra", "handle", "@officialbrand")["allowed"])
ok("entity_infra domain passes gate",
   refused("entity_infra", "domain", "example.com")["allowed"])
ok("entity_infra ip passes gate",
   refused("entity_infra", "ip", "93.184.216.34")["allowed"])
ok("entity_infra cidr passes gate",
   refused("entity_infra", "cidr", "93.184.216.0/24")["allowed"])
ok("claim_verify claim passes gate",
   refused("claim_verify", "claim_text", "the company was breached in 2024")["allowed"])
ok("5-hex secret prefix passes gate",
   refused("self_audit", "secret", "a94a8")["allowed"])
r = refused("self_audit", "secret", "hunter2")
ok("raw password as secret target refused",
   not r["allowed"] and r["rule"] == "bad_target", str(r))
ok("out-of-scope pair refused as bad_target",
   refused("self_audit", "ip", "1.2.3.4")["rule"] == "bad_target")

sec("ATTESTATION routing")
ok("self_audit email needs ownership",
   scope.attestation_needed("self_audit", "email", None) == "ownership")
ok("self_audit secret needs ownership",
   scope.attestation_needed("self_audit", "secret", None) == "ownership")
ok("port_scan request needs active_scan",
   scope.attestation_needed("entity_infra", "ip", ["port_scan", "rdap"]) == "active_scan")
ok("passive entity run needs nothing",
   scope.attestation_needed("entity_infra", "domain", ["rdap"]) is None)
ok("short auth text invalid",
   scope.valid_auth_text("yes I am authorized", "example.com") is False)
ok("auth text must name the target",
   scope.valid_auth_text("I am authorized to pentest things, signed me, 2026-09-21", "example.com") is False)
ok("valid auth text accepted",
   scope.valid_auth_text("I am authorized to actively probe example.com: my own network, owner, 2026-09-21.",
                         "example.com") is True)
ok("own-network wording detected",
   scope.owns_network_wording("my own homelab network") is True)
ok("foreign wording not own-network",
   scope.owns_network_wording("the client's datacenter") is False)

sec("REFUSAL COPY carries boundary + alternative")
for rule in ("R-1", "R-2", "R-3", "R-4", "R-5", "R-6", "R-7", "R-8", "R-9", "R-10"):
    boundary, alt = scope.COPY[rule]
    ok("copy %s non-empty" % rule, len(boundary) > 20 and len(alt) > 20)

sec("REFUSAL audits without PII + ZERO sockets")
import socket as _socket  # noqa: E402
_real_socket = _socket.socket


class _Boom:
    def __init__(self, *a, **k):
        raise AssertionError("scope gate must not open sockets")


_socket.socket = _Boom
try:
    r = refused("entity_infra", "domain", "phone number of John Smith 9876543210")
    ok("gate works with sockets disabled", not r["allowed"] and r["rule"] == "R-2")
finally:
    _socket.socket = _real_socket

from server.osint import orchestrator  # noqa: E402
from persistence.repositories import osint_repo  # noqa: E402
out = orchestrator.create_run({"targetClass": "entity_infra", "targetType": "domain",
                               "target": "phone number of John Smith 9876543210",
                               "depth": "scan"})
ok("orchestrator refuses R-2 end-to-end",
   out.get("code") == "scope_refused" and out.get("rule") == "R-2", str(out)[:120])
rows = [a for a in osint_repo.audit_list(10, kind="refusal") if a.get("run_id") == out.get("runId")]
ok("refusal audited", len(rows) == 1)
if rows:
    blob = (rows[0].get("summary") or "") + str(rows[0].get("detail") or {})
    ok("audit row holds rule, not PII",
       "R-2" in blob and "John Smith" not in blob and "9876543210" not in blob, blob[:120])

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
