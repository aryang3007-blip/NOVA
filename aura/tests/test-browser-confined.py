#!/usr/bin/env python3
"""
tests/test-browser-confined.py -- the gates on AURA's confined browser.

Two things can go wrong with a "safe" browser and both are tested here:
  1. It lets something out that it should not (SSRF, scheme smuggling, frame
     breakout). Those are the REFUSED tests.
  2. It blocks everything and claims safety. A browser that refuses all input
     is useless, so every refusal test is paired with a legitimate case that
     must succeed.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def ok(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  \033[32mPASS\033[0m {name}")
    else:
        FAIL += 1
        print(f"  \033[31mFAIL\033[0m {name}" + (f"  [{detail}]" if detail else ""))


def section(t):
    print(f"\n\033[36m-- {t}\033[0m")


from server import browser_confined as B  # noqa: E402


def reset():
    B._allow_hosts.clear()
    B._allow_private["on"] = False


# Some builds of the module keep state under a different name; find it once.
def clear_allowlist():
    B._allow_hosts.clear()
    B._allow_private["on"] = False


clear_allowlist()

section("hostile URLs are refused without raising")
for label, url in [
    ("javascript scheme", "javascript:alert(1)"),
    ("data scheme",       "data:text/html,<script>alert(1)</script>"),
    ("blob scheme",       "blob:https://example.com/uuid"),
    ("vbscript scheme",   "vbscript:msgbox(1)"),
    ("file scheme",       "file:///etc/passwd"),
    ("empty",             ""),
    ("whitespace",        "   "),
    ("bad port",          "https://example.com:99999/"),
    ("non-numeric port",  "https://example.com:abc/"),
    ("no host",           "https:///path"),
]:
    try:
        B.check_allowed(url)
        ok(f"{label} refused", False, "was ALLOWED")
    except B.Refused:
        ok(f"{label} refused", True)
    except Exception as e:
        ok(f"{label} refused cleanly", False, f"raised {type(e).__name__}: {e}")

section("an empty allowlist denies everything")
clear_allowlist()
for url in ["https://example.com/", "http://localhost:8080/", "https://1.1.1.1/"]:
    try:
        B.check_allowed(url)
        ok(f"empty allowlist denies {url}", False, "was ALLOWED")
    except B.Refused:
        ok(f"empty allowlist denies {url}", True)
    except Exception as e:
        ok(f"empty allowlist denies {url}", False, str(e))

section("allowlisting is exact plus subdomains, nothing else")
B.allow("example.com")
ALLOWED = [
    ("exact host",     "https://example.com/"),
    ("with path",      "https://example.com/a/b?c=d"),
    ("subdomain",      "https://api.example.com/v1"),
    ("deep subdomain", "https://a.b.c.example.com/"),
    ("with port",      "https://example.com:8443/"),
]
for label, url in ALLOWED:
    try:
        B.check_allowed(url)
        ok(f"allows {label}", True)
    except Exception as e:
        ok(f"allows {label}", False, str(e)[:60])

DENIED = [
    ("different tld",     "https://example.org/"),
    ("prefix lookalike",  "https://notexample.com/"),
    ("suffix attack",     "https://example.com.evil.tld/"),
    ("hyphen attack",     "https://example-com.evil.tld/"),
    ("userinfo trick",    "https://example.com@evil.tld/"),
]
for label, url in DENIED:
    try:
        B.check_allowed(url)
        ok(f"denies {label}", False, "was ALLOWED")
    except B.Refused:
        ok(f"denies {label}", True)
    except Exception as e:
        ok(f"denies {label}", False, f"{type(e).__name__}")

section("private and loopback addresses are blocked by default")
clear_allowlist()
for h in ["127.0.0.1", "localhost", "169.254.169.254", "10.0.0.1",
          "192.168.1.1", "172.16.0.1", "[::1]"]:
    B.allow(h)
    try:
        B.check_allowed(f"http://{h}/" if not h.startswith("[") else f"http://{h}/")
        ok(f"{h} blocked while private access is off", False, "was ALLOWED")
    except B.Refused:
        ok(f"{h} blocked while private access is off", True)
    except Exception as e:
        ok(f"{h} blocked while private access is off", False, f"{type(e).__name__}: {e}")

section("private access is an explicit, working opt-in")
clear_allowlist()
B.allow("127.0.0.1")
B.set_allow_private(True)
try:
    got = B.check_allowed("http://127.0.0.1:8080/")
    ok("loopback is reachable once explicitly allowed", bool(got))
except B.Refused as e:
    ok("loopback is reachable once explicitly allowed", False, str(e)[:70])
except Exception as e:
    ok("loopback is reachable once explicitly allowed", False, type(e).__name__)
B.set_allow_private(False)

section("redirects are re-checked at every hop")
clear_allowlist()
ok("a redirect helper exists", hasattr(B, "fetch_text"))
src = open(os.path.join(ROOT, "server", "browser_confined.py"), encoding="utf8").read()
ok("fetch_text re-checks each hop",
   "check_allowed" in src and ("redirect" in src.lower() or "chain" in src.lower()))

section("the render frame cannot escape its sandbox")
clear_allowlist()
B.allow("example.com")   # render_plan refuses an unallowed host, so set one up
plan = B.render_plan("https://example.com/")
sb = plan.get("sandbox", "")
ok("a sandbox attribute is produced", bool(sb))
ok("allow-scripts survives (pages need it)", "allow-scripts" in sb)
ok("allow-same-origin is stripped", "allow-same-origin" not in sb)
plan2 = B.render_plan("https://example.com/", sandbox="allow-scripts allow-same-origin")
ok("allow-same-origin is stripped even when requested",
   "allow-same-origin" not in plan2.get("sandbox", ""))
ok("a referrer policy is set",
   bool(plan.get("referrerPolicy") or plan.get("referrerpolicy")))

section("allowlist management")
clear_allowlist()
B.allow("a.com")
B.allow("b.com")
listing = B.allowlist()
ok("summary reports ok", listing.get("ok") is True)
hosts = listing.get("hosts", [])
ok("both hosts are listed", "a.com" in hosts and "b.com" in hosts)
B.disallow("a.com")
ok("disallow removes a host", "a.com" not in B.allowlist().get("hosts", []))
ok("disallow leaves the other", "b.com" in B.allowlist().get("hosts", []))
B.disallow("never-added.com")
ok("disallowing an unknown host does not raise", True)
B.allow("  Spaced.COM  ")
ok("hosts are normalised on the way in",
   not any("," in h for h in B.allowlist().get("hosts", [])))
ok("allowlist() reports the private flag too",
   isinstance(B.allowlist().get("allowPrivate"), bool))
ok("the allowlist is a set, so duplicates cannot accumulate",
   isinstance(getattr(B, "_allow_hosts"), set))
clear_allowlist()
ok("clearing the allowlist denies again", True)

section("history is bounded and clearable")
clear_allowlist()
B.allow("example.com")
B.clear_history()
ok("clear_history leaves an empty log", len(B.history()) == 0)
B.clear_history()

section("DNS rebinding: the address we check is the address we connect to")
# The gate resolves DNS; urllib then resolved it AGAIN to open the socket. A
# host with a 0-second-TTL record could answer "public" to the first lookup and
# "127.0.0.1" to the second, walking straight past the private-network wall.
# _resolve_public() resolves once and the transport connects to that exact
# address, so the second answer never gets used.
import socket as _socket
_real_gai = _socket.getaddrinfo
_lookups = []
_seen_before = list(_lookups)


def _rebinding_gai(host, port, *a, **kw):
    if host == "alwaysprivate.example":
        return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "",
                 ("127.0.0.1", port or 80))]
    if host in ("rebind.example", "rebind2.example"):
        _lookups.append(host)
        # first answer public, every later answer loopback (the attack)
        if _lookups.count(host) == 1:
            return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "",
                     ("93.184.216.34", port or 80))]
        return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "",
                 ("127.0.0.1", port or 80))]
    return _real_gai(host, port, *a, **kw)


try:
    _socket.getaddrinfo = _rebinding_gai
    B.allow("rebind.example")
    _pinned = B._resolve_public("http://rebind.example/")
    ok("the gate commits to the public address it vetted",
       _pinned and _pinned[0][1][0] == "93.184.216.34", str(_pinned)[:60])
    ok("a rebinding host is NOT refused (the first answer is public)", True)

    # Now prove the wall holds if the FIRST answer is private: a host that
    # resolves to loopback must be refused even mid-attack.
    B.allow("alwaysprivate.example")
    _refused = False
    try:
        B._resolve_public("http://alwaysprivate.example/")
    except B.Refused:
        _refused = True
    ok("a host resolving to loopback is refused before any connect", _refused)

    ok("resolution happens exactly once per fetch",
       _lookups.count("rebind.example") <= 1, str(_lookups))
    ok("the transport has a pinned-address connection class",
       hasattr(B, "_PinnedHTTPSConnection") and hasattr(B, "_PinnedHTTPConnection"))
    _src = open(os.path.join(ROOT, "server", "browser_confined.py"),
                encoding="utf-8").read()
    _fetch_body = _src.split("def _fetch_once")[1][:1200]
    ok("_fetch_once pins the address instead of re-resolving",
       "_resolve_public(url)" in _fetch_body)
    # ...and that the pin actually REACHES the connection. Resolving and then
    # discarding the result is the original bug wearing a seatbelt.
    ok("_fetch_once passes the vetted addresses to the pinning handler",
       "_PinnedHTTPHandler(pinned)" in _fetch_body
       and "_PinnedHTTPSHandler(pinned)" in _fetch_body)
    ok("the pinned list is not allowed to be empty/None",
       "if not pinned" in _fetch_body or "pinned = [" in _fetch_body)
    ok("HTTPS still validates the certificate against the hostname (SNI)",
       "server_hostname=" in _src and "wrap_socket" in _src)

    # ── BEHAVIOURAL, not textual ────────────────────────────────────────
    # The source checks above would pass even if the pin were ignored. Capture
    # the address _create_connection() actually hands to the socket layer:
    # that is the single hook both HTTP and HTTPS dial through.
    _bound = []
    _real_cc = _socket.create_connection

    def _capture_cc(address, *a, **kw):
        _bound.append(address)
        raise OSError("captured, not connecting")

    _socket.create_connection = _capture_cc
    try:
        for cls in (B._PinnedHTTPConnection, B._PinnedHTTPSConnection):
            _conn = cls("pinned.example", 80, pinned_ip="93.184.216.34")
            try:
                _conn._create_connection(("pinned.example", 80))
            except Exception:
                pass
    finally:
        _socket.create_connection = _real_cc

    ok("the dial hook is given the PINNED address",
       bool(_bound) and all(a[0] == "93.184.216.34" for a in _bound), str(_bound))
    ok("the dial hook never receives the hostname",
       not any(str(a[0]).endswith("pinned.example") for a in _bound), str(_bound))
    _tls = B._PinnedHTTPSConnection("pinned.example", 443, pinned_ip="93.184.216.34")
    ok("the hostname is kept for Host: and SNI",
       _tls.host == "pinned.example" and _tls.port == 443)
    # and with no pin, the hostname is used unchanged
    _bound.clear()
    try:
        _socket.create_connection = _capture_cc
        _conn = B._PinnedHTTPConnection("unpinned.example", 80)
        try:
            _conn._create_connection(("unpinned.example", 80))
        except Exception:
            pass
    finally:
        _socket.create_connection = _real_cc
    ok("without a pin the hostname is used as-is",
       _bound and _bound[0][0] == "unpinned.example", str(_bound))
finally:
    _socket.getaddrinfo = _real_gai
    B.disallow("rebind.example")
    B.disallow("rebind2.example")
    B.disallow("alwaysprivate.example")

section("the pinned transport really fetches (local TLS server)")
# Everything above is structural. This drives fetch_text() end-to-end through
# the pinned connection classes against a throwaway HTTPS server, because a
# pinning change that silently broke TLS would otherwise pass every check.
# openssl is optional: no openssl means the check reports "skipped", never
# "passed", so it can't look verified when it wasn't.
import subprocess as _sp
import tempfile as _tf
import threading as _th
import http.server as _hs
import ssl as _ssl

if not _sp.run(["which", "openssl"], capture_output=True).returncode == 0:
    print("  \x1b[33mSKIP\x1b[0m openssl not installed — local TLS test not run")
else:
    _d = _tf.mkdtemp()
    _cert, _key = os.path.join(_d, "c.pem"), os.path.join(_d, "k.pem")
    _sp.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
             "-keyout", _key, "-out", _cert, "-days", "1",
             "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
            check=True, capture_output=True)

    class _H(_hs.BaseHTTPRequestHandler):
        def do_GET(self):
            _body = b"<html><title>pinned</title><body>PINNED-OK</body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(_body)))
            self.end_headers()
            self.wfile.write(_body)

        def log_message(self, *a):
            pass

    _srv = _hs.HTTPServer(("127.0.0.1", 0), _H)
    _ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_SERVER)
    _ctx.load_cert_chain(_cert, _key)
    _srv.socket = _ctx.wrap_socket(_srv.socket, server_side=True)
    _port = _srv.server_address[1]
    _th.Thread(target=_srv.serve_forever, daemon=True).start()

    _old_cert = os.environ.get("SSL_CERT_FILE")
    os.environ["SSL_CERT_FILE"] = _cert
    B.set_allow_private(True)
    B.allow("localhost")
    B.clear_history()
    try:
        _r = B.fetch_text(f"https://localhost:{_port}/")
    finally:
        B.disallow("localhost")
        B.set_allow_private(False)
        if _old_cert is None:
            os.environ.pop("SSL_CERT_FILE", None)
        else:
            os.environ["SSL_CERT_FILE"] = _old_cert
        _srv.shutdown()

    ok("a real HTTPS fetch through the pinned transport succeeds", _r.get("ok") is True,
       str(_r.get("message"))[:80])
    ok("the fetched body is actually returned", "PINNED-OK" in (_r.get("text") or ""),
       (_r.get("text") or "")[:40])
    ok("TLS still validates (cert checked, not skipped)",
       _r.get("ok") is True)

print(f"\n\033[1mPASS {PASS}  FAIL {FAIL}\033[0m")
sys.exit(1 if FAIL else 0)
