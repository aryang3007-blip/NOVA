"""
AURA :: OSINT orchestrator — run lifecycle on worker threads.
==============================================================
create_run() validates → scope-gates → attests → plans → starts a worker
(or queues). execute_run() fetches in parallel, resolves, scores, reports.

Privacy design: the DB stores only the MASKED target (DPDP minimisation).
The real target lives in an in-process pending map consumed by the worker —
a restart loses queued real targets and the reaper fails those runs
honestly ('restart lost queued target — targets are masked at rest').
"""

import concurrent.futures
import hashlib
import secrets
import threading
import time

from server.osint import confidence, fetcher, normalize, planner, registry, resolve, scope

MAX_CONCURRENT_RUNS = 2
MAX_PARALLEL_FETCH = 6

_RUN_SEM = threading.Semaphore(MAX_CONCURRENT_RUNS)
_CANCEL = {}
_CANCEL_LOCK = threading.Lock()
_PENDING = {}
_PENDING_LOCK = threading.Lock()
_REAPER = {"started": False, "lock": threading.Lock()}


def new_run_id():
    return "%x%s" % (time.time_ns(), secrets.token_hex(4))


def _cancelled(run_id):
    with _CANCEL_LOCK:
        return bool(_CANCEL.get(run_id))


def create_run(params):
    """Create + start/queue a run. Returns the API envelope (never raises)."""
    from persistence.repositories import osint_repo
    p = params or {}
    tclass = str(p.get("targetClass") or "").strip()
    ttype = str(p.get("targetType") or "").strip()
    target = str(p.get("target") or "").strip()
    intent = str(p.get("intent") or "").strip()
    depth = p.get("depth") if p.get("depth") in ("scan", "deep") else "scan"
    now = int(time.time())
    run_id = new_run_id()
    masked = normalize.mask_target(ttype, target)
    retention_days = osint_repo.get_retention_days()
    banner = {"targetClass": tclass, "target": masked, "targetType": ttype,
              "depth": depth, "activeAuthorized": False,
              "ownershipAsserted": False, "runId": run_id}
    try:
        osint_repo.create_run(run_id, tclass, masked, ttype, depth, banner,
                              now + retention_days * 86400, now)
    except Exception as e:
        return {"ok": False, "code": "db_error",
                "message": "Could not create run: %s" % e}

    verdict = scope.check(tclass, ttype, target, intent)
    if not verdict["allowed"]:
        osint_repo.set_state(run_id, "refused", degraded=[verdict["rule"]])
        osint_repo.audit_append(kind="refusal", run_id=run_id,
                                summary="%s %s refused" % (verdict["rule"], tclass),
                                detail={"rule": verdict["rule"]})
        return {"ok": False, "code": "scope_refused", "rule": verdict["rule"],
                "message": verdict["message"], "alternative": verdict["alternative"],
                "runId": run_id, "banner": banner}

    need = scope.attestation_needed(tclass, ttype, p.get("sources"))
    ownership = str(p.get("ownership") or "").strip()
    authorization = str(p.get("authorization") or "").strip()
    if need == "ownership" and len(ownership) < 12:
        osint_repo.set_state(run_id, "refused", degraded=["R-10"])
        osint_repo.audit_append(kind="refusal", run_id=run_id,
                                summary="R-10 %s refused (no ownership)" % tclass,
                                detail={"rule": "R-10"})
        boundary, alt = scope.COPY["R-10"]
        return {"ok": False, "code": "needs_ownership", "rule": "R-10",
                "message": boundary + " Type your ownership assertion to continue.",
                "alternative": alt, "runId": run_id, "banner": banner}
    if need == "active_scan" and not scope.valid_auth_text(authorization, target):
        osint_repo.set_state(run_id, "refused", degraded=["R-8"])
        osint_repo.audit_append(kind="refusal", run_id=run_id,
                                summary="R-8 active probe refused (no valid authorization)",
                                detail={"rule": "R-8"})
        boundary, alt = scope.COPY["R-8"]
        return {"ok": False, "code": "needs_attestation", "rule": "R-8",
                "message": boundary + " It must be ≥40 chars, name the target, and state your basis.",
                "alternative": alt, "runId": run_id, "banner": banner}

    attestations = []
    if ownership:
        attestations.append(("ownership", ownership))
        banner["ownershipAsserted"] = True
    if authorization and need == "active_scan":
        attestations.append(("active_scan", authorization))
        banner["activeAuthorized"] = True
    for kind, text in attestations:
        osint_repo.save_attestation(
            run_id, kind, text, hashlib.sha256(text.encode()).hexdigest(), now)

    plan = planner.build(tclass, ttype, target, depth, p.get("sources"),
                         p.get("excludeSources"), p.get("maxSources"),
                         banner["activeAuthorized"])
    osint_repo.save_plan(run_id, plan, banner)

    with _PENDING_LOCK:
        _PENDING[run_id] = {"target": target, "ctx": {
            "run_id": run_id, "authorized_active": banner["activeAuthorized"],
            "auth_text": authorization or None, "depth": depth}}
    if _RUN_SEM.acquire(blocking=False):
        osint_repo.set_state(run_id, "running")
        t = threading.Thread(target=_worker, args=(run_id,), daemon=True,
                             name="osint-%s" % run_id[:8])
        t.start()
        state = "running"
    else:
        osint_repo.set_state(run_id, "queued")
        _ensure_reaper()
        state = "queued"
    osint_repo.audit_append(kind="run", run_id=run_id,
                            summary="%s %s %s (%s)" % (state, tclass, masked, depth),
                            detail={"state": state, "planned": len(plan["included"])})
    return {"ok": True, "runId": run_id, "state": state, "banner": banner}


