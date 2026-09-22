"""
AURA :: OSINT transports — the ONLY module that speaks to sources.
===============================================================
dispatch(source, target, target_type, ctx) → payload dict.

Kinds: api (one templated request) · direct_fetch (GET a URL) ·
technique (per-source adapter below) · local (in-process pipeline).

ctx = {"run_id", "authorized_active": bool, "auth_text": str|None,
       "depth": "scan"|"deep"}. Every HTTP hop goes through Safe Fetch.
"""

import base64
import hashlib
import json
import os
import re
import socket
import ssl
import urllib.parse

from server.osint import safefetch

_MISSING = object()


def get_credential(vault_key):
    if not vault_key:
        return None
    try:
        from persistence import vault as _vault_mod
        key = _vault_mod.credential_vault.get_key(vault_key)
        return key or None
    except Exception:
        return None


def _q(target):
    return urllib.parse.quote(str(target or ""), safe="")


def dispatch(source, target, target_type, ctx):
    kind = source.get("kind")
    if kind == "api":
        return api_call(source, target, target_type, ctx)
    if kind == "direct_fetch":
        return direct_fetch(source, target, ctx)
    if kind == "local":
        return local_call(source, target, target_type, ctx)
    if kind == "technique":
        fn = TECHNIQUES.get(source.get("id"))
        if fn is None:
            raise safefetch.Refused("no technique adapter for '%s'" % source.get("id"))
        return fn(source, target, target_type, ctx)
    raise safefetch.Refused("unknown source kind '%s'" % kind)


# ── generic api (one templated request) ────────────────────────────────────
def api_call(source, target, target_type, ctx):
    endpoint = (source.get("endpoint") or "").replace("{target}", _q(target))
    if "{key}" in endpoint or (source.get("body_template") or "").find("{key}") >= 0:
        key = get_credential(source.get("vault_key"))
        if not key:
            raise safefetch.Refused("credential-missing: configure '%s' in Keys & Spend"
                                    % source.get("vault_key"))
        endpoint = endpoint.replace("{key}", _q(key))
    headers = {}
    style = source.get("auth_style") or "header"
    param = source.get("auth_param")
    if style in ("header", "bearer") and param:
        key = get_credential(source.get("vault_key"))
        if not key and style == "bearer" and source["auth"] == "api_key":
            raise safefetch.Refused("credential-missing: configure '%s'"
                                    % source.get("vault_key"))
        if key:
            headers[param] = ("Bearer " + key) if style == "bearer" else key
    elif style == "bearer_optional" and param:
        key = get_credential(source.get("vault_key"))
        if key:
            headers[param] = "Bearer " + key
    method = (source.get("method") or "GET").upper()
    if method == "POST":
        template = source.get("body_template") or ""
        key = get_credential(source.get("vault_key")) or ""
        body = template.replace("{target}", str(target)).replace("{key}", key)
        if source.get("body_kind") == "form":
            # form templates substitute raw then re-encode safely per-field
            parts = []
            for chunk in body.split("&"):
                if "=" in chunk:
                    k, v = chunk.split("=", 1)
                    parts.append(k + "=" + urllib.parse.quote(v, safe=""))
                else:
                    parts.append(chunk)
            body = "&".join(parts)
            ctype = "application/x-www-form-urlencoded"
        else:
            ctype = "application/json"
        resp = safefetch.post(endpoint, body, content_type=ctype,
                              max_bytes=int(source.get("max_bytes") or 1048576),
                              timeout_s=int(source.get("timeout_s") or 12),
                              headers=headers)
    else:
        resp = safefetch.get(endpoint,
                             max_bytes=int(source.get("max_bytes") or 1048576),
                             timeout_s=int(source.get("timeout_s") or 12),
                             headers=headers)
    return _as_payload(source, resp)


def _as_payload(source, resp):
    ctype = (resp.get("content_type") or "").lower()
    body = resp.get("body") or b""
    data = None
    if "json" in ctype:
        try:
            data = json.loads(body.decode("utf-8", "replace"))
        except Exception:
            data = {"_raw": body[:2000].decode("utf-8", "replace")}
    else:
        data = {"_raw": body[:20000].decode("utf-8", "replace")}
    return {"status": resp.get("status"), "url": resp.get("url"),
            "content_type": ctype, "data": data}


