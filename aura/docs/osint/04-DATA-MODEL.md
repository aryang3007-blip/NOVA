# OSINT Module — Deliverable 4: Data Model (TypeScript + SQL)

**Status:** DRAFT — produced per approval to proceed without per-deliverable gates.
**Date:** 2026-09-21
**Note on language:** the app is JSDoc-typed ESM (`checkJs`), not compiled TS —
these interfaces ship as `types/osint.d.ts` (same pattern as `types/external.d.ts`)
and are mirrored 1:1 as JSDoc `@typedef`s in `js/osint.js` and Python dict-shapes
in `server/osint/`. No build step is introduced.

---

## 1. TypeScript interfaces

```ts
// ── enums ────────────────────────────────────────────────────────────────
export type TargetClass = 'self_audit' | 'entity_infra' | 'claim_verify';
export type TargetType =
  | 'domain' | 'ip' | 'cidr' | 'asn' | 'email' | 'handle'
  | 'url' | 'image_ref' | 'claim_text';
export type RunState =
  | 'created' | 'queued' | 'running' | 'partial'
  | 'done' | 'failed' | 'cancelled' | 'refused';
export type ConfidenceLabel = 'unverified' | 'probable' | 'confirmed' | 'refuted';
export type ContactLevel = 'none' | 'light' | 'active';
export type EntityType =
  | 'domain' | 'subdomain' | 'ip' | 'cidr' | 'asn' | 'email'
  | 'handle' | 'organization' | 'registrar' | 'nameserver' | 'mx_host'
  | 'certificate' | 'url' | 'image' | 'claim' | 'threat_actor_ref';
export type AuditKind =
  | 'run' | 'refusal' | 'export' | 'av' | 'quarantine' | 'source' | 'retention';

// ── scope & runs ─────────────────────────────────────────────────────────
export interface ScopeBanner {
  targetClass: TargetClass;
  target: string;                 // display-masked where needed
  targetType: TargetType;
  depth: 'scan' | 'deep';
  activeAuthorized: boolean;      // rendered from the RUN ROW, never UI state
  ownershipAsserted: boolean;
  runId: string;
}

export interface Attestation {
  kind: 'ownership' | 'active_scan';
  text: string;                   // exact typed text
  sha256: string;                 // integrity pin
  capturedAt: number;             // epoch seconds
}

export interface InvestigationRun {
  runId: string;                  // ulid-ish, server-generated
  targetClass: TargetClass;
  target: string;
  targetType: TargetType;
  depth: 'scan' | 'deep';
  state: RunState;
  banner: ScopeBanner;
  attestations: Attestation[];
  plan: PlannedSource[];          // what the planner decided (audit-facing)
  stats: RunStats;
  degraded: string[];             // honest per-source skip/breaker notes
  retentionUntil: number;         // epoch seconds — janitor purges after
  createdAt: number;
  updatedAt: number;
}

export interface PlannedSource {
  sourceId: string;
  reason: string;                 // why included: 'class-match' | 'explicit' | …
  skipped?: string;               // set when planned-then-skipped ('quota-spent', …)
}

export interface RunStats {
  sourcesPlanned: number;
  sourcesSucceeded: number;
  sourcesFailed: number;
  sourcesSkipped: number;
  fetchesCached: number;          // served from cache inside TTL
  evidenceCount: number;
  findingCount: number;
  redactionCount: number;         // PII/secret redactions applied
  durationMs: number;
}

// ── evidence / findings / entities / links ──────────────────────────────
export interface Evidence {
  id: string;
  runId: string;
  source: string;                 // registry id
  observed_at: number;
  raw_ref: string;                // pointer to raw bytes/quote (truncated ≤ 500 chars)
  normalized_value: string;       // PII/secret-redacted, masked
  entity_id: string;
  confidence: number;             // 0..1 — per-evidence weight at creation
  derivation: string[];           // e.g. ['fetch#f881','normalize:mx-extract','resolve:e_mx']
}

export interface Finding {
  id: string;
  runId: string;
  label: ConfidenceLabel;
  title: string;
  detail: string;                 // inference sentences prefixed 'Inference: '
  entityIds: string[];
  evidenceIds: string[];          // INVARIANT: length ≥ 1 — enforced at insert
  observedAt: number;
}

export interface Entity {
  id: string;
  runId: string;
  type: EntityType;
  key: string;                    // normalized resolution key (lowercased, punycode, …)
  display: string;                // masked display form
  attributes: Record<string, string>;
  evidenceIds: string[];
}

export interface Link {
  runId: string;
  fromEntity: string;
  toEntity: string;
  relation: string;               // resolves_to | hosts | issued_for | cites | same_as | …
  weight: number;                 // 0..1 — maps to edge colour via label of best evidence
  evidenceId: string;             // INVARIANT: exactly 1 — every edge is sourced
}

export interface TimelineEvent {
  at: number;                     // epoch seconds (observed or asserted; flagged)
  kind: 'observed' | 'asserted';  // asserted = date found IN content (weaker)
  title: string;
  findingId: string;
  evidenceId: string;
}

export interface RunConfidence {
  score: number;                  // 0..100
  verdict: string;                // 'HIGH — …' | 'MEDIUM — …' | 'LOW — …' | 'CONTESTED — …'
  factors: string[];              // human-readable contributors
  byLabel: Record<ConfidenceLabel, number>;
}

// ── sources / cache / audit ──────────────────────────────────────────────
export interface SourceDef {      // = D2 registry entry (wire form adds live state)
  id: string; name: string;
  classes: TargetClass[];
  kind: 'api' | 'direct_fetch' | 'technique' | 'local';
  contact: ContactLevel;
  auth: 'none' | 'api_key' | 'token';
  hasCredential: boolean;         // resolved server-side from vault — never the secret
  rateLimit: string; concurrency: number;
  costPerCall: number; freeTier: string;
  ttlCacheDays: number;
  allowedTargets: TargetType[];
  legalNotes: string;
  enabled: boolean;               // kill switch
  breaker: 'closed' | 'open' | 'half_open';
  quotaLeft: number | null;
  authoritative: boolean;
}

export interface AuditEntry {
  seq: number;                    // AUTOINCREMENT — tamper-evident ordering
  at: number;
  kind: AuditKind;
  runId: string | null;
  actor: 'owner';
  summary: string;                // refusal entries: rule id + class, NEVER target PII
  detailJson: string;             // hashes/ids, never secrets
  hash: string;                   // sha256(prev_hash + canonical(entry)) — chain
}

export interface ExportBundle {
  format: 'json' | 'pdf';
  name: string; mime: string; sizeBytes: number; sha256: string;
  createdAt: number;
}
```

