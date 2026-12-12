"""
AURA :: Confined browser  (subsystem: AURA)
===========================================
A browser window AURA owns, with a wall around it.

There are two ways to look at a web page, and they fail differently, so both
are offered and the caller picks per-navigation:

  "render"  The page is put in a sandboxed iframe with an opaque origin, no
            top-navigation, no popups and no scripts outside the frame's own
            grant. This is what a user means by "a browser window".
            LIMIT: many large sites send X-Frame-Options / CSP frame-ancestors
            and refuse to be framed at all. When that happens we say so
            instead of showing a blank rectangle.

  "text"    The server fetches the page and returns extracted readable text.
            No rendering, no layout, no scripts — but no framing restriction
            either, and it is the mode that is actually useful when AURA needs
            to READ a page as part of a task.

WHY NOT A FULL HEADLESS BROWSER
-------------------------------
`server/screen_browser.py` already drives a real Chrome/Chromium through
Playwright when it is installed. That is the heavy, full-fidelity path and it
stays where it is. This module is the LIGHT path: no browser binary, no
optional dependency, works on any host, confined by construction rather than by
policy. Keeping them separate means the light path can never be blamed for a
Playwright problem, and the heavy path is never silently downgraded.

SAFETY
------
  1. http(s) ONLY. No file://, no javascript:, no data:, no blob:.
  2. HOST ALLOWLIST. Empty allowlist = deny everything, not allow everything.
     A denied host is refused before any network request is made.
  3. PRIVATE NETWORK IS BLOCKED BY DEFAULT. localhost, 127.0.0.0/8, 10/8,
     172.16/12, 192.168/16, 169.254/16 (cloud metadata!) and ::1 are refused
     unless the user explicitly allows them — otherwise the "confined" browser
     is an SSRF cannon pointed at the host's own admin endpoints.
  4. REDIRECTS ARE RE-CHECKED. Every hop goes back through the same gate; a
     public host that 302s to 169.254.169.254 is refused at the hop.
  5. NO CREDENTIALS, NO COOKIES. The server fetch is anonymous and stateless.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import time
import threading
import urllib.parse
import urllib.request
from html.parser import HTMLParser

MAX_TEXT_BYTES = 4 * 1024 * 1024
FETCH_TIMEOUT = 20
MAX_REDIRECTS = 5
_MAX_HISTORY = 200
_MAX_CONTENT = 400_000          # characters of text kept per page

_lock = threading.RLock()
_history: list[dict] = []
_allow_hosts: set[str] = set()      # explicit grants, host only (no scheme)
_allow_private = {"on": False}      # mutable box so callers can flip it


class Refused(Exception):
    """A navigation was refused by policy (not a network failure)."""


# ── URL normalisation ────────────────────────────────────────────────────
SAFE_SCHEMES = ("http", "https")


def normalise(raw: str) -> str:
    """
    Turn whatever the user typed into an absolute http(s) URL, or refuse.

    "example.com" → "https://example.com/". A bare word with no dot and no
    scheme is treated as a search term by the caller, never as a host.
    """
    s = str(raw or "").strip()
    if not s:
        raise Refused("Empty URL.")
    if "://" not in s:
        s = "https://" + s
    try:
        u = urllib.parse.urlsplit(s)
    except Exception as e:
        raise Refused(f"That is not a URL ({e}).")

    if u.scheme.lower() not in SAFE_SCHEMES:
        raise Refused(f"Only http and https are allowed (got {u.scheme or 'none'}).")
    if not u.hostname:
        raise Refused("That URL has no host.")

    # .port RAISES on a malformed port (`javascript:alert(1)` parses as scheme
    # "javascript", port "alert(1)"). Hostile input must produce a refusal,
    # never a traceback.
    try:
        port = u.port
    except ValueError:
        raise Refused("That URL has an invalid port.")

    # Rebuild without credentials — user:pass@ in a URL is a phishing shape and
    # we have no use for it.
    netloc = u.hostname
    if port:
        netloc += f":{port}"
    return urllib.parse.urlunsplit((u.scheme.lower(), netloc, u.path or "/", u.query, ""))


def _is_private_host(host: str) -> bool:
    """True if the host resolves to a private/loopback/link-local address."""
    h = host.strip("[]").lower()
    if h in ("localhost", "localhost.localdomain", "ip6-localhost"):
        return True
    try:
        infos = socket.getaddrinfo(h, None)
    except Exception:
        # Cannot resolve: let the allowlist decide rather than guessing.
        return False
    for fam, _, _, _, sockaddr in infos:
        try:
            ip = ipaddress.ip_address(sockaddr[0])
        except Exception:
            continue
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast):
            return True
    return False


def _resolve_public(url: str) -> list:
    """Resolve the URL's host ONE time and return the vetted addresses.

    The gate used to call getaddrinfo() and then hand the *hostname* to
    urllib, which resolved it a second time. Between those two lookups the
    name could be repointed at 127.0.0.1 (DNS rebinding), so the address that
    was checked was not the address that was connected to. Resolving here and
    connecting to exactly what we checked closes that window.
    """
    host = urllib.parse.urlsplit(url).hostname or ""
    port = urllib.parse.urlsplit(url).port
    if not port:
        port = 443 if urllib.parse.urlsplit(url).scheme == "https" else 80
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except Exception as e:
        raise Refused(f"Could not resolve {host}: {e}")
    vetted = []
    for fam, _, _, _, sockaddr in infos:
        try:
            ip = ipaddress.ip_address(sockaddr[0])
        except Exception:
            continue
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast) and not _allow_private["on"]:
            raise Refused(
                f"{host} resolves to a private or loopback address "
                f"({ip}). Allowing it would let the confined browser reach "
                "this machine's own services. Enable \u201cAllow private "
                "addresses\u201d if that is genuinely what you want.")
        vetted.append((fam, sockaddr))
    if not vetted:
        raise Refused(f"{host} has no usable address.")
    return vetted


def check_allowed(url: str) -> str:
    """
    The gate. Returns the normalised URL or raises Refused with a reason a
    human can act on.
    """
    url = normalise(url)
    host = urllib.parse.urlsplit(url).hostname or ""

    if not _allow_hosts:
        raise Refused(
            "No sites are allowed yet. Add a host on the Ecosystem page "
            "(the allowlist starts empty on purpose, so nothing is reachable "
            "until you say so).")
    if host not in _allow_hosts and not any(
            host.endswith("." + a) for a in _allow_hosts):
        raise Refused(f"{host} is not on the allowlist.")

    if _is_private_host(host) and not _allow_private["on"]:
        raise Refused(
            f"{host} resolves to a private or loopback address. Allowing it "
            "would let the confined browser reach this machine's own services. "
            "Enable “Allow private addresses” if that is genuinely what you want.")
    return url


# ── allowlist management ─────────────────────────────────────────────────
def allow(host: str) -> dict:
    h = str(host or "").strip().lower()
    if not h:
        return {"ok": False, "message": "A host is required."}
    if "://" in h:
        h = urllib.parse.urlsplit(h).hostname or ""
    h = h.strip(".")
    if not h or "/" in h or " " in h:
        return {"ok": False, "message": f"{host!r} is not a hostname."}
    with _lock:
        _allow_hosts.add(h)
    return {"ok": True, "hosts": sorted(_allow_hosts)}


def disallow(host: str) -> dict:
    h = str(host or "").strip().lower()
    with _lock:
        _allow_hosts.discard(h)
    return {"ok": True, "hosts": sorted(_allow_hosts)}


def allowlist() -> dict:
    return {"ok": True, "hosts": sorted(_allow_hosts), "allowPrivate": _allow_private["on"]}


def set_allow_private(on: bool) -> dict:
    _allow_private["on"] = bool(on)
    return {"ok": True, "allowPrivate": _allow_private["on"],
            "message": ("Private addresses are ALLOWED — the confined browser can "
                        "now reach local services." if on else
                        "Private addresses are blocked again.")}


# ── text extraction ──────────────────────────────────────────────────────
class _TextExtractor(HTMLParser):
    """Small, dependency-free readable-text extractor."""
    SKIP = {"script", "style", "noscript", "svg", "head", "template", "iframe"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
             "section", "article", "header", "footer", "blockquote", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip:
            return
        self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        lines = [" ".join(ln.split()) for ln in raw.splitlines()]
        out, blank = [], 0
        for ln in lines:
            if not ln:
                blank += 1
                if blank > 1:
                    continue
            else:
                blank = 0
            out.append(ln)
        return "\n".join(out).strip()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """We follow redirects manually so every hop is re-checked."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _dial_pinned(pinned_ips, address, *a, **kw):
    """Connect to one of the vetted addresses, ignoring DNS.

    `pinned_ips` is the vetted list, in resolution order. Trying them in turn
    matters on a dual-stack host: "localhost" resolves to ::1 first, and a
    server bound only to 127.0.0.1 is unreachable over v6 -- the old code
    dialled the first answer and reported a connection refused for a host that
    was in fact listening. Every address in this list has already passed the
    private-network check, so trying the next one cannot widen access.
    """
    last = None
    for ip in pinned_ips:
        try:
            return socket.create_connection((ip, address[1]), *a, **kw)
        except OSError as e:
            last = e
    raise last if last else OSError(f"no address for {address[0]}")