def direct_fetch(source, target, ctx):
    url = str(target or "").strip()
    if not url.startswith(("http://", "https://")):
        raise safefetch.Refused("direct_fetch needs an http(s) URL")
    resp = safefetch.get(url, max_bytes=int(source.get("max_bytes") or 1048576),
                         timeout_s=int(source.get("timeout_s") or 12))
    return _as_payload(source, resp)


def local_call(source, target, target_type, ctx):
    if source.get("id") == "web_search":
        from server import websearch
        depth = "read" if (ctx or {}).get("depth") == "deep" else "snippets"
        res = websearch.research(str(target or ""), depth,
                                 max_results=6, read_count=3)
        if not res.get("ok"):
            raise safefetch.SoftError(res.get("message") or "web research failed")
        return {"status": 200, "url": "local:websearch", "content_type": "application/json",
                "data": res}
    raise safefetch.Refused("no local adapter for '%s'" % source.get("id"))


# ── technique adapters ─────────────────────────────────────────────────────
def _t_rdap(source, target, target_type, ctx):
    t = str(target or "").strip()
    if target_type == "ip":
        url = "https://rdap.org/ip/%s" % _q(t)
    elif target_type == "asn":
        url = "https://rdap.org/autnum/%s" % _q(re.sub(r"(?i)^as", "", t))
    else:
        url = "https://rdap.org/domain/%s" % _q(t.lower())
    resp = safefetch.get(url, max_bytes=262144, timeout_s=12)
    return _as_payload(source, resp)


_WHOIS_TLD = {"com": "whois.verisign-grs.com", "net": "whois.verisign-grs.com",
              "org": "whois.pir.org", "io": "whois.nic.io", "ai": "whois.nic.ai",
              "dev": "whois.nic.google", "app": "whois.nic.google",
              "uk": "whois.nic.uk", "in": "whois.registry.in"}


def _whois_query(server, query, timeout_s=10):
    sock = socket.create_connection((server, 43), timeout=timeout_s)
    try:
        sock.settimeout(timeout_s)
        sock.sendall((query + "\r\n").encode("utf-8", "replace"))
        chunks = []
        total = 0
        while True:
            b = sock.recv(65536)
            if not b:
                break
            chunks.append(b)
            total += len(b)
            if total > 131072:
                break
        return b"".join(chunks).decode("utf-8", "replace")
    finally:
        try:
            sock.close()
        except Exception:
            pass


def _t_whois(source, target, target_type, ctx):
    t = str(target or "").strip().lower()
    if target_type == "ip":
        server = "whois.arin.net"
    else:
        tld = t.rsplit(".", 1)[-1] if "." in t else ""
        server = _WHOIS_TLD.get(tld, "whois.iana.org")
    try:
        text = _whois_query(server, t)
    except (socket.timeout, TimeoutError, OSError) as e:
        raise safefetch.SoftError("whois %s unreachable: %s" % (server, e))
    referral = None
    m = re.search(r"(?im)^\s*whois\s*server\s*:\s*(\S+)", text)
    if m and m.group(1).lower() != server.lower():
        referral = m.group(1).strip()
        try:
            text += "\n\n── referral %s ──\n" % referral + _whois_query(referral, t)
        except Exception as e:
            text += "\n[referral %s failed: %s]" % (referral, e)
    return {"status": 200, "url": "whois://%s/%s" % (server, t),
            "content_type": "text/plain",
            "data": {"_raw": text[:20000], "server": server, "referral": referral}}


def _doh(base, target):
    out = {}
    for qtype in ("A", "AAAA", "MX", "TXT", "NS", "CNAME", "SOA"):
        url = "%s?name=%s&type=%s" % (base, _q(target), qtype)
        try:
            resp = safefetch.get(url, max_bytes=65536, timeout_s=10,
                                 headers={"Accept": "application/dns-json"})
            out[qtype] = json.loads(resp["body"].decode("utf-8", "replace"))
        except safefetch.RateLimited:
            raise
        except Exception as e:
            out[qtype] = {"_error": "%s: %s" % (type(e).__name__, e)}
    return out


