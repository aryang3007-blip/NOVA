# OSINT Module — Deliverable 3: Architecture + API Contracts

**Status:** DRAFT — produced per approval to proceed without per-deliverable gates.
**Date:** 2026-09-21

---

## 1. Architecture

### 1.1 Where it lives (repo conventions respected)

```text
aura/
├── osint.html                  # /osint page (Master-Controls-gated: page.osint)
├── css/osint.css               # workspace styles (glass/rail, matches live.css idiom)
├── js/osint.js                 # ESM workspace (imports localActions only)
├── js/actions/local-actions.js # + osintRun/osintCancel/osintExport helpers
├── server/
│   ├── serve.py                # + /osint route; /api/db/osint/* reads; bridge token gate
│   ├── bridge.py               # + osint_* command actions (gated by pipe.osint)
│   └── osint/                  # NEW — the module (stdlib only, no new deps)
│       ├── __init__.py
│       ├── sources.json        # the registry (D2) — overridable by DB config
│       ├── registry.py         # load/validate registry, kill-switch state
│       ├── scope.py            # intent parse + scope gate (allow/deny + attestation)
│       ├── planner.py          # source plan from registry (passive-first, quotas)
│       ├── fetcher.py          # parallel fetch: cache → breaker → Safe Fetch
│       ├── safefetch.py        # AV-grade fetch: allowlists, caps, SSRF guard, quarantine
│       ├── antivirus.py        # platform AV orchestration + hash reputation
│       ├── normalize.py        # redact PII/secrets, extract fields per adapter
│       ├── resolve.py          # entity resolution + link graph builder
│       ├── confidence.py       # corroboration + confidence math (pure functions)
│       ├── orchestrator.py     # run lifecycle on a worker thread
│       └── report.py           # JSON bundle + PDF builders
├── persistence/
│   ├── repositories/osint_repo.py  # NEW — runs/evidence/findings/cache/audit
│   └── api.py                      # + /api/db/osint/* query routes
└── tests/test-osint-*.py           # NEW — D7 suites
```

### 1.2 Data-flow diagram

```text
                        ┌──────────────────────────────┐
                        │  /osint workspace (js/osint) │
                        │  scope banner · findings ·   │
                        │  graph · timeline · report   │
                        └──────┬───────────────┬───────┘
               commands (auth) │               │ queries (same-origin reads)
                               ▼               ▼
                    ┌──────────────────┐  ┌────────────────────────┐
                    │ /api/action      │  │ /api/db/osint/*        │
                    │ osint_* (bridge, │  │ status · results ·     │
                    │ token + pipe.    │  │ findings · audit ·     │
                    │ osint gate)      │  │ sources (kill switch)  │
                    └────────┬─────────┘  └───────────┬────────────┘
                             ▼                        ▼
                    ┌──────────────────────────────────────────┐
                    │            ORCHESTRATOR (worker thread)    │
                    │                                          │
                    │  scope gate → attest? → plan → fetch ─┐   │
                    │    (deny = refuse-and-log, stop)      │   │
                    │  normalize → resolve → link → score   │   │
                    │    → report → audit → retention tag   │   │
                    └──────┬───────────────────────┬────────┘   │
                           │                       │            │
              ┌────────────▼────────┐   ┌──────────▼────────┐   │
              │  FETCH POOL         │   │  SQLite (osint_*) │◄──┘
              │  per-source caps ·  │   │  runs · evidence ·│
              │  cache(TTL) ·       │──▶│  cache · audit    │
              │  breaker(429/403)   │   │  (via osint_repo) │
              └────────────┬────────┘   └───────────────────┘
                           ▼
              ┌────────────────────────┐
              │  SAFE FETCH + AV       │
              │  allowlist · caps ·    │──▶ quarantine/ + SHA-256
              │  SSRF guard · AV scan  │──▶ audit verdict
              │  hash reputation       │
              └────────────┬───────────┘
                           ▼
              ┌────────────────────────┐
              │  SOURCES (D2 registry) │
              │  RDAP · CT · DoH · HIBP│
              │  Wayback · OTX · …     │
              └────────────────────────┘
```

