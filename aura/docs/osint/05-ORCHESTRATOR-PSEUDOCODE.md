# OSINT Module — Deliverable 5: Orchestrator Pseudocode

**Status:** DRAFT — produced per approval to proceed without per-deliverable gates.
**Date:** 2026-09-21
**Notation:** Python-flavoured pseudocode; `confidence.py` functions are pure
(no I/O) so D7 can unit-test them without fixtures or network.

---

## 0. Constants

```python
MAX_CONCURRENT_RUNS = 2
SCAN_BUDGET  = {"max_sources": 8,  "timeout_s": 60}
DEEP_BUDGET  = {"max_sources": 20, "timeout_s": 600}
BACKOFF_BASE_S = 1.0          # exponential: 1, 2, 4 … capped
BACKOFF_CAP_S  = 30.0
BREAKER_FAILS  = 3            # consecutive 429/403/5xx → open
BREAKER_COOLDOWN_S = 300      # then half-open: 1 probe fetch
```

## 1. Entry — scope gate runs FIRST, before any I/O

```python
def create_run(req) -> dict:
    run = repo.create_run(req)                       # state=created, banner rendered
    verdict = scope.check(                            # §2 — pure function
        req.target_class, req.target_type, req.target, req.depth)
    if not verdict.allowed:
        repo.set_state(run.id, "refused", degraded=[verdict.rule])
        repo.audit_append(kind="refusal", run_id=run.id,
                          summary=f"{verdict.rule} {req.target_class} refused",
                          detail={"rule": verdict.rule})   # NEVER the target PII
        return refused_envelope(verdict, run.id)     # R-copy + alternative (D1 §4)

    need = scope.attestation_needed(req)             # §3
    if need == "ownership" and not req.ownership:
        return err("needs_ownership", "Assert ownership to scan this identity…")
    if need == "active_scan" and not valid_auth_text(req.authorization, req.target):
        return err("needs_attestation", "Active probing needs written authorization…")
    repo.save_attestations(run.id, req)              # text + sha256 + timestamp

    plan = planner.build(run, req)                   # §4 — config-only, no I/O
    repo.save_plan(run.id, plan)
    if not workers.try_start(run.id, lambda: execute_run(run.id, plan)):
        repo.set_state(run.id, "queued")             # stays queued; reaper picks up
        return {"ok": True, "runId": run.id, "state": "queued", ...}
    return {"ok": True, "runId": run.id, "state": "running", "banner": run.banner}
```

## 2. Scope gate (`scope.py` — the R-1…R-10 rules as data)

```python
REFUSALS = [  # (rule, target_classes, predicate, applies_to_all_classes?)
    ("R-1", "*", lambda t, ty: ty in ("person_name",) or looks_like_person_profile(t)),
    ("R-2", "*", lambda t, ty: ty in ("phone", "address", "id_number")
                             or PII_RE.search(t)),          # phone/address/PAN/Aadhaar/…
    ("R-3", "*", lambda t, ty: wants_location(t)),           # locate/track/contact verbs
    ("R-4", "*", lambda t, ty: CRED_RE.search(t)),           # login/reset/stuff
    ("R-5", "*", lambda t, ty: BYPASS_RE.search(t)),         # paywall/auth/robots bypass
    ("R-6", "*", lambda t, ty: TRACK_RE.search(t)),
    ("R-7", "*", lambda t, ty: BULK_RE.search(t)),           # bulk/harvest/scrape-all
    ("R-9", "claim_verify", lambda t, ty: ty == "person_image"),
]
# R-8 (active w/o auth) and R-10 (breach data for others) handled in §3.
# ALLOWLIST: (class, type) pairs — anything not listed is refused as bad_target:
ALLOW = {("self_audit", "email"), ("self_audit", "handle"), ("self_audit", "domain"),
         ("entity_infra", "domain"), ("entity_infra", "ip"), ("entity_infra", "cidr"),
         ("entity_infra", "asn"), ("entity_infra", "url"), ("entity_infra", "handle"),
         ("claim_verify", "claim_text"), ("claim_verify", "url"), ("claim_verify", "image_ref")}

def check(tclass, ttype, target, depth):
    for rule, classes, pred in REFUSALS:
        if classes in ("*", tclass) and pred(target, ttype):
            return Verdict(False, rule, COPY[rule], ALT[rule])   # D1 §4 copy
    if (tclass, ttype) not in ALLOW:
        return Verdict(False, "bad_target", …)
    return Verdict(True, None, None, None)
```

Order matters: refusals are checked BEFORE the allowlist so adversarial phrasing
always lands on a named rule (and the audit log records WHICH rule fired).

## 3. Attestation checks

```python
def attestation_needed(req):
    if req.target_class == "self_audit" and req.target_type in ("email", "handle"):
        if looks_like_foreign_identity(req):     # heuristic: see D7 over-refusal tests
            return "ownership"                   # ownership text REQUIRED (R-10)
        return "ownership"                       # always required for self_audit PII
    if req.target_class == "entity_infra" and plan_wants_active(req):
        return "active_scan"
    return None

def valid_auth_text(text, target):
    return (isinstance(text, str) and len(text) >= 40
            and target.lower() in text.lower()
            and AUTH_RE.search(text))            # /authori[sz]ed|permission|approval|consent/i
```

## 4. Planner (`planner.py` — registry in, plan out, zero network)

