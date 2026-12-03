"""
AURA :: OSINT normalize — redact first, extract second.
========================================================
Every string that reaches storage passes sanitize(): phone/street/ID
patterns are redacted, secret values are masked. Extractors turn raw
payloads into evidence dicts + link intents + timeline dates.

Evidence dict: {source, upstream?, entity_type, entity_key, display,
attributes{}, value, raw_ref, confidence, stance?, event_date?, event_title?}
Link intent: {"rel", "a": (type,key), "b": (type,key), "via": evidence_index}
"""

import calendar
import re
import time

# ── PII redaction ──────────────────────────────────────────────────────────
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_STREET_RE = re.compile(
    r"\b\d{1,5}\s+(?:[A-Z][a-z]+\.?\s+){1,4}"
    r"(Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Lane|Ln\.?|Drive|Dr\.?"
    r"|Court|Ct\.?|Circle|Cir\.?|Parkway|Pkwy|Terrace|Place|Pl\.?|Way|Highway|Hwy\.?)\b")
_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")

_SECRET_RES = (
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AKIA…••••"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{8,}"), "gh…••••"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{8,}"), "github_pat…••••"),
    (re.compile(r"xox[bap]-[A-Za-z0-9-]{8,}"), "xox…••••"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
     "[private key redacted]"),
    (re.compile(r"(?i)(api[_-]?key|apikey|secret|passwd|password|token)\s*[:=]\s*['\"]?([A-Za-z0-9_./-]{8,})['\"]?"),
     None),  # special-cased below (keep the name, mask the value)
    (re.compile(r"(mongodb(\+srv)?://[^:\s/]+:)[^@\s/]+@"), None),  # db url creds
)


def _mask_phone(m):
    digits = re.sub(r"\D", "", m.group(0))
    # require separators (bare digit runs are epochs/ids, not phones)
    if re.search(r"[\s().+-]", m.group(0)) and 7 <= len(digits) <= 15:
        return "[phone redacted]"
    return m.group(0)


def redact_pii(text):
    n = 0
    if not isinstance(text, str) or not text:
        return text, 0
    for rx, rep in ((_SSN_RE, "[id redacted]"), (_AADHAAR_RE, "[id redacted]"),
                    (_PAN_RE, "[id redacted]"), (_STREET_RE, "[street address redacted]")):
        text, k = rx.subn(rep, text)
        n += k
    text2, k = _PHONE_RE.subn(_mask_phone, text)
    n += text2.count("[phone redacted]") - text.count("[phone redacted]")
    return text2, n


def mask_secrets(text):
    n = 0
    if not isinstance(text, str) or not text:
        return text, 0
    for rx, rep in _SECRET_RES:
        if rep is not None:
            text, k = rx.subn(rep, text)
            n += k
    def _kv(m):
        return "%s=••••" % m.group(1)
    text, k = _SECRET_RES[5][0].subn(_kv, text)
    n += k
    text, k = _SECRET_RES[6][0].subn(lambda m: m.group(1) + "••••@", text)
    n += k
    return text, n


def sanitize(text):
    """(clean_text, redaction_count). Total function — never raises."""
    try:
        t1, a = redact_pii(text)
        t2, b = mask_secrets(t1)
        return t2, a + b
    except Exception:
        return "[unrenderable]", 1


def mask_target(target_type, target):
    t = str(target or "")[:200]
    if target_type == "email" and "@" in t:
        name, _, dom = t.partition("@")
        return (name[:1] + "***@" + dom) if name else "***@" + dom
    if target_type == "secret":
        return "[password-prefix — never stored]"
    return t


# ── evidence helpers ───────────────────────────────────────────────────────
def mk(source, etype, ekey, display, value, raw_ref, confidence,
       upstream=None, attributes=None, stance="supports",
       event_date=None, event_title=None):
    return {"source": source, "upstream": upstream, "entity_type": etype,
            "entity_key": ekey, "display": display,
            "attributes": attributes or {}, "value": value, "raw_ref": raw_ref,
            "confidence": max(0.0, min(1.0, float(confidence))),
            "stance": stance, "event_date": event_date,
            "event_title": event_title}