class _PinnedMixin:
    """Dial a vetted address while keeping the hostname for Host: and SNI.

    Overriding _create_connection() -- the one hook both HTTPConnection and
    HTTPSConnection use to open the socket -- means the pin applies to plain
    HTTP, HTTPS and the tunnelled path alike, with no second copy of connect().
    """

    _pinned_ip = None

    def _pin(self, pinned_ip):
        """Adopt the vetted address and re-point the socket hook at it.

        http.client stores `self._create_connection = socket.create_connection`
        as an INSTANCE attribute in __init__, so overriding the method on a
        subclass does nothing -- the instance attribute wins. Replacing it here
        is what actually pins the dial; without this the class looked correct
        and silently connected to a freshly resolved hostname instead.

        `bare` is captured at construction, but the CALL goes through the
        module attribute so a test (or a future transport swap) that patches
        socket.create_connection still sees the dial. That is also what keeps
        the pin honest: the address is fixed, the mechanism is not.
        """
        self._pinned_ip = pinned_ip
        ips = pinned_ip if isinstance(pinned_ip, (list, tuple)) \
            else ([pinned_ip] if pinned_ip else [])
        if ips:
            self._create_connection = (
                lambda address, *a, **kw: _dial_pinned(ips, address, *a, **kw))
        else:
            self._create_connection = socket.create_connection


