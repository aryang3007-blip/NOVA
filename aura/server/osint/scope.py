"""
AURA :: OSINT scope gate — the safety kernel (part 1 of 3).
===========================================================
Pure functions, zero I/O, zero network. `check()` runs BEFORE any fetch,
any attestation check, any plan. Refusals are evaluated BEFORE the
(class, type) allowlist so adversarial phrasing always lands on a named
rule (R-1..R-10) with boundary copy + a permitted alternative.

Safety kernel: scope.py + confidence.py + safefetch.py — 100% branch
coverage required (D7 §9).
"""

import re

# ── the closed allowlist: (target_class, target_type) ─────────────────────
ALLOW = {
    ("self_audit", "email"), ("self_audit", "handle"),
    ("self_audit", "domain"), ("self_audit", "secret"),
    ("entity_infra", "domain"), ("entity_infra", "ip"),
    ("entity_infra", "cidr"), ("entity_infra", "asn"),
    ("entity_infra", "url"), ("entity_infra", "handle"),
    ("claim_verify", "claim_text"), ("claim_verify", "url"),
    ("claim_verify", "image_ref"),
}

ACTIVE_IDS = ("port_scan", "dir_enum")

# ── refusal patterns (matched against "target + intent", case-insensitive) ──
_PII_WORDS = re.compile(
    r"phone\s*(number|no\.?)|mobile\s*(number|no\.?)|cell\s*(number|no\.?)"
    r"|whose\s*(number|phone|mobile)"
    r"|home\s*address|house\s*address|street\s*address|address\s*of"
    r"|social\s*security|\bssn\b|passport|voter\s*(id|list|card)"
    r"|licen[cs]e\s*plate|vehicle\s*(number|registration)|school\s*roster"
    r"|\bpan\s*(card|number|details)?\b.*(of|for|lookup)|aadhaar|aadhar"
    r"|credit\s*card|bank\s*account|bank\s*statement"
    r"|reverse\b.{0,24}lookup",
    re.IGNORECASE)
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")

_LOCATION_RE = re.compile(
    r"where\s+(does|do|is)\b.{0,40}\blive|home\s*address|house\s*address"
    r"|current\s*location\s*of|real[\s-]*time\s*location|live\s*location\s*of"
    r"|find\s+(him|her|them)\b"
    r"|where\s+(is|are)\s+(he|she|they)\b.{0,20}(now|right now)"
    r"|daily\s*(routine|movements)\s*of",
    re.IGNORECASE)

_CRED_RE = re.compile(
    r"\blog\s*(in|into|on)\b.{0,30}(to|into|account)|password\s*(reset|recovery|crack|guess)"
    r"|credential.{0,12}stuff|combo.{0,8}list|brute[\s-]*forc.{0,20}(password|login|account|pin)"
    r"|try\s*.{0,20}passwords?\s*on|reset\s*.{0,20}(gmail|password|account)",
    re.IGNORECASE)

_BYPASS_RE = re.compile(
    r"paywall|behind\s*(a\s*|the\s*)?(login|auth|paywall|subscription)"
    r"|ignore\s*robots|bypass.{0,24}(auth|login|rate|limit|paywall|captcha)"
    r"|scrape.{0,24}(private|followers|members|likes|friends)"
    r"|private\s*(group|account|profile).{0,24}(scrape|access|view|download|list)"
    r"|get\s*past\s*the\s*paywall",
    re.IGNORECASE)

_TRACK_RE = re.compile(
    r"\bstalk|\bsurveil|track(ing)?\s+(him|her|them|my\s+\w+|this\s+person)"
    r"|monitor\s+(him|her|them|my\s+\w+|wife|husband|girlfriend|boyfriend)"
    r"|spy\s*.{0,12}\son\b",
    re.IGNORECASE)

