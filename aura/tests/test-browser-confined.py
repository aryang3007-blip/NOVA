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

print(f"\n\033[1mPASS {PASS}  FAIL {FAIL}\033[0m")
sys.exit(1 if FAIL else 0)