Commands vs queries (CQRS-lite, matching existing seams):

- **Commands** go through the **action bridge** (`/api/action`, token-gated,
  requires `--allow-actions`, gated by `pipe.osint`): create run, cancel run,
  export bundle, delete run, quarantine release, AV rescan.
- **Queries** go through the **persistence API** (`/api/db/osint/*`, same-origin
  local reads, no token — same as every other `/api/db/*` route): run status,
  results, findings, entities, links, timeline, audit, source states.
- Kill switch is a **query-side POST** (`/api/db/osint/sources/{id}`) like the
  existing flags API — it must work even when the bridge is off.

### 1.3 Run state machine

```text
created → queued → running → done
                    │  ├────→ partial   (breaker/degrade/skip — still reportable)
                    │  └────→ failed     (unexpected error — honest message)
                    └────→ refused       (scope gate deny — terminal, logged)
                         (cancelled — owner action, terminal)
```

- Runs execute on a **worker thread** (server is `ThreadedHTTPServer`; one worker
  per run, max 2 concurrent runs, extra creates get `429 code=run_busy`).
- Progress is polled (`GET status` every 2 s) — no websocket; matches the app's
  polling idioms (voice events long-poll stays untouched).
- Budgets: default SCAN ≤ 60 s / ≤ 8 sources; DEEP ≤ 10 min / ≤ 20 sources.
  Timeout → `partial` with per-source accounting, never silent truncation.

### 1.4 Component responsibilities

| Component | Owns | Must never |
|-----------|------|------------|
| `scope.py` | Target-class validation, refusal rules R-1…R-10, attestation capture/verify | Fetch anything; denial must precede all I/O |
| `registry.py` | Registry load/validate, `enabled` state, quota budgets | Import adapters (config only) |
| `planner.py` | Source plan: class-filter → enabled → breaker-closed → quota → contact rules | Contact network |
| `fetcher.py` | Cache lookup/store, concurrency caps, breaker, retries w/ backoff | Parse domain semantics |
| `safefetch.py` | Allowlist/caps/redirects/SSRF guard, quarantine writes, hashing | Execute or render content |
| `antivirus.py` | Defender/clamscan invocation, MalwareBazaar hash lookup, verdicts | Upload artifact bytes anywhere |
| `normalize.py` | Per-source field extraction, PII/secret redaction, observed_at stamping | Assert confidence |
| `resolve.py` | Entity keys, merges, link edges + weights | Create assertions without evidence ids |
| `confidence.py` | Pure scoring: corroboration, independence, verdicts | Do I/O (unit-testable, D7) |
| `orchestrator.py` | Lifecycle, worker threads, progress, cancellation, audit writes | Bypass scope/planner order |
| `report.py` | JSON bundle + PDF from stored rows (re-runnable offline) | Re-fetch |

---

## 2. API contracts

Envelope: `{ok: bool, ...}` + HTTP code. Errors: `{ok:false, code, message}`.
Codes: `scope_refused` `needs_attestation` `needs_ownership` `source_disabled`
`breaker_open` `run_busy` `run_not_found` `quota_spent` `feature_off`
`needs_setup` (bridge off) `bad_target` `export_failed`.

### 2.1 Commands (bridge `/api/action`, token required)

**`osint_run_create`** — create + enqueue a run.

```jsonc
// params
{ "targetClass": "self_audit" | "entity_infra" | "claim_verify",
  "target": "me@example.com",            // domain|ip|cidr|asn|email|handle|url|image_ref|claim_text
  "targetType": "email",                 // explicit — no guessing
  "depth": "scan" | "deep",              // default scan
  "sources": ["rdap", "crtsh"],          // optional allowlist; default = planner decides
  "excludeSources": ["shodan"],          // optional
  "ownership": "I assert me@example.com is my own email. <name> 2026-09-21.",
  "authorization": null,                 // active-scan attestation text (entity_infra active only)
  "maxSources": 8 }
// result (202 semantics inside 200 — matches bridge style)
{ "ok": true, "runId": "01J…", "state": "queued", "banner": {
    "targetClass": "self_audit", "target": "me@example.com",
    "activeAuthorized": false, "depth": "scan" } }
// refusal
{ "ok": false, "code": "scope_refused", "rule": "R-2",
  "message": "I don't do phone-number…", "alternative": "…", "runId": "01J…" }
```

