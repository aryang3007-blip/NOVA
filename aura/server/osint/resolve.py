"""
AURA :: OSINT resolution — entities, links, findings, timeline.
===============================================================
Findings are grouped by THEME across sources (not one-per-source), so
genuine corroboration shows up: RDAP+WHOIS collapse to one upstream,
both DoH providers collapse to one DNS read, multi-domain web coverage
reaches probable. Labels come from confidence.label_for(); every finding
keeps ≥1 evidence id (I-1) and every link keeps exactly one (I-2).
"""

import hashlib
import secrets

from server.osint import confidence, registry


def entity_id(run_id, etype, ekey):
    return "e_" + hashlib.sha1(("%s|%s|%s" % (run_id, etype, ekey)).encode()).hexdigest()[:16]


def _new(prefix):
    return "%s_%s" % (prefix, secrets.token_hex(6))


# ── theme grouping: (source, entity_type, value) → theme key ────────────────
def theme_of(ev):
    src, et = ev.get("source"), ev.get("entity_type")
    val = (ev.get("value") or "").lower()
    if et == "registrar":
        return "registration:registrar"
    if "registered " in val or "creation date" in val:
        return "registration:date"
    if et == "nameserver":
        return "dns:nameservers"
    if et == "ip" and ev.get("upstream", "").startswith("dns:"):
        return "dns:addresses"
    if et == "mx_host":
        return "mail:exchangers"
    if val.startswith(("spf:", "dmarc:")):
        return "mail:auth"
    if et == "subdomain":
        return "infra:subdomains"
    if et == "certificate":
        return "infra:certificates"
    if et == "asn":
        return "infra:asn"
    if src in ("hibp_breaches", "breachdirectory"):
        return "self:breaches"
    if src == "hibp_pwnedpasswords":
        return "self:password"
    if src == "username_profiles":
        return "self:profiles"
    if src in ("gravatar", "github_users"):
        return "self:identity"
    if src in ("abuseipdb", "virustotal", "otx", "urlscan", "safebrowsing", "phishtank"):
        return "reputation:signals"
    if src in ("wayback_cdx", "wayback_avail"):
        return "archive:history"
    if src in ("grepapp", "github_code"):
        return "code:exposure"
    if src == "http_fingerprint":
        return "infra:fingerprint"
    if src == "web_search":
        return "claim:coverage"
    if src == "bing_visual":
        return "claim:image-provenance"
    if src == "port_scan":
        return "active:ports"
    if src == "dir_enum":
        return "active:paths"
    if src == "bgpview":
        return "infra:routing"
    if src == "ipapi":
        return "infra:hosting"
    if src == "shodan":
        return "infra:history"
    if src == "whois_tcp43":
        return "registration:record"
    return "source:%s" % src


_THEME_TITLES = {
    "registration:registrar": "Registrar",
    "registration:date": "Registration date",
    "registration:record": "Registration record",
    "dns:nameservers": "Nameservers",
    "dns:addresses": "DNS addresses",
    "mail:exchangers": "Mail exchangers",
    "mail:auth": "SPF / DMARC posture",
    "infra:subdomains": "Subdomains in CT logs",
    "infra:certificates": "Certificate history",
    "infra:asn": "Routing / ASN",
    "infra:routing": "Routing / ASN",
    "infra:hosting": "Hosting / network",
    "infra:history": "Historical host data",
    "infra:fingerprint": "Tech fingerprint",
    "self:breaches": "Breach exposure",
    "self:password": "Password exposure (k-anonymity)",
    "self:profiles": "Public-profile presence",
    "self:identity": "Identity signals",
    "reputation:signals": "Reputation signals",
    "archive:history": "Archive history",
    "code:exposure": "Public code exposure (values masked)",
    "claim:coverage": "Source coverage",
    "claim:image-provenance": "Image provenance",
    "active:ports": "Open TCP ports (authorized scan)",
    "active:paths": "Discovered paths (authorized scan)",
}