def _parse_date(s):
    """Best-effort → epoch seconds or None. Never raises."""
    if s is None:
        return None
    if isinstance(s, (int, float)) and 946684800 < s < 4102444800:
        return int(s)
    if not isinstance(s, str):
        return None
    s = s.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%f",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d",
                "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d, %Y"):
        try:
            return calendar.timegm(time.strptime(s[:len(fmt) + 4].strip(), fmt))
        except Exception:
            pass
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?", s)  # CDX stamp
    if m:
        try:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            hh = int(m.group(4) or 0)
            mi = int(m.group(5) or 0)
            ss = int(m.group(6) or 0)
            return calendar.timegm((y, mo, d, hh, mi, ss, 0, 0, 0))
        except Exception:
            return None
    m = re.search(r"\b(19|20)\d{2}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b", s)
    if m:
        try:
            return calendar.timegm(time.strptime(m.group(0), "%Y-%m-%d"))
        except Exception:
            return None
    return None


def _root(target_type, target):
    t = str(target or "")
    mapping = {"domain": "domain", "ip": "ip", "cidr": "cidr", "asn": "asn",
               "email": "email", "handle": "handle", "url": "url",
               "image_ref": "image", "claim_text": "claim", "secret": "email"}
    etype = mapping.get(target_type, "url")
    key = t.strip().lower()
    if etype in ("domain", "email", "handle"):
        key = key.lstrip("@")
    if target_type == "secret":
        return "email", "pw-prefix", "password check ·•••••"
    if target_type == "image_ref":
        return "image", key[:64] or "upload", "uploaded image"
    if target_type == "claim_text":
        return "claim", ("c%d" % abs(hash(key)))[:12], t[:80]
    return etype, key, t


# ── per-source extractors: (payload_data, root, target) → (evidences, links) ──
def _x_rdap(d, root, target):
    evs, links = [], []
    tld = str(target).rsplit(".", 1)[-1] if "." in str(target) else "ip"
    up = "registry:%s" % tld.lower()
    handle = d.get("handle")
    for ent in (d.get("entities") or []):
        roles = ent.get("roles") or []
        if "registrar" in roles:
            name = None
            for v in (ent.get("vcardArray") or [[], []])[1]:
                if v and v[0] == "fn":
                    name = v[3] if len(v) > 3 else None
            name = name or ent.get("handle") or "registrar"
            evs.append(mk("rdap", "registrar", str(name).lower(), str(name),
                          "registrar of %s" % target,
                          "RDAP %s → registrar %s" % (target, name), 0.9, up))
            links.append({"rel": "registered_via", "a": root[:2],
                          "b": ("registrar", str(name).lower()), "via": len(evs) - 1})
    for ev in (d.get("events") or []):
        if ev.get("eventAction") == "registration" and ev.get("eventDate"):
            when = _parse_date(ev.get("eventDate"))
            evs.append(mk("rdap", root[0], root[1], root[2],
                          "registered %s" % ev.get("eventDate"),
                          "RDAP %s → registration %s" % (target, ev.get("eventDate")),
                          0.9, up, event_date=when,
                          event_title="Registered: %s" % target))
    for ns in (d.get("nameservers") or [])[:8]:
        host = ns.get("ldhName")
        if host:
            evs.append(mk("rdap", "nameserver", str(host).lower(), str(host),
                          "nameserver of %s" % target,
                          "RDAP %s → NS %s" % (target, host), 0.9, up))
            links.append({"rel": "delegated_to", "a": root[:2],
                          "b": ("nameserver", str(host).lower()), "via": len(evs) - 1})
    if d.get("status"):
        evs.append(mk("rdap", root[0], root[1], root[2],
                      "status: %s" % ", ".join(d["status"][:6]),
                      "RDAP %s → %s" % (target, handle or "record"), 0.85, up))
    if not evs:
        evs.append(mk("rdap", root[0], root[1], root[2], "RDAP record present",
                      "RDAP %s → %s" % (target, handle or "record"), 0.7, up))
    return evs, links


