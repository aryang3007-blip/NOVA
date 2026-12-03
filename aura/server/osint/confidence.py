"""
AURA :: OSINT confidence math — the safety kernel (part 2 of 3).
================================================================
Pure functions, zero I/O. Labels: single-source = unverified; 2+
INDEPENDENT sources agreeing = probable; authoritative registry =
confirmed; authoritative contradiction = refuted.

The detail most tools get wrong: two sources citing the SAME upstream
record (e.g. RDAP + WHOIS reading one registry entry) count as ONE
independent source. Adapters SHOULD set evidence['upstream'].
"""

LABEL_ORDER = ("unverified", "probable", "confirmed", "refuted")

_WEIGHTS = {"confirmed": 1.0, "probable": 0.6, "unverified": 0.25, "refuted": 0.0}


def independence_key(ev):
    """Collapse shared-upstream evidence to one independent source."""
    if not isinstance(ev, dict):
        return repr(ev)
    return ev.get("upstream") or ev.get("source") or "unknown"


def _stance(ev):
    return (ev.get("stance") or "supports") if isinstance(ev, dict) else "supports"


def label_for(evidences, authoritative_ids=()):
    """Label one finding's evidence set. Deterministic, total function."""
    evs = [e for e in (evidences or []) if isinstance(e, dict)]
    if not evs:
        return "unverified"
    auth = set(authoritative_ids or ())
    supports = [e for e in evs if _stance(e) == "supports"]
    contradicts = [e for e in evs if _stance(e) == "contradicts"]
    if any((e.get("source") in auth) for e in contradicts):
        return "refuted"                      # authoritative contradiction wins
    if any((e.get("source") in auth) for e in supports):
        return "confirmed"                    # authoritative registry
    indep = {independence_key(e) for e in supports}
    if len(indep) >= 2:
        return "probable"                     # 2+ independent, agreeing
    return "unverified"                       # single-source, always


def contested(evidences):
    """True when any contradicting stance exists (shown alongside the label)."""
    return any(_stance(e) == "contradicts" for e in (evidences or [])
               if isinstance(e, dict))


def run_score(findings):
    """Whole-run verdict. Returns (score 0..100, verdict, factors, by_label).

    Deterministic; empty findings → (0, 'NO EVIDENCE', …) — never a fake score.
    """
    findings = list(findings or [])
    by_label = {k: 0 for k in LABEL_ORDER}
    for f in findings:
        label = f.get("label") if isinstance(f, dict) else None
        if label in by_label:
            by_label[label] += 1
    if not findings:
        return 0, "NO EVIDENCE — nothing to score", ["no findings in this run"], by_label
    total = len(findings)
    weighted = sum(_WEIGHTS.get(f.get("label"), 0.0) for f in findings
                   if isinstance(f, dict))
    penalty = 0.5 * by_label["refuted"]
    score = max(0, min(100, round(100.0 * (weighted - penalty) / total)))
    if by_label["refuted"]:
        verdict = "CONTESTED"
    elif score >= 75:
        verdict = "HIGH"
    elif score >= 50:
        verdict = "MEDIUM"
    elif score >= 25:
        verdict = "LOW"
    else:
        verdict = "SPECULATIVE"
    factors = []
    for label in LABEL_ORDER:
        n = by_label[label]
        if n:
            factors.append("%d %s" % (n, label))
    if by_label["refuted"]:
        factors.append("authoritative contradiction present — treat claims as contested")
    tails = {"HIGH": "multiple strong sources agree",
             "MEDIUM": "working picture, verify before acting",
             "LOW": "thin or single-source — verify before trusting",
             "SPECULATIVE": "do not act on this",
             "CONTESTED": "sources disagree — see refuted findings"}
    return score, "%s — %s" % (verdict, tails[verdict]), factors, by_label
