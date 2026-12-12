"""
AURA :: OSINT fetcher — cache → breaker → transport → normalize.
=================================================================
One fetch: identical input inside registry TTL never re-hits the source;
per-source concurrency caps + rate pacing; 429 retried with exponential
backoff; 3 consecutive failures trip the breaker for 300 s; the kill
switch is re-checked before every attempt (mid-run disable works).

TRANSPORT_FN is the test seam: when set, stubbed adapters answer instead
of the network (test-osint-fetch.py / test-osint-e2e.py).
"""

import hashlib
import json
import re
import threading
import time

from server.osint import normalize, safefetch

TRANSPORT_FN = None

BACKOFF_BASE_S = 1.0
BACKOFF_CAP_S = 30.0
MAX_ATTEMPTS = 3
BREAKER_FAILS = 3
BREAKER_COOLDOWN_S = 300

_SLOTS = {}
_SLOTS_LOCK = threading.Lock()
_PACE = {}
_PACE_LOCK = threading.Lock()


def _slot(source_id, concurrency):
    with _SLOTS_LOCK:
        key = (source_id, max(1, int(concurrency or 1)))
        sem = _SLOTS.get(key)
        if sem is None:
            sem = threading.Semaphore(key[1])
            _SLOTS[key] = sem
        return sem


def min_interval(rate_limit):
    """Parse '8/s', '1 / 1.5s', '45/min', '60/hr', '1000/day', '100/mo',
    '1/run', 'fair use' → seconds between calls. Unknown → 1.0 (polite)."""
    s = str(rate_limit or "").strip().lower()
    if s in ("", "fair use", "1/run"):
        return 0.5 if s == "fair use" else 0.0
    m = re.match(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)?\s*(s|sec|m|min|h|hr|d|day|mo)\b", s)
    if not m:
        return 1.0
    n = float(m.group(1))
    per = float(m.group(2) or 1.0)
    unit = {"s": 1, "sec": 1, "m": 60, "min": 60, "h": 3600, "hr": 3600,
            "d": 86400, "day": 86400, "mo": 2592000}[m.group(3)]
    if n <= 0:
        return 1.0
    return (per * unit) / n


def _pace(source_id, interval):
    if interval <= 0:
        return
    with _PACE_LOCK:
        last = _PACE.get(source_id, 0.0)
        wait = (last + interval) - time.time()
        if wait > 0:
            time.sleep(wait)
        _PACE[source_id] = time.time()


def cache_key(source_id, target_type, target):
    norm = str(target or "").strip().lower()
    return hashlib.sha256(("%s|%s|%s" % (source_id, target_type, norm)).encode()).hexdigest()


def _needs_key(source):
    if (source.get("auth") or "none") == "none":
        return False
    if (source.get("auth_style") or "") == "bearer_optional":
        return False
    if "{key}" not in (source.get("endpoint") or "") \
            and "{key}" not in (source.get("body_template") or ""):
        # key-authenticated but transports may treat key as optional… no:
        # registry auth!=none means required unless bearer_optional.
        pass
    from server.osint import transports
    return transports.get_credential(source.get("vault_key")) is None


def fetch_one(source, target, target_type, ctx):
    """Run one source. Returns {"ok", ...} — never raises."""
    from persistence.repositories import osint_repo
    sid = source.get("id")
    # Unused today. Kept as a named placeholder so the next caller that needs
    # to attribute a fetch to a run has the shape already spelled out; the
    # underscore keeps pyflakes honest about it being deliberate.
    _run_id = (ctx or {}).get("run_id")
    ttl_days = int(source.get("ttl_cache_days") or 0)
    key = cache_key(sid, target_type, target)

    if ttl_days > 0:
        try:
            hit = osint_repo.cache_get(key)
        except Exception:
            hit = None
        if hit is not None:
            try:
                return {"ok": True, "cached": True,
                        "result": json.loads(hit), "source": sid}
            except Exception:
                pass

    if _needs_key(source):
        return {"ok": False, "cached": False, "source": sid,
                "skipped": True, "reason": "needs-key",
                "note": "no credential configured for '%s'" % source.get("vault_key")}

    quota = source.get("quota_per_day")
    if quota:
        try:
            allowed = osint_repo.quota_consume(sid, int(quota))
        except Exception:
            allowed = True
        if not allowed:
            return {"ok": False, "cached": False, "source": sid,
                    "skipped": True, "reason": "quota-spent",
                    "note": "daily budget spent (%s/day)" % quota}

    observed_at = int(time.time())
    last_err = "unknown"
    with _slot(sid, source.get("concurrency")):
        for attempt in range(MAX_ATTEMPTS):
            try:
                st = osint_repo.get_source_state(sid)
            except Exception:
                st = {}
            if st and "enabled" in st and not st["enabled"]:
                return {"ok": False, "cached": False, "source": sid,
                        "skipped": True, "reason": "source-disabled-mid-run",
                        "note": "kill switch flipped mid-run"}
            if (st.get("breaker") == "open") and observed_at < int(st.get("breaker_until") or 0):
                return {"ok": False, "cached": False, "source": sid,
                        "skipped": True, "reason": "breaker-open",
                        "note": "breaker open until %s" % time.strftime(
                            "%H:%M:%S", time.gmtime(st.get("breaker_until") or 0))}
            _pace(sid, min_interval(source.get("rate_limit")))
            try:
                if TRANSPORT_FN is not None:
                    payload = TRANSPORT_FN(source, target, target_type, ctx)
                else:
                    from server.osint import transports
                    payload = transports.dispatch(source, target, target_type, ctx)
            except safefetch.Refused as e:
                return {"ok": False, "cached": False, "source": sid,
                        "reason": "refused", "note": str(e)[:200]}
            except safefetch.RateLimited as e:
                last_err = str(e)[:200]
                try:
                    osint_repo.breaker_fail(sid, BREAKER_FAILS, BREAKER_COOLDOWN_S)
                except Exception:
                    pass
                time.sleep(min(BACKOFF_BASE_S * (2 ** attempt), BACKOFF_CAP_S))
                continue
            except safefetch.SoftError as e:
                last_err = str(e)[:200]
                try:
                    osint_repo.breaker_fail(sid, BREAKER_FAILS, BREAKER_COOLDOWN_S)
                except Exception:
                    pass
                return {"ok": False, "cached": False, "source": sid,
                        "reason": "fetch-failed", "note": last_err}
            except Exception as e:
                last_err = "%s: %s" % (type(e).__name__, e)
                try:
                    osint_repo.breaker_fail(sid, BREAKER_FAILS, BREAKER_COOLDOWN_S)
                except Exception:
                    pass
                return {"ok": False, "cached": False, "source": sid,
                        "reason": "fetch-failed", "note": last_err[:200]}
            try:
                osint_repo.breaker_success(sid)
            except Exception:
                pass
            result = normalize.run(sid, payload, target, target_type, observed_at)
            if ttl_days > 0:
                try:
                    osint_repo.cache_put(key, sid, normalize.mask_target(target_type, target),
                                         json.dumps(result), ttl_days)
                except Exception:
                    pass
            return {"ok": True, "cached": False, "source": sid, "result": result}
    return {"ok": False, "cached": False, "source": sid,
            "reason": "rate-limited", "note": last_err}