def _x_whois(d, root, target):
    evs, links = [], []
    raw = d.get("_raw") or ""
    tld = str(target).rsplit(".", 1)[-1] if "." in str(target) else "ip"
    up = "registry:%s" % tld.lower()   # same upstream as RDAP → collapses (D5 §6)
    def grab(pat):
        m = re.search(pat, raw, re.IGNORECASE | re.MULTILINE)
        return m.group(1).strip()[:160] if m else None
    reg = grab(r"(?m)^\s*registrar\s*:\s*(.+)$")
    if reg:
        evs.append(mk("whois_tcp43", "registrar", reg.lower(), reg,
                      "registrar of %s" % target, "WHOIS %s → registrar" % target,
                      0.85, up))
        links.append({"rel": "registered_via", "a": root[:2],
                      "b": ("registrar", reg.lower()), "via": len(evs) - 1})
    created = grab(r"(?m)^\s*(creation\s*date|created|registered)\s*:\s*(.+)$")
    if created:
        evs.append(mk("whois_tcp43", root[0], root[1], root[2],
                      "registered %s" % created, "WHOIS %s → creation date" % target,
                      0.85, up, event_date=_parse_date(created),
                      event_title="Registered: %s" % target))
    for ns in sorted(set(re.findall(r"(?im)^\s*name\s*server\s*:\s*(\S+)", raw)))[:8]:
        evs.append(mk("whois_tcp43", "nameserver", ns.lower(), ns,
                      "nameserver of %s" % target, "WHOIS %s → NS" % target, 0.85, up))
        links.append({"rel": "delegated_to", "a": root[:2],
                      "b": ("nameserver", ns.lower()), "via": len(evs) - 1})
    org = grab(r"(?m)^\s*registrant\s*(organi[sz]ation)?\s*:\s*(.+)$")
    if org and "redacted" not in org.lower() and "privacy" not in org.lower():
        evs.append(mk("whois_tcp43", "organization", org.lower(), org,
                      "registrant org of %s" % target, "WHOIS %s → registrant" % target,
                      0.8, up))
    if not evs:
        evs.append(mk("whois_tcp43", root[0], root[1], root[2],
                      "WHOIS record present (%s)" % (d.get("server") or "?"),
                      "WHOIS %s" % target, 0.6, up))
    return evs, links


def _x_doh(source_id):
    def fn(d, root, target):
        evs, links = [], []
        up = "dns:%s" % str(target).lower()   # both DoH providers → one upstream
        ans = (d.get("A") or {}).get("Answer") or []
        for a in ans[:8]:
            ip = a.get("data")
            if ip:
                evs.append(mk(source_id, "ip", ip, ip, "A record of %s" % target,
                              "DNS A %s → %s" % (target, ip), 0.9, up))
                links.append({"rel": "resolves_to", "a": root[:2],
                              "b": ("ip", ip), "via": len(evs) - 1})
        for a in ((d.get("AAAA") or {}).get("Answer") or [])[:4]:
            ip = a.get("data")
            if ip:
                evs.append(mk(source_id, "ip", ip, ip, "AAAA record of %s" % target,
                              "DNS AAAA %s" % target, 0.9, up))
                links.append({"rel": "resolves_to", "a": root[:2],
                              "b": ("ip", ip), "via": len(evs) - 1})
        for a in ((d.get("MX") or {}).get("Answer") or [])[:6]:
            mx = (a.get("data") or "").split()[-1].rstrip(".")
            if mx:
                evs.append(mk(source_id, "mx_host", mx.lower(), mx,
                              "mail exchanger of %s" % target,
                              "DNS MX %s → %s" % (target, mx), 0.9, up))
                links.append({"rel": "mail_via", "a": root[:2],
                              "b": ("mx_host", mx.lower()), "via": len(evs) - 1})
        for a in ((d.get("TXT") or {}).get("Answer") or [])[:8]:
            txt = a.get("data") or ""
            kind = ("SPF" if "v=spf" in txt.lower()
                    else "DMARC" if "v=dmarc" in txt.lower() else "TXT")
            evs.append(mk(source_id, root[0], root[1], root[2],
                          "%s: %s" % (kind, txt[:160]),
                          "DNS TXT %s" % target, 0.9, up))
        for a in ((d.get("NS") or {}).get("Answer") or [])[:8]:
            ns = (a.get("data") or "").rstrip(".")
            if ns:
                evs.append(mk(source_id, "nameserver", ns.lower(), ns,
                              "nameserver of %s" % target,
                              "DNS NS %s" % target, 0.9, up))
                links.append({"rel": "delegated_to", "a": root[:2],
                              "b": ("nameserver", ns.lower()), "via": len(evs) - 1})
        for a in ((d.get("CNAME") or {}).get("Answer") or [])[:4]:
            cn = (a.get("data") or "").rstrip(".")
            if cn:
                evs.append(mk(source_id, "domain", cn.lower(), cn,
                              "alias of %s" % target, "DNS CNAME %s" % target, 0.9, up))
                links.append({"rel": "alias_of", "a": root[:2],
                              "b": ("domain", cn.lower()), "via": len(evs) - 1})
        if not evs:
            evs.append(mk(source_id, root[0], root[1], root[2],
                          "no DNS answers", "DNS %s → empty" % target, 0.5, up))
        return evs, links
    fn.__name__ = "doh_%s" % source_id
    return fn


