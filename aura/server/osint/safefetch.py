"""
AURA :: OSINT Safe Fetch — the safety kernel (part 3 of 3).
============================================================
Every remote byte is untrusted until it passes: scheme allowlist,
per-hop SSRF guard (no loopback/LAN/link-local/metadata IPs), redirect
cap, content-type allowlist, size cap. No cookies, no JavaScript, no
execution — there is no browser here to exploit.

Exceptions:
  Refused      — OUR policy said no (no retry, no breaker trip).
  RateLimited  — 429 from the source (backoff + retry + breaker counts it).
  SoftError    — anything else (timeouts, DNS, 4xx/5xx, TLS). Carries .status
                 when the source answered, so adapters can read 404/403
                 semantics (e.g. profile absent) without tripping breakers
                 on a single answer.

Test seam: AURA_OSINT_ALLOW_LOOPBACK=1 permits loopback ONLY (for the local
stub-server fixtures in test-osint-safefetch.py). Default off. Documented.
"""

import hashlib
import ipaddress
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

UA = "AURA-OSINT/1 (passive-research; local-assistant)"
ALLOW_CT = ("text/", "application/json", "application/xml",
            "application/dns-json", "image/")
MAX_REDIRECTS = 3


class Refused(Exception):
    pass


class RateLimited(Exception):
    def __init__(self, message, status=429):
        super().__init__(message)
        self.status = status


class SoftError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # we re-validate every hop ourselves


_OPENER = urllib.request.build_opener(_NoRedirect)
_OPENER.addheaders = [("User-Agent", UA)]


def _ip_blocked(ip):
    if os.environ.get("AURA_OSINT_ALLOW_LOOPBACK") == "1" and ip.is_loopback:
        return False
    return (ip.is_loopback or ip.is_private or ip.is_link_local
            or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def check_host(host):
    """Raise Refused if `host` resolves to (or is) a guarded address."""
    h = (host or "").strip().strip("[]")
    if not h:
        raise Refused("empty host")
    try:
        ips = [ipaddress.ip_address(h)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(h, None, type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise SoftError("DNS failed for %s: %s" % (h, e))
        ips = []
        for info in infos:
            try:
                ips.append(ipaddress.ip_address(info[4][0]))
            except ValueError:
                continue
    if not ips:
        raise SoftError("no addresses for %s" % h)
    for ip in ips:
        if _ip_blocked(ip):
            raise Refused("ssrf-guard: %s resolves to guarded address %s" % (h, ip))
    return [str(i) for i in ips]


def _ctype_ok(ctype, allow_ct):
    c = (ctype or "").split(";")[0].strip().lower()
    return c.startswith(tuple(a.lower() for a in allow_ct))


def _do(method, url, body=None, content_type=None, max_bytes=1048576,
        timeout_s=12, headers=None, allow_ct=ALLOW_CT):
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme not in ("http", "https"):
        raise Refused("scheme allowlist: http/https only (%s)" % parsed.scheme)
    if not parsed.hostname:
        raise Refused("no host in URL")
    hops = 0
    current = url
    while True:
        check_host(urllib.parse.urlparse(current).hostname)
        req_headers = dict(headers or {})
        req_headers.setdefault("User-Agent", UA)
        req_headers.setdefault("Accept", "*/*")
        if content_type:
            req_headers["Content-Type"] = content_type
        req = urllib.request.Request(current, data=body, headers=req_headers,
                                     method=method)
        try:
            resp = _OPENER.open(req, timeout=timeout_s)
            status = getattr(resp, "status", 200)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise RateLimited("429 from %s" % parsed.hostname, 429)
            if e.code in (301, 302, 303, 307, 308):
                if method != "GET":
                    raise Refused("refusing redirect on POST")
                hops += 1
                if hops > MAX_REDIRECTS:
                    raise Refused("too-many-redirects")
                loc = e.headers.get("Location")
                if not loc:
                    raise Refused("redirect without Location")
                current = urllib.parse.urljoin(current, loc)
                continue
            raise SoftError("%s answered HTTP %s" % (parsed.hostname, e.code),
                            status=e.code)
        except (urllib.error.URLError, socket.timeout, TimeoutError,
                ConnectionError, OSError, ValueError) as e:
            raise SoftError("%s unreachable: %s: %s"
                            % (parsed.hostname, type(e).__name__, e))
        ctype = resp.headers.get("Content-Type", "")
        if not _ctype_ok(ctype, allow_ct):
            raise Refused("content-type '%s' not allowlisted"
                          % ctype.split(";")[0][:80])
        raw = resp.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise Refused("size-cap: body exceeds %d bytes" % max_bytes)
        hdrs = {k.lower(): v for k, v in (resp.headers.items() if resp.headers else [])}
        return {"ok": True, "status": status, "url": current,
                "content_type": ctype, "body": raw, "headers": hdrs}


def get(url, max_bytes=1048576, timeout_s=12, headers=None, allow_ct=ALLOW_CT):
    return _do("GET", url, max_bytes=max_bytes, timeout_s=timeout_s,
               headers=headers, allow_ct=allow_ct)


def post(url, body, content_type="application/json", max_bytes=1048576,
         timeout_s=12, headers=None, allow_ct=ALLOW_CT):
    if isinstance(body, str):
        body = body.encode("utf-8")
    return _do("POST", url, body=body, content_type=content_type,
               max_bytes=max_bytes, timeout_s=timeout_s, headers=headers,
               allow_ct=allow_ct)


# ── quarantine ────────────────────────────────────────────────────────────
_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(name):
    return (_NAME_RE.sub("_", name or "artifact")[:64] or "artifact")


def quarantine_dir():
    p = os.path.join(os.path.expanduser("~"), "Documents", "AURA", "quarantine")
    os.makedirs(p, exist_ok=True)
    return p


def quarantine(run_id, name, blob):
    """Store hostile bytes inertly: hashed, AV-scanned, never opened.

    Returns {"path", "sha256", "av"}. The path is server-constructed
    (validated run id + content hash + sanitized name) — never user input.
    """
    if not isinstance(blob, (bytes, bytearray)) or not blob:
        raise Refused("nothing to quarantine")
    rid = re.sub(r"[^A-Za-z0-9_-]+", "", run_id or "")[:64] or "norun"
    digest = hashlib.sha256(bytes(blob)).hexdigest()
    fname = "%s_%s_%s" % (rid, digest[:16], safe_name(name))
    path = os.path.join(quarantine_dir(), fname)
    with open(path, "wb") as f:
        f.write(bytes(blob))
    from server.osint import antivirus  # lazy: antivirus also uses safefetch
    av = antivirus.scan_file(path)
    try:
        from persistence.repositories import osint_repo
        osint_repo.audit_append(
            kind="av", run_id=run_id if run_id != "norun" else None,
            summary="quarantined %s: %s (%s)" % (safe_name(name), av.get("verdict"),
                                                 av.get("engine")),
            detail={"sha256": digest, "engine": av.get("engine"),
                    "verdict": av.get("verdict")})
    except Exception:
        pass
    return {"path": path, "sha256": digest, "av": av}