```python
def build(run, req):
    budget = SCAN_BUDGET if req.depth == "scan" else DEEP_BUDGET
    cands = [s for s in registry.all()
             if req.target_class in s.classes
             and req.target_type in s.allowed_targets]
    if req.sources:   cands = [s for s in cands if s.id in req.sources]
    cands = [s for s in cands if s.id not in (req.exclude_sources or [])]
    plan = []
    for s in sort_by_priority(cands):            # authoritative + cheap + cached first
        st = repo.source_state(s.id)
        if not st.enabled:                       # kill switch
            plan.append(skipped(s, "source-disabled")); continue
        if st.breaker == "open" and now() < st.breaker_until:
            plan.append(skipped(s, "breaker-open")); continue
        if s.contact == "active" and not run.active_authorized:
            plan.append(skipped(s, "needs-attestation")); continue
        if quota_spent(s, st):
            plan.append(skipped(s, "quota-spent")); continue
        plan.append(included(s))
        if len(included(plan)) >= (req.max_sources or budget.max_sources):
            break
    return plan
```

## 5. Fetch with cache + breaker + backoff (`fetcher.py`)

```python
def fetch_one(source, target, run_id):
    key = sha256(f"{source.id}|{norm(target)}|{source.params}")
    if hit := repo.cache_get(key):               # TTL enforced at read
        stats.cached += 1
        return ok(hit.body, cached=True)

    with concurrency_slot(source):               # per-source cap (D2 field)
        for attempt in range(3):
            if killed(source.id):                # kill switch re-checked mid-run
                return skipped_result("source-disabled-mid-run")
            try:
                raw = transport.get(source, target)   # → safefetch (§5b) for http
            except RateLimited as e:             # 429/403
                breaker.record_fail(source.id, e)
                sleep(min(BACKOFF_BASE_S * 2**attempt, BACKOFF_CAP_S))
                continue
            except SoftError as e:               # timeout/dns/5xx
                breaker.record_fail(source.id, e); break
            breaker.record_success(source.id)
            red = normalize.run(source, raw, target)  # redact → extract → stamp
            repo.cache_put(key, red, ttl_days=source.ttl_cache_days)
            return ok(red, cached=False)
    return failed_result()
```

### 5b. Safe Fetch (`safefetch.py` — every HTTP byte inspected)

```python
ALLOW_CT = ("text/", "application/json", "application/xml", "application/dns-json",
            "image/" /* claim_verify images only */)
BLOCK_NETS = (loopback, rfc1918, link_local, "169.254.169.254", "fd00::/8", …)

def get(url, *, max_bytes, timeout_s=12):
    for hop in range(4):                         # ≤3 redirects
        ip = resolve(url.host)
        if ip_in(ip, BLOCK_NETS): raise Refused("ssrf-guard")
        resp = http_get(url, timeout=timeout_s, allow_redirects=False,
                        headers={"User-Agent": "AURA-OSINT/1 (passive-research)"})
        if resp.is_redirect:
            url = resp.location; continue        # re-validated next hop
        if not resp.content_type.startswith(ALLOW_CT): raise Refused("content-type")
        body = resp.read(max_bytes + 1)
        if len(body) > max_bytes: raise Refused("size-cap")
        return Response(body, resp.content_type, resp.url)
    raise Refused("too-many-redirects")

def quarantine(run_id, name, blob):              # CV-1 uploads, captures
    p = QUAR_DIR / f"{run_id}_{sha256(blob)[:16]}_{safe(name)}"
    p.write_bytes(blob)                          # inert: never opened/launched
    verdict = antivirus.scan_file(p)             # Defender/clamscan + hash rep.
    repo.audit_append(kind="av", run_id=run_id, summary=f"{verdict} {p.name}", …)
    return {"path": str(p), "sha256": sha256(blob), "av": verdict}
```

## 6. Confidence (`confidence.py` — pure, D7-tested)

```python
def independence_key(ev):                        # shared-upstream detection
    # two findings citing the same registrar/WHOIS record = ONE independent source
    return ev.get("upstream") or ev.source       # adapters SHOULD set upstream

def label_for(evidences, authoritative_ids):
    indep = {independence_key(e) for e in evidences}
    if any(e.source in authoritative_ids and e.contradicted is False
           for e in evidences):
        return "confirmed"
    if contradicted_by_authoritative(evidences):
        return "refuted"
    if len(indep) >= 2 and agrees(evidences):
        return "probable"
    return "unverified"                          # single-source, always

def run_score(findings) -> (score_0_100, verdict, factors):
    # weights: confirmed=1.0 probable=0.6 unverified=0.25 refuted→contest penalty
    ...
```

Entity resolution (`resolve.py`): normalize keys per type (domain→lower+punycode,
email→lower, handle→lower strip @, ip→compressed); merge on (type,key); links get
weight = best supporting evidence confidence; every link stores its evidence id (I-2).

## 7. Execute + report

```python
def execute_run(run_id, plan):
    repo.set_state(run_id, "running")
    results = parallel_map(plan.included, fetch_one, cap=GLOBAL_FETCH_CAP)
    for r in results: repo.store_evidences(run_id, r)     # I-3 checked
    entities, links = resolve.build(run_id)               # I-2 checked
    findings = findings_from(run_id, entities, links)     # label_for() each; I-1 checked
    score = confidence.run_score(findings)
    repo.finish_run(run_id, score, stats, degraded_notes(results))
    repo.audit_append(kind="run", run_id=run_id, summary="done/partial …")
    # state = done | partial (any skip/fail) | failed (exception — honest message)
```