def _x_crtsh(d, root, target):
    evs, links = [], []
    rows = d if isinstance(d, list) else []
    subs = set()
    for r in rows[:200]:
        for name in str((r or {}).get("name_value") or "").split("\n"):
            name = name.strip().lower().lstrip("*.")
            if name and name != str(target).lower() and name.endswith(str(target).lower()):
                subs.add(name)
    for s in sorted(subs)[:40]:
        evs.append(mk("crtsh", "subdomain", s, s, "in certificate transparency logs",
                      "crt.sh %s → %s" % (target, s), 0.9, "ct-logs"))
        links.append({"rel": "hosts", "a": root[:2], "b": ("subdomain", s),
                      "via": len(evs) - 1})
    for r in rows[:5]:
        nb = _parse_date((r or {}).get("not_before"))
        issuer = str((r or {}).get("issuer_name") or "?")[:80]
        evs.append(mk("crtsh", "certificate",
                      "%s|%s" % (target, (r or {}).get("id") or nb or "?"),
                      "cert for %s" % target,
                      "issued by %s" % issuer, "crt.sh %s → cert" % target,
                      0.9, "ct-logs", event_date=nb,
                      event_title="Certificate issued: %s" % target))
    if not evs:
        evs.append(mk("crtsh", root[0], root[1], root[2],
                      "no certificates in CT logs", "crt.sh %s → empty" % target,
                      0.6, "ct-logs"))
    return evs, links


def _x_bgpview(d, root, target):
    evs, links = [], []
    data = d.get("data") or {}
    for p in (data.get("prefixes") or [])[:6]:
        asn = (p.get("asn") or {}).get("asn")
        name = (p.get("asn") or {}).get("name") or (p.get("asn") or {}).get("description")
        pfx = p.get("prefix")
        if asn:
            key = "as%d" % asn
            evs.append(mk("bgpview", "asn", key, "AS%d %s" % (asn, name or ""),
                          "%s announced by AS%d" % (pfx or target, asn),
                          "BGPView %s" % target, 0.85, "bgpview"))
            links.append({"rel": "announced_by", "a": root[:2], "b": ("asn", key),
                          "via": len(evs) - 1})
    if not evs:
        evs.append(mk("bgpview", root[0], root[1], root[2],
                      "no routing data", "BGPView %s → empty" % target, 0.5, "bgpview"))
    return evs, links


def _scalar_ev(source, root, target, label, value, conf=0.7, upstream=None):
    return mk(source, root[0], root[1], root[2], "%s: %s" % (label, value),
              "%s %s" % (source, target), conf, upstream or source)


def _x_ipapi(d, root, target):
    evs = []
    if d.get("status") == "success":
        for k in ("org", "isp", "as"):
            if d.get(k):
                evs.append(_scalar_ev("ipapi", root, target, k, str(d[k])[:120], 0.75))
        if d.get("asn"):
            evs.append(mk("ipapi", "asn", str(d["asn"]).lower(), str(d["asn"]),
                          "ASN of %s" % target, "ip-api %s" % target, 0.75, "ip-api"))
    if not evs:
        evs.append(_scalar_ev("ipapi", root, target, "lookup",
                              d.get("message") or "no data", 0.4))
    return evs, []