def build(run_id, normalized_results, observed_at):
    """normalized_results: [{source, result:{evidences, links}}] → summary dict."""
    from persistence.repositories import osint_repo
    auth_ids = {sid for sid, e in registry.load().items() if e.get("authoritative")}
    all_evs = []          # (evidence_dict, db_id, source)
    per_source_ids = {}   # source → [db ids in order] (for link 'via' mapping)

    for item in normalized_results:
        sid = item.get("source")
        res = item.get("result") or {}
        ev_list = res.get("evidences") or []
        per_source_ids[sid] = []
        for e in ev_list:
            eid = entity_id(run_id, e.get("entity_type", "url"),
                            e.get("entity_key", "?"))
            osint_repo.upsert_entity(eid, run_id, e.get("entity_type", "url"),
                                     e.get("entity_key", "?"),
                                     e.get("display", "?"),
                                     e.get("attributes") or {})
            ev_id = _new("ev")
            osint_repo.add_evidence(
                ev_id, run_id, sid, int(e.get("observed_at") or observed_at),
                str(e.get("raw_ref", ""))[:500], str(e.get("value", ""))[:2000],
                eid, float(e.get("confidence", 0.5)),
                ["fetch:%s" % sid, "normalize:%s" % sid, "resolve:%s" % eid],
                upstream=e.get("upstream"), stance=e.get("stance", "supports"))
            osint_repo.entity_add_evidence(eid, ev_id)
            all_evs.append((e, ev_id, sid))
            per_source_ids[sid].append(ev_id)
        for intent in (res.get("links") or []):
            try:
                a = entity_id(run_id, intent["a"][0], intent["a"][1])
                b = entity_id(run_id, intent["b"][0], intent["b"][1])
                via_list = per_source_ids.get(sid) or []
                via = via_list[intent.get("via", 0)] if via_list else None
                if via is None:
                    continue
                osint_repo.ensure_entity(a, run_id, intent["a"][0], intent["a"][1])
                osint_repo.ensure_entity(b, run_id, intent["b"][0], intent["b"][1])
                osint_repo.add_link(run_id, a, b, str(intent.get("rel", "linked")),
                                    0.5, via)
            except Exception:
                continue

    # ── findings by theme ──
    themes = {}
    for e, ev_id, sid in all_evs:
        themes.setdefault(theme_of(e), []).append((e, ev_id, sid))
    findings_out = []
    ev_to_finding = {}
    for theme, members in sorted(themes.items()):
        label_inputs = [{"source": sid, "upstream": e.get("upstream"),
                         "stance": e.get("stance", "supports")}
                        for e, _, sid in members]
        label = confidence.label_for(label_inputs, auth_ids)
        if confidence.contested(label_inputs) and label == "unverified":
            pass  # contested flag rides in the detail line below
        vals = []
        for e, _, _ in members[:5]:
            vals.append(str(e.get("value", ""))[:220])
        detail = "; ".join(vals)[:1500]
        if confidence.contested(label_inputs):
            detail += " [contested: contradicting evidence present]"
        title = _THEME_TITLES.get(theme, theme)
        if theme.startswith("source:"):
            title = "Signals from %s" % theme.split(":", 1)[1]
        if len(members) > 5:
            title += " (%d)" % len(members)
        fid = _new("f")
        entity_ids = sorted({entity_id(run_id, e.get("entity_type", "url"),
                                       e.get("entity_key", "?"))
                             for e, _, _ in members})
        osint_repo.add_finding(fid, run_id, label, title[:200], detail,
                               entity_ids, [vid for _, vid, _ in members],
                               observed_at)
        for _, vid, _ in members:
            ev_to_finding[vid] = fid
        findings_out.append({"id": fid, "label": label, "title": title,
                             "evidence": len(members)})

    # ── timeline from dated evidence ──
    tl = 0
    for e, ev_id, _ in all_evs:
        when = e.get("event_date")
        if isinstance(when, int) and when > 0 and ev_id in ev_to_finding:
            osint_repo.add_event(run_id, when, "asserted",
                                 str(e.get("event_title") or e.get("value", ""))[:200],
                                 ev_to_finding[ev_id], ev_id)
            tl += 1
    return {"evidence": len(all_evs), "findings": findings_out, "timeline": tl}