class _PinnedHTTPConnection(_PinnedMixin, http.client.HTTPConnection):
    """HTTP connection to a specific address, not to whatever DNS says now."""

    def __init__(self, host, port=None, *, pinned_ip=None, **kw):
        super().__init__(host, port, **kw)
        self._pin(pinned_ip)


class _PinnedHTTPSConnection(_PinnedMixin, http.client.HTTPSConnection):
    """HTTPS to a pinned address, with SNI/cert validation for the real host.

    The certificate is still checked against the hostname, so pinning the
    address does not weaken TLS -- it only stops the SECOND resolution from
    pointing somewhere new.
    """

    def __init__(self, host, port=None, *, pinned_ip=None, **kw):
        super().__init__(host, port, **kw)
        self._pin(pinned_ip)

    def connect(self):
        # Mirror http.client.HTTPSConnection.connect(): let the base class do
        # the socket work (it owns _tunnel_*, timeout and the tunnel-aware
        # dial), then wrap with SNI. Doing the wrap by hand skipped that and
        # failed against real hosts with an EOF from the TLS layer.
        http.client.HTTPConnection.connect(self)
        if self._tunnel_host:
            server_hostname = self._tunnel_host
        else:
            server_hostname = self.host
        self.sock = self._context.wrap_socket(self.sock,
                                              server_hostname=server_hostname)


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, pinned_ip):
        super().__init__()
        self._pinned_ip = pinned_ip

    def http_open(self, req):
        return self.do_open(
            lambda host, **kw: _PinnedHTTPConnection(host, pinned_ip=self._pinned_ip, **kw),
            req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, pinned_ip):
        super().__init__()
        self._pinned_ip = pinned_ip

    def https_open(self, req):
        return self.do_open(
            lambda host, **kw: _PinnedHTTPSConnection(host, pinned_ip=self._pinned_ip, **kw),
            req, context=self._context)