def _x_abuseipdb(d, root, target):
    evs = []
    data = d.get("data") or {}
    score = data.get("abuseConfidenceScore")
    evs.append(_scalar_ev("abuseipdb", root, target, "abuse score",
                          "%s%% (%s reports)" % (score, data.get("totalReports", 0)),
                          0.7 if score is not None else 0.4))
    for k in ("usageType", "isp", "domain"):
        if data.get(k):
            evs.append(_scalar_ev("abuseipdb", root, target, k,
                                  str(data[k])[:120], 0.65))
    return evs, []


def _x_virustotal(d, root, target):
    evs = []
    attr = (d.get("data") or {}).get("attributes") or {}
    stats = attr.get("last_analysis_stats") or {}
    mal = stats.get("malicious", 0)
    evs.append(mk("virustotal", root[0], root[1], root[2],
                  "flagged by %d/%d engines" % (mal, sum(v for v in stats.values()
                                                         if isinstance(v, int))),
                  "VirusTotal %s" % target, 0.75, "virustotal",
                  stance=("contradicts" if False else "supports")))
    if attr.get("reputation") is not None:
        evs.append(_scalar_ev("virustotal", root, target, "reputation",
                              str(attr["reputation"]), 0.6))
    return evs, []


def _x_otx(d, root, target):
    evs = []
    pulses = ((d.get("pulse_info") or {}).get("pulses") or [])[:5]
    for p in pulses:
        evs.append(mk("otx", "threat_actor_ref",
                      "pulse:%s" % (p.get("id") or p.get("name") or "?"),
                      str(p.get("name") or "pulse")[:100],
                      "threat pulse mentions %s" % target, "OTX %s" % target,
                      0.6, "otx", event_date=_parse_date(p.get("created")),
                      event_title="Pulse: %s" % str(p.get("name") or "?")[:80]))
    if not evs:
        evs.append(_scalar_ev("otx", root, target, "pulses", "none found", 0.5))
    return evs, []


def _x_urlscan(d, root, target):
    evs = []
    for r in (d.get("results") or [])[:5]:
        task = r.get("task") or {}
        evs.append(mk("urlscan", "url", str(task.get("url") or r.get("_id") or "?")[:160],
                      str(task.get("url") or "scan")[:100],
                      "historical scan of %s" % target, "urlscan %s" % target,
                      0.65, "urlscan", event_date=_parse_date(task.get("time")),
                      event_title="Scan observed: %s" % target))
    if not evs:
        evs.append(_scalar_ev("urlscan", root, target, "scans", "none found", 0.5))
    return evs, []


def _x_safebrowsing(d, root, target):
    matches = d.get("matches") or []
    if matches:
        kinds = sorted({m.get("threatType", "?") for m in matches})
        return [mk("safebrowsing", root[0], root[1], root[2],
                   "FLAGGED: %s" % ", ".join(kinds),
                   "Safe Browsing %s" % target, 0.85, "safebrowsing")], []
    return [_scalar_ev("safebrowsing", root, target, "verdict", "no match (clean)", 0.7)], []


def _x_cdx(d, root, target):
    evs = []
    rows = d if isinstance(d, list) else []
    if rows and rows[0] and str(rows[0][0]).lower() == "urlkey":
        rows = rows[1:]
    for r in rows[:60]:
        if not isinstance(r, list) or len(r) < 3:
            continue
        url, ts = str(r[2])[:200], _parse_date(str(r[1]))
        evs.append(mk("wayback_cdx", "url", url, url[-90:],
                      "archived %s" % r[1], "CDX %s" % target, 0.8,
                      "web.archive.org", event_date=ts,
                      event_title="Archived: %s" % url[-80:]))
    if not evs:
        evs.append(_scalar_ev("wayback_cdx", root, target, "archived URLs",
                              "none found", 0.5, "web.archive.org"))
    return evs, []


