-- AURA migration 006 — OSINT module tables (see aura/docs/osint/04-DATA-MODEL.md).
-- Runs, evidence, findings, entities, links, timeline, fetch cache,
-- source runtime state (kill switches/breakers/quotas), append-only audit.

CREATE TABLE IF NOT EXISTS osint_runs (
  run_id        TEXT PRIMARY KEY,
  target_class  TEXT NOT NULL CHECK (target_class IN ('self_audit','entity_infra','claim_verify')),
  target        TEXT NOT NULL,
  target_type   TEXT NOT NULL,
  depth         TEXT NOT NULL DEFAULT 'scan',
  state         TEXT NOT NULL DEFAULT 'created',
  banner_json   TEXT NOT NULL DEFAULT '{}',
  plan_json     TEXT NOT NULL DEFAULT '[]',
  stats_json    TEXT NOT NULL DEFAULT '{}',
  degraded_json TEXT NOT NULL DEFAULT '[]',
  retention_until INTEGER NOT NULL,
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_state ON osint_runs(state);
CREATE INDEX IF NOT EXISTS idx_runs_ret ON osint_runs(retention_until);

CREATE TABLE IF NOT EXISTS osint_attestations (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id     TEXT NOT NULL REFERENCES osint_runs(run_id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN ('ownership','active_scan')),
  text       TEXT NOT NULL,
  sha256     TEXT NOT NULL,
  captured_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS osint_evidence (
  id               TEXT PRIMARY KEY,
  run_id           TEXT NOT NULL REFERENCES osint_runs(run_id) ON DELETE CASCADE,
  source           TEXT NOT NULL,
  observed_at      INTEGER NOT NULL,
  raw_ref          TEXT NOT NULL,
  normalized_value TEXT NOT NULL,
  entity_id        TEXT NOT NULL,
  confidence       REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  derivation_json  TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_ev_run ON osint_evidence(run_id);
CREATE INDEX IF NOT EXISTS idx_ev_ent ON osint_evidence(entity_id);

CREATE TABLE IF NOT EXISTS osint_findings (
  id           TEXT PRIMARY KEY,
  run_id       TEXT NOT NULL REFERENCES osint_runs(run_id) ON DELETE CASCADE,
  label        TEXT NOT NULL CHECK (label IN ('unverified','probable','confirmed','refuted')),
  title        TEXT NOT NULL,
  detail       TEXT NOT NULL,
  entity_ids_json   TEXT NOT NULL DEFAULT '[]',
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',
  observed_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f_run ON osint_findings(run_id);

CREATE TABLE IF NOT EXISTS osint_entities (
  id            TEXT PRIMARY KEY,
  run_id        TEXT NOT NULL REFERENCES osint_runs(run_id) ON DELETE CASCADE,
  type          TEXT NOT NULL,
  key           TEXT NOT NULL,
  display       TEXT NOT NULL,
  attributes_json   TEXT NOT NULL DEFAULT '{}',
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',
  UNIQUE (run_id, type, key)
);

CREATE TABLE IF NOT EXISTS osint_links (
  run_id      TEXT NOT NULL REFERENCES osint_runs(run_id) ON DELETE CASCADE,
  from_entity TEXT NOT NULL,
  to_entity   TEXT NOT NULL,
  relation    TEXT NOT NULL,
  weight      REAL NOT NULL CHECK (weight BETWEEN 0 AND 1),
  evidence_id TEXT NOT NULL,
  PRIMARY KEY (run_id, from_entity, to_entity, relation)
);

CREATE TABLE IF NOT EXISTS osint_timeline (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id     TEXT NOT NULL REFERENCES osint_runs(run_id) ON DELETE CASCADE,
  at_time    INTEGER NOT NULL,
  kind       TEXT NOT NULL CHECK (kind IN ('observed','asserted')),
  title      TEXT NOT NULL,
  finding_id TEXT NOT NULL,
  evidence_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tl_run ON osint_timeline(run_id, at_time);

CREATE TABLE IF NOT EXISTS osint_fetch_cache (
  cache_key  TEXT PRIMARY KEY,
  source     TEXT NOT NULL,
  input      TEXT NOT NULL,
  body       TEXT NOT NULL,
  fetched_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cache_exp ON osint_fetch_cache(expires_at);

CREATE TABLE IF NOT EXISTS osint_source_state (
  source_id     TEXT PRIMARY KEY,
  enabled       INTEGER NOT NULL DEFAULT 1,
  breaker       TEXT NOT NULL DEFAULT 'closed',
  breaker_until INTEGER NOT NULL DEFAULT 0,
  fails         INTEGER NOT NULL DEFAULT 0,
  quota_used    INTEGER NOT NULL DEFAULT 0,
  quota_day     TEXT NOT NULL DEFAULT '',
  updated_at    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS osint_audit (
  seq        INTEGER PRIMARY KEY AUTOINCREMENT,
  at_time    INTEGER NOT NULL,
  kind       TEXT NOT NULL,
  run_id     TEXT,
  actor      TEXT NOT NULL DEFAULT 'owner',
  summary    TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  hash       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_kind ON osint_audit(kind, at_time);