def _t_doh_cf(source, target, target_type, ctx):
    return {"status": 200, "url": "doh://cloudflare-dns.com/%s" % target,
            "content_type": "application/json",
            "data": _doh("https://cloudflare-dns.com/dns-query", str(target).strip().lower())}


def _t_doh_google(source, target, target_type, ctx):
    return {"status": 200, "url": "doh://dns.google/%s" % target,
            "content_type": "application/json",
            "data": _doh("https://dns.google/resolve", str(target).strip().lower())}


def _t_bgpview(source, target, target_type, ctx):
    t = str(target or "").strip()
    if target_type == "asn":
        url = "https://api.bgpview.io/asn/%s" % _q(re.sub(r"(?i)^as", "", t))
    elif target_type == "cidr":
        url = "https://api.bgpview.io/prefix/%s" % _q(t)
    else:
        url = "https://api.bgpview.io/ip/%s" % _q(t)
    return _as_payload(source, safefetch.get(url, max_bytes=262144, timeout_s=12))


def _t_virustotal(source, target, target_type, ctx):
    key = get_credential(source.get("vault_key"))
    if not key:
        raise safefetch.Refused("credential-missing: configure 'osint_virustotal'")
    t = str(target or "").strip()
    if target_type == "ip":
        url = "https://www.virustotal.com/api/v3/ip_addresses/%s" % _q(t)
    elif target_type == "url":
        uid = base64.urlsafe_b64encode(t.encode()).decode().rstrip("=")
        url = "https://www.virustotal.com/api/v3/urls/%s" % uid
    else:
        url = "https://www.virustotal.com/api/v3/domains/%s" % _q(t.lower())
    return _as_payload(source, safefetch.get(url, max_bytes=262144, timeout_s=12,
                                             headers={"x-apikey": key}))


def _t_gravatar(source, target, target_type, ctx):
    digest = hashlib.md5(str(target or "").strip().lower().encode()).hexdigest()
    try:
        safefetch.get("https://gravatar.com/avatar/%s?d=404" % digest,
                      max_bytes=1024, timeout_s=10, allow_ct=("image/",))
        return {"status": 200, "url": "gravatar:exists", "content_type": "application/json",
                "data": {"exists": True, "md5": digest}}
    except safefetch.SoftError as e:
        if e.status == 404:
            return {"status": 200, "url": "gravatar:absent", "content_type": "application/json",
                    "data": {"exists": False, "md5": digest}}
        raise


_PROFILE_SITES = (
    ("GitHub", "https://github.com/{u}"),
    ("X", "https://x.com/{u}"),
    ("Instagram", "https://www.instagram.com/{u}/"),
    ("Reddit", "https://www.reddit.com/user/{u}/"),
    ("Medium", "https://medium.com/@{u}"),
    ("YouTube", "https://www.youtube.com/@{u}"),
    ("TikTok", "https://www.tiktok.com/@{u}"),
    ("GitLab", "https://gitlab.com/{u}"),
    ("Twitch", "https://www.twitch.tv/{u}"),
    ("DEV", "https://dev.to/{u}"),
    ("npm", "https://www.npmjs.com/~{u}"),
    ("PyPI", "https://pypi.org/user/{u}/"),
    ("Telegram", "https://t.me/{u}"),
    ("Bluesky", "https://bsky.app/profile/{u}"),
)
_ROBOTS_CACHE = {}


def _robots_allows(url):
    host = urllib.parse.urlparse(url).hostname or ""
    if host in _ROBOTS_CACHE:
        return _ROBOTS_CACHE[host]
    allow = True
    try:
        resp = safefetch.get("https://%s/robots.txt" % host, max_bytes=65536, timeout_s=8)
        txt = resp["body"].decode("utf-8", "replace")
        # crude but honest: a global-agent block with bare "Disallow: /" → skip host
        blocks = re.split(r"(?im)^user-agent:\s*", txt)
        for b in blocks[1:]:
            agent = b.split("\n", 1)[0].strip()
            if agent == "*":
                dis = re.findall(r"(?im)^disallow:\s*(\S*)", b.split("user-agent:")[0])
                if "/" in [d.strip() for d in dis]:
                    allow = False
    except Exception:
        allow = True  # no robots file = allowed
    _ROBOTS_CACHE[host] = allow
    return allow