def _x_code(source_id):
    def fn(d, root, target):
        evs = []
        items = []
        if source_id == "grepapp":
            for h in ((d.get("hits") or {}).get("hits") or [])[:10]:
                repo = ((h.get("repo") or {}).get("raw")) or ["?"]
                items.append(("%s/%s" % (repo[0] if isinstance(repo, list) else repo,
                                         ((h.get("path") or {}).get("raw") or ["?"])[0]
                                         if isinstance((h.get("path") or {}).get("raw"), list)
                                         else (h.get("path") or {}).get("raw")),
                              ((h.get("content") or {}).get("snippet")) or ""))
        else:
            for it in (d.get("items") or [])[:10]:
                items.append(("%s/%s" % ((it.get("repository") or {}).get("full_name", "?"),
                                         it.get("path", "?")), ""))
        for loc, snippet in items:
            masked, _ = mask_secrets(snippet or "")
            evs.append(mk(source_id, "url", loc[:200], loc[-100:],
                          "public code match (values masked)%s"
                          % (": %s" % masked[:160] if masked.strip() else ""),
                          "%s %s" % (source_id, target), 0.65, "public-code"))
        if not evs:
            evs.append(_scalar_ev(source_id, root, target, "matches",
                                  "none in public code", 0.5, "public-code"))
        return evs, []
    return fn


def _x_fingerprint(d, root, target):
    evs = []
    if d.get("server_header"):
        evs.append(_scalar_ev("http_fingerprint", root, target, "server",
                              str(d["server_header"])[:120], 0.7, "target:http"))
    for t in (d.get("tech_markers") or [])[:8]:
        evs.append(_scalar_ev("http_fingerprint", root, target, "tech", t, 0.6,
                              "target:http"))
    if d.get("generator"):
        evs.append(_scalar_ev("http_fingerprint", root, target, "generator",
                              str(d["generator"])[:120], 0.65, "target:http"))
    cert = d.get("cert") or {}
    if cert.get("notAfter"):
        evs.append(_scalar_ev("http_fingerprint", root, target, "tls valid until",
                              str(cert["notAfter"]), 0.75, "target:http"))
    if not evs:
        evs.append(_scalar_ev("http_fingerprint", root, target, "fetch",
                              d.get("status") or "no markers", 0.4, "target:http"))
    return evs, []


def _x_shodan(d, root, target):
    evs = []
    for k in ("org", "os"):
        if d.get(k):
            evs.append(_scalar_ev("shodan", root, target, k, str(d[k])[:120], 0.7))
    ports = d.get("ports") or []
    if ports:
        evs.append(_scalar_ev("shodan", root, target, "historical open ports",
                              ",".join(str(p) for p in ports[:20]), 0.7))
    for h in (d.get("hostnames") or [])[:6]:
        evs.append(mk("shodan", "domain", h.lower(), h, "hostname on %s" % target,
                      "Shodan %s" % target, 0.7, "shodan"))
    if not evs:
        evs.append(_scalar_ev("shodan", root, target, "host", "no data", 0.4))
    return evs, []


def _x_portscan(d, root, target):
    evs = []
    for p in (d.get("open") or [])[:26]:
        evs.append(_scalar_ev("port_scan", root, target, "open TCP", str(p), 0.85,
                              "target:tcp"))
    if not evs:
        evs.append(_scalar_ev("port_scan", root, target, "open TCP",
                              "none of %d probed" % d.get("scanned", 0), 0.7,
                              "target:tcp"))
    return evs, []


def _x_direnum(d, root, target):
    evs = []
    for h in (d.get("hits") or [])[:24]:
        evs.append(mk("dir_enum", "url", "%s%s" % (d.get("base", ""), h.get("path")),
                      h.get("path"), "HTTP %s" % h.get("status"),
                      "dir_enum %s" % target, 0.8, "target:http"))
    if not evs:
        evs.append(_scalar_ev("dir_enum", root, target, "interesting paths",
                              "none of %d tried" % d.get("tried", 0), 0.6, "target:http"))
    return evs, []


def _x_websearch(d, root, target):
    evs = []
    for r in (d.get("results") or [])[:10]:
        url = r.get("url") or ""
        import urllib.parse as _u
        dom = (_u.urlparse(url).hostname or "web").lower()
        evs.append(mk("web_search", "url", url[:200], (r.get("title") or url)[:100],
                      (r.get("snippet") or "")[:300], "web: %s" % url[:160],
                      0.55, "web:%s" % dom))
    if not evs:
        evs.append(_scalar_ev("web_search", root, target, "results",
                              d.get("message") or "none", 0.4, "web"))
    return evs, []