def _worker(run_id):
    try:
        execute_run(run_id)
    finally:
        try:
            _RUN_SEM.release()
        except Exception:
            pass
        with _PENDING_LOCK:
            _PENDING.pop(run_id, None)


def execute_run(run_id):
    """The pipeline. Runs on a worker thread. Never raises out."""
    from persistence.repositories import osint_repo
    t0 = time.time()
    try:
        run = osint_repo.get_run(run_id)
    except Exception as e:
        return {"ok": False, "message": "run row missing: %s" % e}
    with _PENDING_LOCK:
        pend = _PENDING.get(run_id) or {}
    real_target = pend.get("target")
    ctx = pend.get("ctx") or {"run_id": run_id, "depth": run.get("depth", "scan")}
    if not real_target:
        osint_repo.set_state(run_id, "failed",
                             degraded=["restart lost queued target (targets are masked at rest)"])
        osint_repo.audit_append(kind="run", run_id=run_id,
                                summary="failed: queued target lost to restart", detail={})
        return {"ok": False, "message": "queued target unavailable"}

    plan = run.get("plan") or {}
    included = plan.get("included") or []
    skipped = list(plan.get("skipped") or [])
    degraded = ["%s: %s" % (s.get("id"), s.get("reason")) for s in skipped]
    normalized, stats = [], {"cached": 0, "redactions": 0}
    results_ok, results_bad = 0, 0

    if included:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=min(MAX_PARALLEL_FETCH, len(included))) as ex:
            futs = {ex.submit(fetcher.fetch_one, src, real_target,
                              run.get("target_type"), ctx): src for src in included}
            for fut in concurrent.futures.as_completed(futs):
                src = futs[fut]
                if _cancelled(run_id):
                    ex.shutdown(wait=False, cancel_futures=True)
                    break
                try:
                    r = fut.result()
                except Exception as e:
                    r = {"ok": False, "source": src.get("id"),
                         "reason": "worker-error", "note": "%s" % e}
                if r.get("ok"):
                    results_ok += 1
                    stats["cached"] += 1 if r.get("cached") else 0
                    res = r.get("result") or {}
                    stats["redactions"] += int(res.get("redactions") or 0)
                    normalized.append({"source": r.get("source"), "result": res})
                    for note in (res.get("notes") or []):
                        degraded.append("%s: %s" % (r.get("source"), note))
                elif r.get("skipped"):
                    degraded.append("%s: %s" % (r.get("source"), r.get("reason")))
                else:
                    results_bad += 1
                    degraded.append("%s: %s — %s" % (r.get("source"), r.get("reason"),
                                                    (r.get("note") or "")[:120]))

    if _cancelled(run_id):
        osint_repo.set_state(run_id, "cancelled", degraded=degraded)
        osint_repo.audit_append(kind="run", run_id=run_id,
                                summary="cancelled by owner", detail={})
        return {"ok": True, "state": "cancelled"}

    now = int(time.time())
    summary = resolve.build(run_id, normalized, now)
    findings = [{"label": f["label"]} for f in summary.get("findings", [])]
    score, verdict, factors, by_label = confidence.run_score(findings)
    try:
        rows = osint_repo.list_findings(run_id)
        if rows:
            first, evs = rows[0], rows[0].get("evidence_ids") or []
            if evs:
                osint_repo.add_event(run_id, run.get("created_at", now), "observed",
                                     "Run started (%s)" % run.get("depth", "scan"),
                                     first["id"], evs[0])
    except Exception:
        pass
    state = "partial" if degraded else "done"
    final_stats = {"sourcesPlanned": len(included) + len(skipped),
                   "sourcesSucceeded": results_ok, "sourcesFailed": results_bad,
                   "sourcesSkipped": len(skipped), "fetchesCached": stats["cached"],
                   "evidenceCount": summary.get("evidence", 0),
                   "findingCount": len(summary.get("findings", [])),
                   "redactionCount": stats["redactions"],
                   "durationMs": int((time.time() - t0) * 1000),
                   "score": score, "verdict": verdict, "factors": factors,
                   "byLabel": by_label}
    osint_repo.finish_run(run_id, state, final_stats, degraded)
    osint_repo.audit_append(kind="run", run_id=run_id,
                            summary="%s: score %d (%s)" % (state, score, verdict),
                            detail={"score": score, "findings": len(findings)})
    return {"ok": True, "state": state, "score": score}


