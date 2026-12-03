"""
AURA :: OSINT planner — registry in, plan out, zero network.
=============================================================
Filters by class + target type, applies allow/deny lists, then gates each
candidate: kill switch → breaker → attestation (active) → quota →
credential. Caps at budget. Skips carry honest reasons for the report.

Order: cached-first (zero network), then authoritative, then passive
(contact none < light < active), then name. Deterministic.
"""

from server.osint import fetcher, registry

SCAN_DEFAULT_SOURCES = 8
DEEP_DEFAULT_SOURCES = 20


def _contact_rank(contact):
    return {"none": 0, "light": 1, "active": 2}.get(contact, 3)


def build(target_class, target_type, target, depth="scan", sources_allow=None,
          sources_deny=None, max_sources=None, authorized_active=False):
    """Returns {"included": [entries], "skipped": [{"id","reason","note"}]}."""
    from persistence.repositories import osint_repo
    live = {e["id"]: e for e in registry.live_entries()}
    budget = (max_sources if isinstance(max_sources, int) and max_sources > 0
              else (DEEP_DEFAULT_SOURCES if depth == "deep" else SCAN_DEFAULT_SOURCES))

    cands = []
    for sid, e in live.items():
        if target_class not in (e.get("classes") or []):
            continue
        if target_type not in (e.get("allowed_targets") or []):
            continue
        if sources_allow and sid not in sources_allow:
            continue
        if sources_deny and sid in sources_deny:
            continue
        cands.append(e)

    # cached-first: identical input inside TTL costs nothing — prefer it.
    cached = set()
    for e in cands:
        try:
            if int(e.get("ttl_cache_days") or 0) > 0 and osint_repo.cache_has(
                    fetcher.cache_key(e["id"], target_type, target)):
                cached.add(e["id"])
        except Exception:
            pass
    cands.sort(key=lambda e: (0 if e["id"] in cached else 1,
                              0 if e.get("authoritative") else 1,
                              _contact_rank(e.get("contact")),
                              e.get("name") or e["id"]))

    included, skipped = [], []
    for e in cands:
        sid = e["id"]
        if not e.get("enabled", True):
            skipped.append({"id": sid, "reason": "source-disabled",
                            "note": "disabled via kill switch"})
            continue
        import time as _t
        if e.get("breaker") == "open" and _t.time() < float(e.get("breaker_until") or 0):
            skipped.append({"id": sid, "reason": "breaker-open",
                            "note": "breaker open (recent 429/403/5xx)"})
            continue
        if e.get("contact") == "active" and not authorized_active:
            skipped.append({"id": sid, "reason": "needs-attestation",
                            "note": "active probe needs written authorization"})
            continue
        quota = e.get("quota_per_day")
        if quota:
            try:
                left = osint_repo.quota_remaining(sid, int(quota))
            except Exception:
                left = 1
            if left is not None and left <= 0:
                skipped.append({"id": sid, "reason": "quota-spent",
                                "note": "daily budget spent (%s/day)" % quota})
                continue
        if e.get("auth") != "none" and (e.get("auth_style") or "") != "bearer_optional" \
                and not e.get("has_credential"):
            skipped.append({"id": sid, "reason": "needs-key",
                            "note": "no credential in vault slot '%s'" % e.get("vault_key")})
            continue
        if len(included) >= budget:
            skipped.append({"id": sid, "reason": "budget-cap",
                            "note": "over the %d-source %s budget" % (budget, depth)})
            continue
        included.append(e)
    return {"included": included, "skipped": skipped}