def _x_bing(d, root, target):
    evs = []
    for tag in (d.get("tags") or [])[:4]:
        for action in (tag.get("actions") or [])[:3]:
            for m in ((action.get("data") or {}).get("value") or [])[:10]:
                url = m.get("hostPageDisplayUrl") or m.get("contentUrl") or ""
                evs.append(mk("bing_visual", "url", str(url)[:200], str(url)[-90:],
                              "visually similar: %s" % str(m.get("name") or "")[:120],
                              "Bing Visual %s" % target, 0.6, "bing-visual"))
    if not evs:
        evs.append(_scalar_ev("bing_visual", root, target, "matches", "none", 0.4))
    return evs, []


def _x_avail(d, root, target):
    evs = []
    snap = (d.get("archived_snapshots") or {}).get("closest") or {}
    if snap.get("available"):
        evs.append(mk("wayback_avail", "url", str(snap.get("url") or target)[:200],
                      "snapshot %s" % snap.get("timestamp"),
                      "Wayback %s" % target, 0.8, "web.archive.org",
                      event_date=_parse_date(str(snap.get("timestamp") or "")),
                      event_title="Snapshot: %s" % target))
    else:
        evs.append(_scalar_ev("wayback_avail", root, target, "snapshot",
                              "none close to requested date", 0.5, "web.archive.org"))
    return evs, []


def _x_phishtank(d, root, target):
    res = d.get("results") or {}
    if res.get("valid") and res.get("in_database"):
        return [mk("phishtank", root[0], root[1], root[2],
                   "FLAGGED as phish (verified: %s)" % res.get("verified"),
                   "PhishTank %s" % target, 0.85, "phishtank")], []
    return [_scalar_ev("phishtank", root, target, "verdict",
                       "not listed", 0.65, "phishtank")], []


def _x_hibp(d, root, target):
    evs = []
    rows = d if isinstance(d, list) else []
    for b in rows[:10]:
        evs.append(mk("hibp_breaches", root[0], root[1], root[2],
                      "%s (%s, %s accounts)" % (b.get("Title") or b.get("Name"),
                                                b.get("BreachDate"), b.get("PwnCount")),
                      "HIBP %s" % target, 0.9, "hibp",
                      event_date=_parse_date(b.get("BreachDate")),
                      event_title="Breach: %s" % (b.get("Title") or b.get("Name") or "?")))
    if not evs:
        evs.append(_scalar_ev("hibp_breaches", root, target, "breaches",
                              "none found in HIBP", 0.75, "hibp"))
    return evs, []


def _x_pwnedpasswords(d, root, target):
    raw = d.get("_raw") or ""
    suffixes = []
    for line in raw.splitlines():
        if ":" in line:
            suf, _, cnt = line.partition(":")
            suffixes.append((suf.strip(), cnt.strip()))
    evs = [mk("hibp_pwnedpasswords", root[0], root[1], root[2],
              "hash-prefix bucket holds %d published suffixes" % len(suffixes),
              "PwnedPasswords k-anon (prefix only)", 0.8, "hibp",
              attributes={"suffixes": ["%s:%s" % s for s in suffixes[:50]],
                          "check": "client compares its full SHA-1 suffix locally"})]
    return evs, []


def _x_breachdir(d, root, target):
    return _generic("breachdirectory", d, root, target, 0.6)


def _x_username(d, root, target):
    evs = []
    for s in (d.get("sites") or []):
        state = s.get("state")
        label = {"exists": "LIVE public profile", "absent": "no profile (404)",
                 "inconclusive": "inconclusive (%s)" % (s.get("note") or "?"),
                 "skipped": "skipped (%s)" % (s.get("note") or "?"),
                 "unknown": "unknown"}.get(state, state)
        evs.append(mk("username_profiles", "handle",
                      "%s:%s" % (s.get("site", "?").lower(), d.get("handle", "?")),
                      "@%s on %s" % (d.get("handle", "?"), s.get("site", "?")),
                      label, s.get("url") or "", 0.75 if state == "exists" else 0.6,
                      "public-web"))
    return evs, []


