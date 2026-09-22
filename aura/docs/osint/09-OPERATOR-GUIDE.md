# AURA OSINT — Operator Guide

Setup, sources, antivirus, retention, kill switches, and troubleshooting.
User-facing behavior: `08-USER-GUIDE.md`. Architecture/API: `03-ARCHITECTURE-API.md`.

## Components

| Piece | Location |
|---|---|
| Safety kernels (scope gate, confidence) | `server/osint/scope.py`, `server/osint/confidence.py` |
| Planner / fetcher / transports | `server/osint/planner.py`, `fetcher.py`, `transports.py` |
| Safe Fetch + quarantine | `server/osint/safefetch.py` |
| Antivirus hook + hash reputation | `server/osint/antivirus.py` |
| Orchestrator (runs, cancel) | `server/osint/orchestrator.py` |
| Reports (JSON + pure-Python PDF) | `server/osint/report.py` |
| Source registry | `server/osint/sources.json` + `registry.py` |
| Storage (runs, cache, audit, state) | `persistence/repositories/osint_repo.py` (shared AURA SQLite DB) |
| Bridge actions (`osint_*`) | `server/bridge.py` · route `/osint` in `server/serve.py` |
| Workspace UI | `pages/osint.html`, `js/osint.js`, `css/osint.css` |

## Flags and kill switches

| Switch | Where | Effect |
|---|---|---|
| `page.osint` | feature flags, default ON | Workspace page + dock button. Off = 404, rest of AURA unaffected |
| `pipe.osint` | feature flags, default ON | **Pipeline kill switch.** Off = `osint_*` actions refuse with `feature_off`; saved runs stay readable |
| Per-source `enabled` | `sources.json`, or DB config `osint.sources.{id}` (DB wins) | Planner skips the source with reason `source-disabled`, shown in the banner |

Kill-switch semantics are fail-closed and honest: disabled things are
reported as disabled, never silently dropped.

## Configuration

| Setting | Default | Notes |
|---|---|---|
| `osint.retentionDays` (app config) | 90 (clamped 1–3650) | Per-run `retention_until` is stamped at creation |
| `osint.sources.{id}` (app config) | — | Runtime override of any `sources.json` entry (e.g. disable, new quota) |
| API credentials | — | Named by each source's `vault_key`; unset key → source honestly reports `needs-key` |
| `AURA_DB_PATH` | platform data dir (`~/.aura` / `%LOCALAPPDATA%/AURA`) | Shared SQLite DB location (all of AURA, not just OSINT) |
| `AURA_OSINT_ALLOW_LOOPBACK=1` | unset | **Tests only.** Lets Safe Fetch reach 127.0.0.1. Never set in production |
| `AURA_OSINT_LIVE=1` | unset | Opt in to live-source tests (`test-osint-live.py`; not in `run-all.sh`) |

## Sources (`sources.json`)

Each entry declares: `contact` (`passive` | `active`), `transport`
(`http_json` | `http_text` | `dns` | `rdap` | `whois` | `none`), `endpoint`,
auth (`vault_key` + `auth_style`), `quota_per_day` (integer daily budget),
`timeout_s`, `max_bytes`, `cache_days`, `tos_gate`, `enabled`,
`authoritative` (counts toward `confirmed`/`refuted` — set only for real
registries), and for active sources an `attestation` text requirement.

To add a source: append an entry, restart (or reload), and run
`test-osint-registry.py` — it rejects unknown transports, active sources
without attestation rules, and bad quota/TTL values. `test-osint-live.py`
(smoke only, opt-in) exercises each real source once.

Over-allow protection: `quota_per_day` is enforced as a **daily** window in
SQLite (`quota-spent` skips the source for the day). Rate politeness between
calls uses per-source minimum intervals; HTTP 429/403/5xx trips a
per-source circuit breaker with backoff instead of hammering.

## Antivirus

- **Engine preference:** Windows Defender (`MpCmdRun`) → `clamscan`
  fallback → `none`. Detection never raises; with no engine, files simply
  stay quarantined (`verdict: missing`).
- **Quarantine:** `~/Documents/AURA/quarantine`, server-constructed filenames
  (`{run}_{sha16}_{sanitized}`). Bytes are hashed (SHA-256), scanned, and
  audit-logged (`kind: av`). Quarantined files are never opened or executed.
- **EICAR tripwire:** covered by `test-osint-safefetch.py` against a local
  stub server — verifies containment, hashing, AV hook, and audit row.
- **Hash reputation:** MalwareBazaar `get_info` lookup; the artifact bytes
  never leave the machine, only the SHA-256. Failure = `unknown`, never clean.
- **Release** (`osint_quarantine_release`): re-scans the file; `threat` or
  listed-hash blocks the release; otherwise requires explicit per-file
  `confirm=true`. Every outcome is audit-logged. Releases land in
  `~/Documents/AURA/osint-exports` prefixed `released-`.

To stand up ClamAV on a Linux host: install `clamav` + `clamav-freshclam`,
run `freshclam` once (then on a timer), and ensure `clamscan` is on PATH.
No AURA-side configuration is needed — the engine is probed at scan time.

## Retention and purge

- Each run carries `retention_until = created + osint.retentionDays`.
- The janitor is `osint_repo.purge_expired()` (deletes run + findings +
  evidence + entities + links + timeline + attestations; audit keeps an
  existence-only line). There is no HTTP endpoint for it by design — run it
  from cron / Task Scheduler:

```bash
python3 -c "import sys; sys.path.insert(0,'aura'); \
from persistence.repositories import osint_repo; \
print(osint_repo.purge_expired())"
```

- Owner delete (`osint_run_delete`) removes one run immediately; the audit
  row records deletion only (DPDP-style: no target, no findings).

## Audit log

Append-only, hash-chained (`seq`, `prev_hash` → `hash`) in SQLite. Refusals
log the rule id and intent class — never the target or PII. Verify the chain
with `osint_repo.audit_verify()` (returns `{ok, checked, bad_seq}`).
The workspace Audit tab shows the run-scoped slice; refusals and AV events
are visible there too.

## Troubleshooting

| Symptom | Check |
|---|---|
| Workspace 404 / no dock button | `page.osint` flag |
| `feature_off` on every action | `pipe.osint` flag (pipeline kill switch) |
| Banner `DEGRADED`, `needs-key` | Configure the source's `vault_key` credential |
| Banner `DEGRADED`, `quota-spent` | Daily budget hit; raises tomorrow, or bump `quota_per_day` |
| Banner `DEGRADED`, `breaker-open` | Source is erroring (429/403/5xx); breaker cools down automatically |
| Banner `DEGRADED`, `source-disabled` | Per-source kill switch (`enabled: false` or DB override) |
| Banner `DEGRADED`, `needs-attestation` | Active source planned but run lacks written authorization |
| PDF export fails | Should not happen (pure-Python builder) — check disk space and the run's evidence size vs `max_bytes` |
| AV verdict `missing` | No platform scanner found; install ClamAV (Linux) or enable Defender (Windows) |
| Quarantine release `av_blocked` | Scanner or MalwareBazaar flags it — working as designed; do not bypass |

## Test battery

Offline (in `run-all.sh`, all must stay green): `test-osint-scope` (63),
`test-osint-confidence` (21), `test-osint-fetch` (24),
`test-osint-safefetch` (28), `test-osint-registry` (19),
`test-osint-repo` (24), `test-osint-e2e` (16). Opt-in live:
`AURA_OSINT_LIVE=1 python3 tests/test-osint-live.py` (one polite call per
real source; never in CI).