def _t_username(source, target, target_type, ctx):
    u = str(target or "").strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", u):
        raise safefetch.Refused("not a plausible handle")
    results = []
    for name, template in _PROFILE_SITES:
        url = template.format(u=urllib.parse.quote(u, safe=""))
        if not _robots_allows(url):
            results.append({"site": name, "url": url, "state": "skipped",
                            "note": "robots.txt disallows"})
            continue
        try:
            resp = safefetch.get(url, max_bytes=65536, timeout_s=10)
            state = "exists" if resp.get("status") == 200 else "unknown"
            results.append({"site": name, "url": resp.get("url") or url, "state": state})
        except safefetch.SoftError as e:
            if e.status == 404:
                results.append({"site": name, "url": url, "state": "absent"})
            elif e.status in (403, 429):
                results.append({"site": name, "url": url, "state": "inconclusive",
                                "note": "HTTP %s (bot-walled)" % e.status})
            else:
                results.append({"site": name, "url": url, "state": "unknown",
                                "note": str(e)[:120]})
    return {"status": 200, "url": "technique:username_profiles",
            "content_type": "application/json", "data": {"handle": u, "sites": results}}


_TECH_MARKERS = (
    ("WordPress", ("wp-content", "wp-includes")),
    ("Next.js", ("__NEXT_DATA__", "_next/static")),
    ("React", ("react", "__REACT")),
    ("Angular", ("ng-version",)),
    ("Drupal", ("sites/default/files", "drupalSettings")),
    ("Joomla", ("media/jui",)),
    ("Shopify", ("cdn.shopify.com",)),
    ("Cloudflare", ("cf-ray", "__cf_bm")),
    ("nginx", ("server: nginx",)),
    ("Apache", ("server: apache",)),
)


def _t_fingerprint(source, target, target_type, ctx):
    t = str(target or "").strip()
    host = urllib.parse.urlparse(t if "://" in t else "https://" + t).hostname or t
    resp = None
    last_err = None
    for scheme in ("https", "http"):
        try:
            resp = safefetch.get("%s://%s/" % (scheme, host), max_bytes=262144,
                                 timeout_s=12)
            break
        except Exception as e:
            last_err = e
    if resp is None:
        raise safefetch.SoftError("fetch failed: %s" % last_err)
    body = (resp.get("body") or b"")[:262144].decode("utf-8", "replace")
    headers = resp.get("headers") or {}
    tech = []
    blob = (body + "\nserver: " + headers.get("server", "")).lower()
    for name, markers in _TECH_MARKERS:
        if any(m.lower() in blob for m in markers):
            tech.append(name)
    gen = re.search(r'''(?i)<meta\s+name=["']generator["']\s+content=["']([^"']+)''', body)
    cert = {}
    try:
        raw = socket.create_connection((host, 443), timeout=8)
        tls = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        try:
            c = tls.getpeercert() or {}
            cert = {"subject": c.get("subject"), "issuer": c.get("issuer"),
                    "notAfter": c.get("notAfter")}
        finally:
            try:
                tls.close()
            except Exception:
                pass
    except Exception as e:
        cert = {"_error": "%s" % e}
    return {"status": 200, "url": resp.get("url"), "content_type": "application/json",
            "data": {"host": host, "final_url": resp.get("url"),
                     "status": resp.get("status"),
                     "server_header": headers.get("server"),
                     "generator": gen.group(1)[:120] if gen else None,
                     "tech_markers": tech, "cert": cert}}