def _x_gravatar(d, root, target):
    v = "avatar registered for this email hash" if d.get("exists") \
        else "no avatar for this email hash (weak signal)"
    return [_scalar_ev("gravatar", root, target, "gravatar", v,
                       0.55, "gravatar")], []


def _x_github_users(d, root, target):
    evs = []
    for k in ("name", "company", "blog", "location"):
        if d.get(k):
            evs.append(_scalar_ev("github_users", root, target, k,
                                  str(d[k])[:120], 0.7, "github"))
    evs.append(_scalar_ev("github_users", root, target, "public repos/followers",
                          "%s / %s" % (d.get("public_repos"), d.get("followers")),
                          0.7, "github"))
    return evs, []


def _generic(source_id, d, root, target, conf=0.6):
    evs = []
    data = d if isinstance(d, dict) else {"value": d}
    n = 0
    for k, v in list(data.items())[:14]:
        if k.startswith("_"):
            continue
        if isinstance(v, (str, int, float, bool)) and v != "":
            evs.append(_scalar_ev(source_id, root, target, k, str(v)[:160], conf))
            n += 1
        elif isinstance(v, list) and v and all(isinstance(x, (str, int)) for x in v[:4]):
            evs.append(_scalar_ev(source_id, root, target, k,
                                  ", ".join(str(x) for x in v[:6])[:160], conf))
            n += 1
        if n >= 8:
            break
    if not evs:
        evs.append(_scalar_ev(source_id, root, target, "response",
                              "received (%s)" % type(data).__name__, 0.4))
    return evs, []


EXTRACTORS = {
    "rdap": _x_rdap, "whois_tcp43": _x_whois,
    "doh_cloudflare": _x_doh("doh_cloudflare"), "doh_google": _x_doh("doh_google"),
    "crtsh": _x_crtsh, "bgpview": _x_bgpview, "ipapi": _x_ipapi,
    "abuseipdb": _x_abuseipdb, "virustotal": _x_virustotal, "otx": _x_otx,
    "urlscan": _x_urlscan, "safebrowsing": _x_safebrowsing,
    "wayback_cdx": _x_cdx, "grepapp": _x_code("grepapp"),
    "github_code": _x_code("github_code"), "http_fingerprint": _x_fingerprint,
    "shodan": _x_shodan, "port_scan": _x_portscan, "dir_enum": _x_direnum,
    "web_search": _x_websearch, "bing_visual": _x_bing,
    "wayback_avail": _x_avail, "phishtank": _x_phishtank,
    "hibp_breaches": _x_hibp, "hibp_pwnedpasswords": _x_pwnedpasswords,
    "breachdirectory": _x_breachdir, "username_profiles": _x_username,
    "gravatar": _x_gravatar, "github_users": _x_github_users,
}


def run(source_id, payload, target, target_type, observed_at):
    """Normalize one payload → {"evidences", "links", "redactions", "notes"}."""
    notes = []
    data = (payload or {}).get("data", {})
    root = _root(target_type, target)
    fn = EXTRACTORS.get(source_id)
    try:
        if fn is None:
            evs, links = _generic(source_id, data, root, target)
            notes.append("generic extractor (no specific adapter)")
        else:
            evs, links = fn(data, root, target)
    except Exception as e:
        return {"evidences": [], "links": [],
                "redactions": 0,
                "notes": ["extractor failed: %s: %s" % (type(e).__name__, e)]}
    total_red = 0
    clean_evs = []
    for e in evs:
        try:
            e["value"], a = sanitize(e.get("value", ""))
            e["raw_ref"], b = sanitize(e.get("raw_ref", ""))
            e["display"], c = sanitize(e.get("display", ""))
            attrs = {}
            for k, v in (e.get("attributes") or {}).items():
                if isinstance(v, str):
                    v2, d = sanitize(v)
                    total_red += d
                    attrs[k] = v2
                else:
                    attrs[k] = v
            e["attributes"] = attrs
            e["observed_at"] = observed_at
            total_red += a + b + c
            clean_evs.append(e)
        except Exception:
            notes.append("dropped one malformed evidence")
    return {"evidences": clean_evs, "links": links or [],
            "redactions": total_red, "notes": notes}