def cancel_run(run_id):
    from persistence.repositories import osint_repo
    with _CANCEL_LOCK:
        _CANCEL[run_id] = True
    try:
        run = osint_repo.get_run(run_id)
    except Exception:
        return {"ok": False, "code": "run_not_found", "message": "No such run."}
    if (run.get("state") or "") in ("queued", "created"):
        osint_repo.set_state(run_id, "cancelled")
        return {"ok": True, "state": "cancelled"}
    return {"ok": True, "state": run.get("state"),
            "message": "Cancellation requested — the worker stops between phases."}


def delete_run(run_id):
    from persistence.repositories import osint_repo
    try:
        osint_repo.delete_run(run_id)
        return {"ok": True, "purged": True}
    except Exception as e:
        return {"ok": False, "code": "run_not_found", "message": "%s" % e}


def _ensure_reaper():
    with _REAPER["lock"]:
        if _REAPER["started"]:
            return
        _REAPER["started"] = True
    t = threading.Thread(target=_reaper_loop, daemon=True, name="osint-reaper")
    t.start()


def _reaper_loop():
    from persistence.repositories import osint_repo
    while True:
        time.sleep(5)
        try:
            queued = [r for r in osint_repo.list_runs(20)
                      if r.get("state") == "queued"][:3]
        except Exception:
            continue
        for r in queued:
            rid = r.get("run_id")
            with _PENDING_LOCK:
                has_target = rid in _PENDING
            if not has_target:
                try:
                    osint_repo.set_state(
                        rid, "failed",
                        degraded=["restart lost queued target (targets are masked at rest)"])
                except Exception:
                    pass
                continue
            if _RUN_SEM.acquire(blocking=False):
                try:
                    osint_repo.set_state(rid, "running")
                except Exception:
                    _RUN_SEM.release()
                    continue
                t = threading.Thread(target=_worker, args=(rid,), daemon=True,
                                     name="osint-%s" % rid[:8])
                t.start()