def _t_bing_visual(source, target, target_type, ctx):
    key = get_credential(source.get("vault_key"))
    if not key:
        raise safefetch.Refused("credential-missing: configure 'osint_bing'")
    ref = str(target or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", ref):
        raise safefetch.Refused("bad image_ref")
    qdir = safefetch.quarantine_dir()
    cands = [f for f in os.listdir(qdir) if ref in f] if os.path.isdir(qdir) else []
    if not cands:
        raise safefetch.Refused("image_ref not found in quarantine")
    with open(os.path.join(qdir, sorted(cands)[0]), "rb") as f:
        blob = f.read(10 * 1024 * 1024 + 1)
    if len(blob) > 10 * 1024 * 1024:
        raise safefetch.Refused("image exceeds 10 MB")
    import os as _os  # local alias (module has no os import at top by design)
    boundary = "----aura%s" % hashlib.md5(_os.urandom(16)).hexdigest()
    body = (("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"q.jpg\"\r\n"
             "Content-Type: application/octet-stream\r\n\r\n" % boundary).encode()
            + blob + ("\r\n--%s--\r\n" % boundary).encode())
    resp = safefetch.post("https://api.bing.microsoft.com/v7.0/images/visualsearch?mkt=en-us",
                          body, content_type="multipart/form-data; boundary=%s" % boundary,
                          max_bytes=1048576, timeout_s=20,
                          headers={"Ocp-Apim-Subscription-Key": key})
    return _as_payload(source, resp)


def _active_guards(source_id, target, target_type, ctx):
    from server.osint import scope as _scope
    if not (ctx or {}).get("authorized_active"):
        raise safefetch.Refused("active probe '%s' needs a per-run written authorization"
                                % source_id)
    if not _scope.valid_auth_text((ctx or {}).get("auth_text"), target):
        raise safefetch.Refused("authorization text invalid for '%s'" % target)
    if target_type == "cidr":
        raise safefetch.Refused("active probes run on single hosts, not ranges")
    host = urllib.parse.urlparse(target if "://" in str(target) else "//" + str(target),
                                 scheme="x").hostname or str(target)
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        import ipaddress as _ip
        for info in infos:
            ip = _ip.ip_address(info[4][0])
            if ip.is_loopback or ip.is_private:
                if not _scope.owns_network_wording((ctx or {}).get("auth_text")):
                    raise safefetch.Refused(
                        "private/loopback target needs own-network wording in the authorization")
    except safefetch.Refused:
        raise
    except Exception:
        pass
    return host


_TOP_PORTS = (21, 22, 23, 25, 53, 80, 110, 143, 443, 465, 587, 993, 995, 1433,
              1521, 2049, 3000, 3306, 3389, 5000, 5432, 5900, 6379, 8000, 8080, 8443)


def _t_portscan(source, target, target_type, ctx):
    host = _active_guards("port_scan", target, target_type, ctx)
    opened = []
    for port in _TOP_PORTS:
        try:
            s = socket.create_connection((host, port), timeout=2)
            try:
                s.close()
            except Exception:
                pass
            opened.append(port)
        except Exception:
            pass
    return {"status": 200, "url": "technique:port_scan",
            "content_type": "application/json",
            "data": {"host": host, "open": opened, "scanned": len(_TOP_PORTS)}}


_DIR_WORDS = ("admin", "login", "dashboard", "api", "api-docs", "docs", "status",
              "health", "metrics", ".git/HEAD", ".env", "backup", "old", "test",
              "staging", "dev", "server-status", "phpinfo.php", "wp-admin",
              "wp-login.php", "sitemap.xml", "robots.txt", "crossdomain.xml")


def _t_direnum(source, target, target_type, ctx):
    host = _active_guards("dir_enum", target, target_type, ctx)
    base = "https://%s" % host
    try:
        safefetch.get(base + "/", max_bytes=4096, timeout_s=8)
    except Exception:
        base = "http://%s" % host
    hits = []
    for word in _DIR_WORDS:
        url = base + "/" + word
        try:
            resp = safefetch.get(url, max_bytes=4096, timeout_s=8)
            if resp.get("status") == 200:
                hits.append({"path": "/" + word, "status": 200})
        except safefetch.SoftError as e:
            if e.status in (301, 302, 401, 403):
                hits.append({"path": "/" + word, "status": e.status})
        except Exception:
            pass
    return {"status": 200, "url": "technique:dir_enum",
            "content_type": "application/json",
            "data": {"host": host, "base": base, "hits": hits,
                     "tried": len(_DIR_WORDS)}}


TECHNIQUES = {
    "rdap": _t_rdap,
    "whois_tcp43": _t_whois,
    "doh_cloudflare": _t_doh_cf,
    "doh_google": _t_doh_google,
    "bgpview": _t_bgpview,
    "virustotal": _t_virustotal,
    "gravatar": _t_gravatar,
    "username_profiles": _t_username,
    "http_fingerprint": _t_fingerprint,
    "bing_visual": _t_bing_visual,
    "port_scan": _t_portscan,
    "dir_enum": _t_direnum,
}