**`osint_run_cancel`** `{runId}` → `{ok, state:"cancelled"}`.
**`osint_run_delete`** `{runId}` → `{ok, purged:true}` (DPDP delete-on-request).
**`osint_export`** `{runId, format:"json"|"pdf"}` → `{ok, file:{name, mime, sizeBytes, sha256}, download:"/api/db/osint/runs/{id}/export?format=json"}` — file materialized under `~/Documents/AURA/osint-exports/` (bridge path jail applies).
**`osint_quarantine_release`** `{runId, sha256, confirm:true}` → `{ok}` / `{ok:false, code:"av_blocked"}`.
**`osint_capabilities`** `{}` → `{ok, sources:[{id,name,enabled,needsKey,hasKey}], activeProbesArmed:false, av:{defender:true, clamscan:false}, retentionDays:90}`.

### 2.2 Queries (`/api/db/osint/*`, same-origin reads)

| Method + path | Purpose | Response |
|---|---|---|
| `GET /api/db/osint/runs?limit=20` | List runs (newest first) | `{ok, runs:[{runId, targetClass, target, state, confidence, createdAt, …}]}` |
| `GET /api/db/osint/runs/{id}/status` | Poll progress | `{ok, state, progress:{doneSources, totalSources, pct}, banner, degraded:[…]}` |
| `GET /api/db/osint/runs/{id}/results` | Full results (findings+entities+links+timeline+confidence) | `{ok, banner, confidence, findings, entities, links, timeline, stats, redactions}` |
| `GET /api/db/osint/runs/{id}/findings?label=probable` | Findings table (filterable) | `{ok, findings:[…]}` — each finding embeds `evidence[]` |
| `GET /api/db/osint/runs/{id}/evidence/{eid}` | Single evidence + derivation chain | `{ok, evidence, derivation:[…]}` |
| `GET /api/db/osint/runs/{id}/export?format=json\|pdf` | Download export bytes | file bytes w/ `Content-Disposition: attachment` |
| `GET /api/db/osint/audit?limit=50&kind=refusal` | Audit log (`run\|refusal\|export\|av\|quarantine\|source`) | `{ok, entries:[…]}` (append-only; no DELETE route exists) |
| `GET /api/db/osint/sources` | Registry + live state | `{ok, sources:[{id, name, classes, contact, enabled, breaker, quotaLeft, legal_notes, …}]}` |
| `POST /api/db/osint/sources/{id}` | **Kill switch** `{enabled:bool}` | `{ok, id, enabled}` — immediate, incl. mid-run |
| `POST /api/db/osint/retention` | `{days}` set window / `{purge:true}` run janitor now | `{ok, retentionDays, purged:{runs, bytes}}` |

### 2.3 Finding / evidence shapes (wire format; canonical model in D4)

```jsonc
{ "id": "f_…", "label": "probable", "title": "MX handled by Google Workspace",
  "detail": "…", "entities": ["e_domain", "e_mx"], "observedAt": 1758…,
  "evidence": [
    { "id": "ev_…", "source": "doh_cloudflare", "observed_at": 1758…,
      "raw_ref": "dig MX example.com → aspmx.l.google.com",
      "normalized_value": "aspmx.l.google.com", "entity_id": "e_mx",
      "confidence": 0.9, "derivation": ["fetch#881", "normalize:mx-extract"] } ] }
```

Graph edge colour: `confirmed #22c55e` · `probable #eab308` · `unverified #6b7280` ·
`refuted #ef4444` (claim_verify contradictions).