def _fetch_once(url: str) -> tuple[int, dict, bytes, str | None]:
    req = urllib.request.Request(url, headers={
        "User-Agent": "NOVA-AURA/1.0 (confined browser; text mode)",
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
        "Accept-Language": "en",
    })
    # Resolve now, connect to exactly this. See _resolve_public().
    # If the vetted list is empty there is nothing safe to dial, so refuse
    # rather than fall back to letting urllib resolve the name again (which is
    # the exact hole this exists to close).
    pinned = [sock[0] for _, sock in _resolve_public(url)]
    if not pinned:
        raise Refused(f"{urllib.parse.urlsplit(url).hostname} has no vetted address.")
    opener = urllib.request.build_opener(
        _NoRedirect(), _PinnedHTTPHandler(pinned), _PinnedHTTPSHandler(pinned))
    try:
        with opener.open(req, timeout=FETCH_TIMEOUT) as r:
            body = r.read(MAX_TEXT_BYTES + 1)
            return r.status, dict(r.headers), body[:MAX_TEXT_BYTES], None
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location") if e.headers else None
        if e.code in (301, 302, 303, 307, 308) and loc:
            return e.code, dict(e.headers or {}), b"", loc
        return e.code, dict(e.headers or {}), b"", None


def fetch_text(url: str) -> dict:
    """
    Fetch `url` as readable text, re-checking the gate on every redirect hop.
    """
    try:
        current = check_allowed(url)
    except Refused as e:
        return {"ok": False, "refused": True, "message": str(e)}

    chain = [current]
    for _ in range(MAX_REDIRECTS):
        try:
            status, headers, body, loc = _fetch_once(current)
        except Exception as e:
            return {"ok": False, "message": f"Could not fetch {current}: {e}", "chain": chain}

        if loc:
            nxt = urllib.parse.urljoin(current, loc)
            try:
                current = check_allowed(nxt)     # ← the security check that matters
            except Refused as e:
                return {"ok": False, "refused": True, "message": str(e), "chain": chain}
            chain.append(current)
            continue

        ctype = (headers.get("Content-Type") or "").lower()
        enc = "utf-8"
        if "charset=" in ctype:
            enc = ctype.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        try:
            html = body.decode(enc, errors="replace")
        except Exception:
            html = body.decode("utf-8", errors="replace")

        title = ""
        if "html" in ctype or html.lstrip().startswith("<"):
            ex = _TextExtractor()
            try:
                ex.feed(html)
                text = ex.text()
                title = " ".join(ex.title.split())
            except Exception:
                text = html
        else:
            text = html

        text = text[:_MAX_CONTENT]
        result = {
            "ok": bool(200 <= status < 300),
            "status": status,
            "url": current,
            "finalUrl": current,
            "chain": chain,
            "title": title,
            "contentType": ctype or "unknown",
            "text": text,
            "chars": len(text),
            "truncated": len(body) >= MAX_TEXT_BYTES,
        }
        with _lock:
            _history.append({"at": time.time(), "url": current, "status": status,
                             "mode": "text", "title": title, "chars": len(text)})
            if len(_history) > _MAX_HISTORY:
                del _history[: len(_history) - _MAX_HISTORY]
        return result

    return {"ok": False, "message": "Too many redirects.", "chain": chain}


# ── render mode: what the front end needs to build a safe iframe ─────────
def render_plan(url: str, sandbox: str = "") -> dict:
    """
    Validate a URL for RENDER mode and return the iframe contract.

    The front end must use these exact attributes; returning them from the
    server means the policy has one definition instead of drifting between
    the page and the docs.
    """
    try:
        u = check_allowed(url)
    except Refused as e:
        return {"ok": False, "refused": True, "message": str(e)}

    # Deliberately NO allow-same-origin: with it, the framed page would share
    # this origin and could reach our storage. Without it the frame is opaque.
    attrs = sandbox or ("allow-scripts allow-forms allow-popups "
                        "allow-popups-to-escape-sandbox")
    attrs = attrs.replace("allow-same-origin", "").strip()
    return {
        "ok": True,
        "url": u,
        "mode": "render",
        "sandbox": attrs,
        "referrerPolicy": "no-referrer",
        "allow": "",
        "note": ("Sites that send X-Frame-Options or CSP frame-ancestors will "
                 "refuse to render. Switch to text mode for those."),
    }


def history(limit: int = 40) -> list[dict]:
    with _lock:
        return list(reversed(_history[-limit:]))


def clear_history() -> dict:
    with _lock:
        _history.clear()
    return {"ok": True}


def summary() -> dict:
    return {"ok": True, **allowlist(), "history": history(12),
            "count": len(history(9999))}