**Invariants (enforced in `osint_repo`, tested in D7):**
I-1 every `Finding.evidenceIds.length ≥ 1` · I-2 every `Link` carries exactly one
`evidenceId` · I-3 `Evidence.confidence ∈ [0,1]` · I-4 `AuditEntry.hash` chains
(I-4 verified by janitor; break = loud error, not silent) · I-5 masked values
(`…••••`) can never equal a raw secret (normalize-test).

## 2. SQL schema (SQLite — WAL, FK on, via `DatabaseManager`)

```sql
-- Runs ─────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS osint_runs (
  run_id        TEXT PRIMARY KEY,
  target_class  TEXT NOT NULL CHECK (target_class IN ('self_audit','entity_infra','claim_verify')),
  target        TEXT NOT NULL,               -- display-masked form only
  target_type   TEXT NOT NULL,
  depth         TEXT NOT NULL DEFAULT 'scan',
  state         TEXT NOT NULL DEFAULT 'created',
  banner_json   TEXT NOT NULL DEFAULT '{}',
  plan_json     TEXT NOT NULL DEFAULT '[]',
  stats_json    TEXT NOT NULL DEFAULT '{}',
  degraded_json TEXT NOT NULL DEFAULT '[]',
  retention_until INTEGER NOT NULL,          -- epoch s; janitor purges past this
  created_at    INTEGER NOT NULL,
  updated_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_state ON osint_runs(state);
CREATE INDEX IF NOT EXISTS idx_runs_ret   ON osint_runs(retention_until);

CREATE TABLE IF NOT EXISTS osint_attestations (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id     TEXT NOT NULL REFERENCES osint_runs(run_id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN ('ownership','active_scan')),
  text       TEXT NOT NULL,
  sha256     TEXT NOT NULL,
  captured_at INTEGER NOT NULL
);

-- Evidence / findings / entities / links ───────────────────────────────────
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
  evidence_ids_json TEXT NOT NULL DEFAULT '[]',   -- I-1 enforced in repo layer
  observed_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_f_run ON osint_findings(run_id);

CREATE TABLE IF NOT EXISTS osint_entities (
  id            TEXT PRIMARY KEY,
  run_id        TEXT NOT NULL REFERENCES osint_runs(run_id) ON DELETE CASCADE,
  type          TEXT NOT NULL,
  key           TEXT NOT NULL,                    -- resolution key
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
  evidence_id TEXT NOT NULL,                      -- I-2: exactly one, NOT NULL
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

-- Fetch cache (TTL from registry) ──────────────────────────────────────────
CREATE TABLE IF NOT EXISTS osint_fetch_cache (
  cache_key  TEXT PRIMARY KEY,                    -- sha256(source|normalized_input|params)
  source     TEXT NOT NULL,
  input      TEXT NOT NULL,                       -- normalized input (masked)
  body       TEXT NOT NULL,                       -- normalized payload (redacted)
  fetched_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cache_exp ON osint_fetch_cache(expires_at);

-- Source runtime state (kill switches + breakers + quotas) ─────────────────
CREATE TABLE IF NOT EXISTS osint_source_state (
  source_id     TEXT PRIMARY KEY,
  enabled       INTEGER NOT NULL DEFAULT 1,       -- kill switch
  breaker       TEXT NOT NULL DEFAULT 'closed',
  breaker_until INTEGER NOT NULL DEFAULT 0,
  fails         INTEGER NOT NULL DEFAULT 0,
  quota_used    INTEGER NOT NULL DEFAULT 0,
  quota_day     TEXT NOT NULL DEFAULT '',         -- UTC yyyy-mm-dd of quota_used
  updated_at    INTEGER NOT NULL DEFAULT 0
);

-- Audit (append-only — NO delete route; retention purges RUN data, never audit)
CREATE TABLE IF NOT EXISTS osint_audit (
  seq        INTEGER PRIMARY KEY AUTOINCREMENT,
  at_time    INTEGER NOT NULL,
  kind       TEXT NOT NULL,
  run_id     TEXT,                                -- nullable (source toggles have none)
  actor      TEXT NOT NULL DEFAULT 'owner',
  summary    TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}',
  hash       TEXT NOT NULL                        -- I-4 hash chain
);
CREATE INDEX IF NOT EXISTS idx_audit_kind ON osint_audit(kind, at_time);
```

## 3. Repository mapping (`persistence/repositories/osint_repo.py`)

Thin functions over `db.get_connection()` (thread-local, existing pattern):
`create_run / set_state / add_evidence (checks I-1..I-3) / add_finding /
upsert_entity / add_link / cache_get / cache_put / audit_append (chains I-4) /
source_state / purge_expired / delete_run`. No SQL outside this module (same rule
as every other repo: the `/db` page shows raw tables but writes go through repos).
