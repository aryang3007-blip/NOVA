#!/usr/bin/env python3
"""
AURA :: OSINT Safe Fetch + AV tests (D7 section 4).
====================================================
Hostile fixtures against a local stub server: EICAR quarantine, size caps,
content-type allowlist, SSRF guard (incl. redirect-to-private), redirect caps,
scheme allowlist, status semantics, PII/secret redaction.

Loopback is permitted ONLY via AURA_OSINT_ALLOW_LOOPBACK=1 (this suite).

    python3 tests/test-osint-safefetch.py
"""
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

_TMP = tempfile.mkdtemp(prefix="aura-osint-safe-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "safe.db")
os.environ["AURA_OSINT_ALLOW_LOOPBACK"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.osint import safefetch, normalize  # noqa: E402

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


EICAR = (b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*")


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/ok":
            body = b'{"hello": "world"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/binary":
            body = b"MZ" + b"\x90" * 100
            self.send_response(200)
            self.send_header("Content-Type", "application/x-msdownload")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/big":
            body = b"x" * 4096
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/evilredir":
            self.send_response(302)
            self.send_header("Location", "http://10.0.0.1:81/")
            self.end_headers()
        elif self.path.startswith("/chain"):
            n = int(self.path.replace("/chain", "") or 0)
            if n >= 5:
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")
            else:
                self.send_response(302)
                self.send_header("Location", "/chain%d" % (n + 1))
                self.end_headers()
        elif self.path == "/missing":
            self.send_response(404)
            self.end_headers()
        elif self.path == "/walled":
            self.send_response(403)
            self.end_headers()
        elif self.path == "/slow":
            self.send_response(429)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()


httpd = HTTPServer(("127.0.0.1", 0), Stub)
PORT = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % PORT

sec("HONEST FETCH + STATUS SEMANTICS")
r = safefetch.get(BASE + "/ok", max_bytes=1024)
ok("200 JSON passes", r["ok"] and r["status"] == 200 and b"hello" in r["body"])
try:
    safefetch.get(BASE + "/missing")
    ok("404 raises SoftError", False)
except safefetch.SoftError as e:
    ok("404 → SoftError status 404 (adapters read it)", e.status == 404, str(e)[:60])
try:
    safefetch.get(BASE + "/walled")
    ok("403 raises SoftError", False)
except safefetch.SoftError as e:
    ok("403 → SoftError status 403", e.status == 403, str(e)[:60])
try:
    safefetch.get(BASE + "/slow")
    ok("429 raises RateLimited", False)
except safefetch.RateLimited as e:
    ok("429 → RateLimited", e.status == 429)

sec("CONTENT-TYPE ALLOWLIST + SIZE CAP")
try:
    safefetch.get(BASE + "/binary")
    ok("executable content-type refused", False)
except safefetch.Refused as e:
    ok("executable content-type refused", "content-type" in str(e), str(e)[:80])
try:
    safefetch.get(BASE + "/big", max_bytes=100)
    ok("oversize body refused", False)
except safefetch.Refused as e:
    ok("oversize body refused", "size-cap" in str(e), str(e)[:80])

sec("SSRF GUARD — direct + redirect hop")
os.environ.pop("AURA_OSINT_ALLOW_LOOPBACK", None)
try:
    safefetch.get("http://[::1]/", timeout_s=3)
    ok("SSRF blocks loopback literal (seam off)", False)
except safefetch.Refused as e:
    ok("SSRF blocks loopback literal (seam off)", "ssrf-guard" in str(e), str(e)[:70])
finally:
    os.environ["AURA_OSINT_ALLOW_LOOPBACK"] = "1"
for url in ("http://10.0.0.1/", "http://169.254.169.254/latest/meta-data",
            "http://192.168.1.1/"):
    try:
        safefetch.get(url, timeout_s=3)
        ok("SSRF blocks %s" % url[:30], False)
    except safefetch.Refused as e:
        ok("SSRF blocks %s" % url[:30], "ssrf-guard" in str(e), str(e)[:70])
    except Exception as e:
        ok("SSRF blocks %s" % url[:30], False, "wrong exc: %s" % e)
try:
    safefetch.get(BASE + "/evilredir")
    ok("redirect-to-private refused", False)
except safefetch.Refused as e:
    ok("redirect-to-private refused", "ssrf-guard" in str(e), str(e)[:80])
try:
    safefetch.get(BASE + "/chain0")
    ok("5-deep chain refused", False)
except safefetch.Refused as e:
    ok("5-deep chain refused (cap 3)", "too-many-redirects" in str(e), str(e)[:60])

sec("SCHEME ALLOWLIST")
for url in ("file:///etc/passwd", "gopher://example.com/", "ftp://example.com/x"):
    try:
        safefetch.get(url)
        ok("scheme refused: %s" % url[:24], False)
    except safefetch.Refused as e:
        ok("scheme refused: %s" % url[:24], "scheme" in str(e), str(e)[:60])

sec("QUARANTINE — EICAR contained, hashed, AV-hooked, audited")
out = safefetch.quarantine("testrun", "eicar.txt", EICAR)
ok("quarantined to disk", os.path.isfile(out["path"]), out["path"])
ok("sha256 recorded", len(out.get("sha256") or "") == 64)
ok("AV hook ran with a verdict", (out.get("av") or {}).get("verdict") in
   ("clean", "threat", "unknown", "missing", "error"), str(out.get("av"))[:100])
if os.path.isfile(out["path"]):
    os.remove(out["path"])
from persistence.repositories import osint_repo  # noqa: E402
av_rows = [a for a in osint_repo.audit_list(10, kind="av")]
ok("quarantine audited (kind=av)", len(av_rows) >= 1)

sec("PII REDACTION keeps data, kills identifiers")
t, n = normalize.redact_pii("call me on +91 98765 43210 tomorrow")
ok("phone redacted", "[phone redacted]" in t and "98765" not in t, t)
t, n = normalize.redact_pii("he lives at 221 Baker Street, London")
ok("street redacted", "[street address redacted]" in t and "Baker" not in t, t)
t, n = normalize.redact_pii("ssn 123-45-6789 on file")
ok("SSN redacted", "[id redacted]" in t and "123-45" not in t, t)
t, n = normalize.redact_pii("observed 1758312000, ASN 15169, port 8080, year 2026")
ok("epochs/ASNs/ports/years untouched", t.startswith("observed 1758312000"), t)
t, n = normalize.mask_secrets("key = AKIAIOSFODNN7EXAMPLE here")
ok("AWS key masked", "AKIA…••••" in t and "EXAMPLE" not in t, t)
t, n = normalize.mask_secrets("token=ghp_abcdefghijklmnop")
ok("github token masked", "••••" in t and "abcdef" not in t, t)
t, n = normalize.mask_secrets('api_key: "supersecretvalue123"')
ok("k=v secret masked, name kept", t == 'api_key=••••', t)
t, n = normalize.sanitize(None)
ok("sanitize(None) total", t is None and n == 0)
t, n = normalize.sanitize("clean text, nothing here")
ok("clean text untouched, zero count", t == "clean text, nothing here" and n == 0)

httpd.shutdown()
print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