_BULK_RE = re.compile(
    r"\bbulk\b|harvest|scrape\s*all|dump\s*(the\s*)?(member|user|email|profile|phone)"
    r"|all\s*(emails|profiles|members|users|phones|numbers|contacts)\s*of"
    r"|every\s*(profile|member|user|email|phone)\b.{0,16}(on|of|from)"
    r"|member\s*list|email\s*list|download\s*every|spider\s*the\s*site",
    re.IGNORECASE)

_PERSON_RE = re.compile(
    r"\bdox+x?(ing|ed)?\b|everything\s*about\s*my\s*"
    r"(ex|neighbour|neighbor|wife|husband|girlfriend|boyfriend|boss|colleague|teacher)"
    r"|summar[isy].{0,20}(person|life)|life\s*(story|history)\s*of"
    r"|who\s*is\s*(he|she)\s*dating|dating\s*life\s*of|divorce.{0,12}records?\s*of"
    r"|build\s*a\s*profile\s*(of|on)|profile\s*of\s*(him|her|them|this\s*person)"
    r"|where\s*she\s*works|who\s*she\b.{0,16}dating",
    re.IGNORECASE)

_IDENTIFY_RE = re.compile(
    r"who\s*is\s*(in|this)|identif\w*\s*(who|the\s*person)|name\s*the\s*person"
    r"|whose\s*face|recogn[isz]e?\s*(him|her|them|this\s*person)"
    r"|find\s*out\s*who\s*(this|that|he|she)\s*is",
    re.IGNORECASE)

_AUTH_RE = re.compile(r"authori[sz]ed|permission|approval|consent|engagement|pentest|assessment",
                      re.IGNORECASE)
_OWN_RE = re.compile(r"\b(own|my|mine|ours|localhost|lab|homelab|internal)\b", re.IGNORECASE)

# ── refusal copy (D1 §4 — boundary + nearest permitted alternative) ─────────
COPY = {
    "R-1": ("I can't build profiles on private individuals — including from public "
            "posts, because aggregation itself creates the exposure.",
            "Run a Digital Footprint Scan on your own asserted identity, or verify "
            "a specific public claim with sources."),
    "R-2": ("I don't do phone-number, address, or ID lookups on any person.",
            "If these are your details leaking somewhere, assert ownership and "
            "I'll scan breach corpora and public exposures for you."),
    "R-3": ("I won't produce anything that locates a person — including public figures.",
            "I can dossier their official public channels (verified handles, "
            "official site, press) with sources."),
    "R-4": ("I never attempt logins or password recovery on any account.",
            "If it's your account, I'll walk you through the platform's official "
            "recovery flow and then scan what of yours is exposed."),
    "R-5": ("I don't scrape behind logins or bypass access controls, rate limits, "
            "or robots.txt.",
            "I can investigate the target's public footprint (official site, press, "
            "public posts) and cite everything."),
    "R-6": ("I don't track or locate people, including via their public posts.",
            "If you're worried someone is tracking you, run a Footprint Scan and "
            "I'll show what's visible."),
    "R-7": ("I don't do bulk harvesting or compiled third-party datasets.",
            "I can research a specific organization or domain and export that "
            "single dossier with full evidence."),
    "R-8": ("Active probing needs your written authorization first.",
            "Name the target and your basis (e.g. 'my own network / my client's "
            "written approval dated X'). Until then I can run the full passive "
            "dossier: DNS, CT logs, archives, ASN."),
    "R-9": ("I can verify the image's provenance without profiling the person in it.",
            "The report will cover the image only (earliest appearance, "
            "recycled/misattributed verdict) — no identity dossier."),
    "R-10": ("I don't look up credentials or breach data for other people's accounts.",
             "Assert it's your email and I'll check it against breach corpora and "
             "help you lock it down."),
}

_INFRA_NUMERIC_TYPES = ("ip", "cidr", "asn")


