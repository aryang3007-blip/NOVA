"""
AURA :: OSINT Repository
========================
Runs, attestations, evidence, findings, entities, links, timeline,
fetch cache, source runtime state, and the append-only audit chain.

Invariants enforced here (D4): I-1 findings need ≥1 evidence id ·
I-2 links carry exactly one evidence id · I-3 confidence ∈ [0,1] ·
I-4 audit hash chain. No SQL outside this module.
"""

import hashlib
import json
import threading
import time
from typing import Any, Dict, List, Optional

from ..db import db_manager

_GENESIS = "GENESIS"
_ready_lock = threading.Lock()
_ready = False


def _jdump(obj):
    try:
        return json.dumps(obj, ensure_ascii=True, sort_keys=True)
    except Exception:
        return "{}"


def _jload(text, default):
    try:
        v = json.loads(text or "")
        return v if isinstance(v, type(default)) else default
    except Exception:
        return default


class OsintRepository:
    def __init__(self, manager=None):
        self.manager = manager or db_manager

    def _conn(self):
        global _ready
        if not _ready:
            with _ready_lock:
                if not _ready:
                    try:
                        self.manager.initialize()
                    except Exception:
                        pass
                    _ready = True
        return self.manager.get_connection()

    @staticmethod
    def _row(r):
        return dict(r) if r is not None else None

    # ── runs ──────────────────────────────────────────────────────────────
    def create_run(self, run_id, target_class, target, target_type, depth,
                   banner, retention_until, created_at):
        conn = self._conn()
        with conn:
            conn.execute(
                "INSERT INTO osint_runs (run_id, target_class, target, target_type,"
                " depth, state, banner_json, retention_until, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, 'created', ?, ?, ?, ?)",
                (run_id, target_class, target, target_type, depth,
                 _jdump(banner or {}), int(retention_until), int(created_at),
                 int(created_at)))

    def get_run(self, run_id):
        conn = self._conn()
        r = self._row(conn.execute("SELECT * FROM osint_runs WHERE run_id = ?",
                                   (run_id,)).fetchone())
        if not r:
            raise KeyError("no such run: %s" % run_id)
        r["banner"] = _jload(r.pop("banner_json", "{}"), {})
        r["plan"] = _jload(r.pop("plan_json", "{}"), {})
        r["stats"] = _jload(r.pop("stats_json", "{}"), {})
        r["degraded"] = _jload(r.pop("degraded_json", "[]"), [])
        return r

    def list_runs(self, limit=20):
        conn = self._conn()
        rows = conn.execute("SELECT * FROM osint_runs ORDER BY created_at DESC LIMIT ?",
                            (max(1, min(int(limit or 20), 200)),)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["banner"] = _jload(d.pop("banner_json", "{}"), {})
            d["stats"] = _jload(d.pop("stats_json", "{}"), {})
            d.pop("plan_json", None)
            d.pop("degraded_json", None)
            out.append(d)
        return out

    def set_state(self, run_id, state, stats=None, degraded=None):
        conn = self._conn()
        if stats is not None and degraded is not None:
            conn.execute("UPDATE osint_runs SET state=?, stats_json=?, degraded_json=?,"
                         " updated_at=? WHERE run_id=?",
                         (state, _jdump(stats), _jdump(degraded), int(time.time()), run_id))
        elif degraded is not None:
            conn.execute("UPDATE osint_runs SET state=?, degraded_json=?, updated_at=?"
                         " WHERE run_id=?",
                         (state, _jdump(degraded), int(time.time()), run_id))
        else:
            conn.execute("UPDATE osint_runs SET state=?, updated_at=? WHERE run_id=?",
                         (state, int(time.time()), run_id))
        conn.commit()

    def save_plan(self, run_id, plan, banner=None):
        conn = self._conn()
        if banner is not None:
            conn.execute("UPDATE osint_runs SET plan_json=?, banner_json=?, updated_at=?"
                         " WHERE run_id=?",
                         (_jdump(plan or {}), _jdump(banner), int(time.time()), run_id))
        else:
            conn.execute("UPDATE osint_runs SET plan_json=?, updated_at=? WHERE run_id=?",
                         (_jdump(plan or {}), int(time.time()), run_id))
        conn.commit()

    def finish_run(self, run_id, state, stats, degraded):
        self.set_state(run_id, state, stats=stats or {}, degraded=degraded or [])

    def save_attestation(self, run_id, kind, text, sha256, captured_at):
        conn = self._conn()
        with conn:
            conn.execute("INSERT INTO osint_attestations (run_id, kind, text, sha256,"
                         " captured_at) VALUES (?, ?, ?, ?, ?)",
                         (run_id, kind, text, sha256, int(captured_at)))

    def list_attestations(self, run_id):
        conn = self._conn()
        return [dict(r) for r in conn.execute(
            "SELECT kind, sha256, captured_at FROM osint_attestations WHERE run_id = ?"
            " ORDER BY id", (run_id,)).fetchall()]

    def progress(self, run_id):
        """Approximate per-source progress for status polling."""
        run = self.get_run(run_id)
        plan = run.get("plan") or {}
        included = plan.get("included") or []
        total = len(included)
        conn = self._conn()
        done = conn.execute("SELECT COUNT(DISTINCT source) FROM osint_evidence"
                            " WHERE run_id = ?", (run_id,)).fetchone()[0]
        return {"doneSources": done, "totalSources": total,
                "pct": (100 * done // total) if total else 0}

    # ── evidence / findings / entities / links / timeline ──────────────────
    def add_evidence(self, ev_id, run_id, source, observed_at, raw_ref,
                     normalized_value, entity_id, conf, derivation,
                     upstream=None, stance="supports"):
        if not isinstance(conf, (int, float)) or not 0.0 <= float(conf) <= 1.0:
            raise ValueError("I-3: confidence must be within [0,1]")
        if not entity_id:
            raise ValueError("evidence needs an entity_id")
        conn = self._conn()
        with conn:
            conn.execute(
                "INSERT INTO osint_evidence (id, run_id, source, observed_at, raw_ref,"
                " normalized_value, entity_id, confidence, derivation_json)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ev_id, run_id, source, int(observed_at), raw_ref, normalized_value,
                 entity_id, float(conf),
                 _jdump((derivation or []) + (["upstream:%s" % upstream] if upstream else [])
                        + (["stance:%s" % stance] if stance and stance != "supports" else []))))

    def list_evidence(self, run_id):
        conn = self._conn()
        rows = conn.execute("SELECT * FROM osint_evidence WHERE run_id = ?"
                            " ORDER BY observed_at, id", (run_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["derivation"] = _jload(d.pop("derivation_json", "[]"), [])
            out.append(d)
        return out

    def get_evidence(self, ev_id):
        conn = self._conn()
        r = self._row(conn.execute("SELECT * FROM osint_evidence WHERE id = ?",
                                   (ev_id,)).fetchone())
        if not r:
            raise KeyError("no such evidence: %s" % ev_id)
        r["derivation"] = _jload(r.pop("derivation_json", "[]"), [])
        return r

    def add_finding(self, fid, run_id, label, title, detail, entity_ids,
                    evidence_ids, observed_at):
        if not evidence_ids:
            raise ValueError("I-1: a finding needs at least one evidence id")
        if label not in ("unverified", "probable", "confirmed", "refuted"):
            raise ValueError("bad label: %r" % label)
        conn = self._conn()
        with conn:
            conn.execute(
                "INSERT INTO osint_findings (id, run_id, label, title, detail,"
                " entity_ids_json, evidence_ids_json, observed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (fid, run_id, label, title, detail, _jdump(list(entity_ids or [])),
                 _jdump(list(evidence_ids)), int(observed_at)))

    def list_findings(self, run_id, label=None):
        conn = self._conn()
        if label:
            rows = conn.execute("SELECT * FROM osint_findings WHERE run_id = ? AND label = ?"
                                " ORDER BY observed_at, id", (run_id, label)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM osint_findings WHERE run_id = ?"
                                " ORDER BY observed_at, id", (run_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["entity_ids"] = _jload(d.pop("entity_ids_json", "[]"), [])
            d["evidence_ids"] = _jload(d.pop("evidence_ids_json", "[]"), [])
            out.append(d)
        return out

    def upsert_entity(self, eid, run_id, etype, ekey, display, attributes):
        conn = self._conn()
        cur = conn.execute("SELECT attributes_json FROM osint_entities WHERE id = ?",
                           (eid,)).fetchone()
        if cur is None:
            with conn:
                conn.execute("INSERT INTO osint_entities (id, run_id, type, key, display,"
                             " attributes_json) VALUES (?, ?, ?, ?, ?, ?)",
                             (eid, run_id, etype, ekey, display,
                              _jdump(attributes or {})))
        elif attributes:
            merged = _jload(cur[0], {})
            merged.update(attributes)
            with conn:
                conn.execute("UPDATE osint_entities SET attributes_json = ?, display = ?"
                             " WHERE id = ?", (_jdump(merged), display, eid))

    def ensure_entity(self, eid, run_id, etype, ekey):
        conn = self._conn()
        with conn:
            conn.execute("INSERT OR IGNORE INTO osint_entities (id, run_id, type, key,"
                         " display) VALUES (?, ?, ?, ?, ?)",
                         (eid, run_id, etype, ekey, ekey))

    def entity_add_evidence(self, eid, ev_id):
        conn = self._conn()
        cur = conn.execute("SELECT evidence_ids_json FROM osint_entities WHERE id = ?",
                           (eid,)).fetchone()
        ids = _jload(cur[0] if cur else "[]", [])
        if ev_id not in ids:
            ids.append(ev_id)
            with conn:
                conn.execute("UPDATE osint_entities SET evidence_ids_json = ? WHERE id = ?",
                             (_jdump(ids), eid))

    def list_entities(self, run_id):
        conn = self._conn()
        rows = conn.execute("SELECT * FROM osint_entities WHERE run_id = ?"
                            " ORDER BY type, key", (run_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["attributes"] = _jload(d.pop("attributes_json", "{}"), {})
            d["evidence_ids"] = _jload(d.pop("evidence_ids_json", "[]"), [])
            out.append(d)
        return out

    def add_link(self, run_id, from_entity, to_entity, relation, weight, evidence_id):
        if not evidence_id:
            raise ValueError("I-2: a link needs exactly one evidence id")
        conn = self._conn()
        with conn:
            conn.execute("INSERT OR IGNORE INTO osint_links (run_id, from_entity,"
                         " to_entity, relation, weight, evidence_id)"
                         " VALUES (?, ?, ?, ?, ?, ?)",
                         (run_id, from_entity, to_entity, relation,
                          max(0.0, min(1.0, float(weight))), evidence_id))

    def list_links(self, run_id):
        conn = self._conn()
        return [dict(r) for r in conn.execute(
            "SELECT * FROM osint_links WHERE run_id = ?", (run_id,)).fetchall()]

    def add_event(self, run_id, at_time, kind, title, finding_id, evidence_id):
        conn = self._conn()
        with conn:
            conn.execute("INSERT INTO osint_timeline (run_id, at_time, kind, title,"
                         " finding_id, evidence_id) VALUES (?, ?, ?, ?, ?, ?)",
                         (run_id, int(at_time), kind, title, finding_id, evidence_id))

    def list_timeline(self, run_id):
        conn = self._conn()
        out = []
        for r in conn.execute(
                "SELECT * FROM osint_timeline WHERE run_id = ? ORDER BY at_time, id",
                (run_id,)).fetchall():
            d = dict(r)
            d["at"] = d.pop("at_time")  # D4 wire name
            out.append(d)
        return out

    # ── fetch cache ─────────────────────────────────────────────────────────
    def cache_get(self, cache_key):
        conn = self._conn()
        r = conn.execute("SELECT body, expires_at FROM osint_fetch_cache WHERE cache_key = ?",
                         (cache_key,)).fetchone()
        if not r:
            return None
        if int(r[1]) <= int(time.time()):
            with conn:
                conn.execute("DELETE FROM osint_fetch_cache WHERE cache_key = ?",
                             (cache_key,))
            return None
        return r[0]

    def cache_has(self, cache_key):
        return self.cache_get(cache_key) is not None

    def cache_put(self, cache_key, source, input_masked, body, ttl_days):
        now = int(time.time())
        conn = self._conn()
        with conn:
            conn.execute("INSERT OR REPLACE INTO osint_fetch_cache (cache_key, source,"
                         " input, body, fetched_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
                         (cache_key, source, input_masked, body, now,
                          now + int(ttl_days) * 86400))

    # ── source runtime state (kill switch / breaker / quota) ────────────────
    def get_source_state(self, source_id):
        conn = self._conn()
        r = self._row(conn.execute("SELECT * FROM osint_source_state WHERE source_id = ?",
                                   (source_id,)).fetchone())
        if r is None:
            with conn:
                conn.execute("INSERT OR IGNORE INTO osint_source_state (source_id)"
                             " VALUES (?)", (source_id,))
            r = {"source_id": source_id, "enabled": 1, "breaker": "closed",
                 "breaker_until": 0, "fails": 0, "quota_used": 0, "quota_day": ""}
        return dict(r)

    def list_source_states(self):
        conn = self._conn()
        return [dict(r) for r in conn.execute("SELECT * FROM osint_source_state").fetchall()]

    def set_enabled(self, source_id, enabled):
        conn = self._conn()
        with conn:
            conn.execute("INSERT INTO osint_source_state (source_id, enabled, updated_at)"
                         " VALUES (?, ?, ?) ON CONFLICT(source_id) DO UPDATE SET"
                         " enabled = excluded.enabled, updated_at = excluded.updated_at",
                         (source_id, 1 if enabled else 0, int(time.time())))

    def breaker_fail(self, source_id, max_fails=3, cooldown_s=300):
        st = self.get_source_state(source_id)
        fails = int(st.get("fails") or 0) + 1
        conn = self._conn()
        if fails >= max_fails:
            with conn:
                conn.execute("UPDATE osint_source_state SET fails=?, breaker='open',"
                             " breaker_until=?, updated_at=? WHERE source_id=?",
                             (fails, int(time.time()) + cooldown_s, int(time.time()),
                              source_id))
            return "open"
        with conn:
            conn.execute("UPDATE osint_source_state SET fails=?, updated_at=?"
                         " WHERE source_id=?", (fails, int(time.time()), source_id))
        return st.get("breaker") or "closed"

    def breaker_success(self, source_id):
        conn = self._conn()
        with conn:
            conn.execute("UPDATE osint_source_state SET fails=0, breaker='closed',"
                         " breaker_until=0, updated_at=? WHERE source_id=?",
                         (int(time.time()), source_id))

    def _today(self):
        return time.strftime("%Y-%m-%d", time.gmtime())

    def quota_remaining(self, source_id, limit):
        st = self.get_source_state(source_id)
        if st.get("quota_day") != self._today():
            return int(limit)
        return int(limit) - int(st.get("quota_used") or 0)

    def quota_consume(self, source_id, limit):
        today = self._today()
        st = self.get_source_state(source_id)
        used = 0 if st.get("quota_day") != today else int(st.get("quota_used") or 0)
        if used >= int(limit):
            return False
        conn = self._conn()
        with conn:
            conn.execute("UPDATE osint_source_state SET quota_used=?, quota_day=?,"
                         " updated_at=? WHERE source_id=?",
                         (used + 1, today, int(time.time()), source_id))
        return True

    # ── audit (append-only, hash-chained) ───────────────────────────────────
    def audit_append(self, kind, run_id=None, summary="", detail=None, actor="owner"):
        conn = self._conn()
        last = conn.execute("SELECT hash FROM osint_audit ORDER BY seq DESC LIMIT 1"
                            ).fetchone()
        prev = last[0] if last else _GENESIS
        at = int(time.time())
        detail_json = _jdump(detail or {})
        canonical = _jdump({"prev": prev, "at": at, "kind": kind,
                            "run_id": run_id, "actor": actor,
                            "summary": summary, "detail": detail or {}})
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        with conn:
            conn.execute("INSERT INTO osint_audit (at_time, kind, run_id, actor, summary,"
                         " detail_json, hash) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (at, kind, run_id, actor, summary, detail_json, digest))
        return digest

    def audit_list(self, limit=50, kind=None):
        conn = self._conn()
        if kind:
            rows = conn.execute("SELECT * FROM osint_audit WHERE kind = ? ORDER BY seq DESC"
                                " LIMIT ?", (kind, max(1, min(int(limit or 50), 500)))).fetchall()
        else:
            rows = conn.execute("SELECT * FROM osint_audit ORDER BY seq DESC LIMIT ?",
                                (max(1, min(int(limit or 50), 500)),)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = _jload(d.pop("detail_json", "{}"), {})
            d["at"] = d.pop("at_time")  # D4 wire name
            out.append(d)
        return out

    def verify_chain(self):
        """Recompute the hash chain. Returns (ok, bad_seq_or_None)."""
        conn = self._conn()
        rows = conn.execute("SELECT * FROM osint_audit ORDER BY seq").fetchall()
        prev = _GENESIS
        for r in rows:
            d = dict(r)
            canonical = _jdump({"prev": prev, "at": d["at_time"], "kind": d["kind"],
                                "run_id": d["run_id"], "actor": d["actor"],
                                "summary": d["summary"],
                                "detail": _jload(d.get("detail_json", "{}"), {})})
            if hashlib.sha256(canonical.encode()).hexdigest() != d["hash"]:
                return False, d["seq"]
            prev = d["hash"]
        return True, None

    # ── retention / deletion ────────────────────────────────────────────────
    def get_retention_days(self):
        try:
            from .config_repo import config_repo
            v = config_repo.get("osint.retentionDays", 90)
            return max(1, min(int(v), 3650))
        except Exception:
            return 90

    def set_retention_days(self, days):
        from .config_repo import config_repo
        days = max(1, min(int(days), 3650))
        config_repo.set("osint.retentionDays", days)
        return days

    def purge_expired(self):
        now = int(time.time())
        conn = self._conn()
        rows = conn.execute("SELECT run_id FROM osint_runs WHERE retention_until <= ?",
                            (now,)).fetchall()
        count = 0
        for (rid,) in rows:
            self.delete_run(rid, _audit=False)
            count += 1
        if count:
            self.audit_append(kind="retention", summary="janitor purged %d run(s)" % count,
                              detail={"runs": count})
        return {"runs": count}

    def delete_run(self, run_id, _audit=True):
        conn = self._conn()
        with conn:
            for table in ("osint_timeline", "osint_links", "osint_findings",
                          "osint_evidence", "osint_entities", "osint_attestations"):
                conn.execute("DELETE FROM %s WHERE run_id = ?" % table, (run_id,))
            cur = conn.execute("DELETE FROM osint_runs WHERE run_id = ?", (run_id,))
            if cur.rowcount == 0:
                raise KeyError("no such run: %s" % run_id)
        if _audit:
            # existence record only — no target, no findings (DPDP delete).
            self.audit_append(kind="run", run_id=run_id,
                              summary="run deleted by owner",
                              detail={"deleted": True, "deleted_at": int(time.time())})

    # ── results assembly ────────────────────────────────────────────────────
    def results(self, run_id):
        run = self.get_run(run_id)
        findings = self.list_findings(run_id)
        ev_rows = self.list_evidence(run_id)
        by_id = {e["id"]: e for e in ev_rows}
        for f in findings:
            f["evidence"] = [by_id[i] for i in (f.get("evidence_ids") or []) if i in by_id]
        return {"banner": run.get("banner"), "state": run.get("state"),
                "stats": run.get("stats"), "degraded": run.get("degraded"),
                "findings": findings, "entities": self.list_entities(run_id),
                "links": self.list_links(run_id),
                "timeline": self.list_timeline(run_id)}


osint_repo = OsintRepository()