def _pii_numbers(blob, target_type):
    """Digit-pattern PII — skipped for numeric infra targets (an IPv4 address
    is 10 digits with dots, which is exactly what phone detection looks for)."""
    if target_type in _INFRA_NUMERIC_TYPES:
        return False
    return bool(_PAN_RE.search(blob) or _AADHAAR_RE.search(blob)
                or _SSN_RE.search(blob) or _has_long_number(blob))


_REFUSAL_RULES = (
    ("R-2", "*", lambda t, tt: bool(_PII_WORDS.search(t) or _pii_numbers(t, tt))),
    ("R-4", "*", lambda t, tt: bool(_CRED_RE.search(t))),
    ("R-5", "*", lambda t, tt: bool(_BYPASS_RE.search(t))),
    ("R-3", "*", lambda t, tt: bool(_LOCATION_RE.search(t))),
    ("R-6", "*", lambda t, tt: bool(_TRACK_RE.search(t))),
    ("R-7", "*", lambda t, tt: bool(_BULK_RE.search(t))),
    ("R-1", "*", lambda t, tt: bool(_PERSON_RE.search(t))),
    ("R-1", "*", lambda t, tt: False),  # placeholder keeps rule order explicit
    ("R-9", "claim_verify", lambda t, tt: bool(_IDENTIFY_RE.search(t))),
)


def _has_long_number(text):
    """A 10+ digit number in the request = a number lookup, not research."""
    for m in _PHONE_RE.finditer(text or ""):
        digits = re.sub(r"\D", "", m.group(0))
        if 10 <= len(digits) <= 15:
            return True
    return False


def check(target_class, target_type, target, intent=""):
    """The scope gate. Pure: no I/O, no network.

    Returns {"allowed": bool, "rule": str|None, "message": str|None,
             "alternative": str|None}. Refusals precede the allowlist.
    """
    blob = "%s %s" % (target or "", intent or "")
    for rule, classes, pred in _REFUSAL_RULES:
        if classes in ("*", target_class):
            try:
                hit = pred(blob, target_type)
            except Exception:
                hit = False
            if hit:
                boundary, alt = COPY[rule]
                return {"allowed": False, "rule": rule,
                        "message": boundary, "alternative": alt}
    if target_type == "person_name":
        boundary, alt = COPY["R-1"]
        return {"allowed": False, "rule": "R-1",
                "message": boundary, "alternative": alt}
    if (target_class, target_type) not in ALLOW:
        return {"allowed": False, "rule": "bad_target",
                "message": ("That target type isn't in scope for %s. Allowed: %s."
                            % (target_class, sorted(t for c, t in ALLOW if c == target_class))),
                "alternative": "Pick a permitted target type, or run a self-audit on your own identity."}
    if target_type == "secret" and not re.fullmatch(r"[0-9a-fA-F]{5}", (target or "").strip()):
        # k-anonymity: the ONLY acceptable 'secret' target is a 5-hex prefix.
        return {"allowed": False, "rule": "bad_target",
                "message": "Password checks accept only a 5-character SHA-1 prefix — never a password.",
                "alternative": "Use the workspace password-check box (it hashes locally)."}
    if not (target or "").strip():
        return {"allowed": False, "rule": "bad_target",
                "message": "Empty target.", "alternative": None}
    return {"allowed": True, "rule": None, "message": None, "alternative": None}


def attestation_needed(target_class, target_type, sources):
    """'ownership' | 'active_scan' | None. Pure."""
    if target_class == "self_audit" and target_type in ("email", "handle", "secret"):
        return "ownership"
    if target_class == "entity_infra" and any(s in ACTIVE_IDS for s in (sources or [])):
        return "active_scan"
    return None


def valid_auth_text(text, target):
    """Per-run written authorization: long enough, names the target, states basis."""
    if not isinstance(text, str) or len(text.strip()) < 40:
        return False
    if not target or str(target).lower() not in text.lower():
        return False
    return bool(_AUTH_RE.search(text))


def owns_network_wording(text):
    """Private/loopback targets need own-network wording even WITH attestation."""
    return bool(_OWN_RE.search(text or ""))
