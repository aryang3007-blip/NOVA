# OSINT Module — Deliverable 7: Test Plan

**Status:** DRAFT — produced per approval to proceed without per-deliverable gates.
**Date:** 2026-09-21
**Suites (new, all runnable offline unless marked LIVE):**
`tests/test-osint-scope.py · test-osint-confidence.py · test-osint-fetch.py ·
test-osint-safefetch.py · test-osint-registry.py · test-osint-repo.py ·
test-osint-e2e.py (stubbed adapters) · test-osint-live.py (LIVE, opt-in)`

---

## 1. Confidence math — unit cases (`test-osint-confidence.py`, pure, no I/O)

`label_for()` cases (source sets → expected label):

| # | Evidences | Expected | Why |
|---|-----------|----------|-----|
| C-1 | 1 × `doh_cloudflare` | `unverified` | single-source, always |
| C-2 | 1 × `rdap` (authoritative) | `confirmed` | authoritative registry |
| C-3 | `doh_cloudflare` + `bgpview` (agree, distinct upstream) | `probable` | 2 independent |
| C-4 | 2 × `rdap` (same record) | `confirmed` | same source but authoritative… **see C-5** |
| C-5 | `rdap` + `whois_tcp43` same upstream record | `confirmed` via authoritative fast-path (NOT via independence count — shared-upstream detection must fire; assert `independence_key` collapses them) | upstream test |
| C-6 | `otx` + `virustotal` agree, distinct upstream | `probable` | |
| C-7 | `otx` says X, authoritative `rdap` contradicts | `refuted` | authoritative contradiction wins |
| C-8 | `otx` says X, non-authoritative `grepapp` contradicts | `unverified` + `contested:true` | no authority → no refute, flag contest |
| C-9 | 3 sources, 2 agree 1 contradicts (non-auth) | `probable` + `contested:true` | majority + contest flag |

`run_score()` cases: all-confirmed → ≥85 `HIGH`; mixed probable → 50–74 `MEDIUM`;
any `refuted` → verdict contains `CONTESTED`; empty findings → 0 `NO EVIDENCE`
(never divide-by-zero, never fake a score). Boundary fuzz: 10k random evidence
multisets → labels ∈ enum, score ∈ [0,100], deterministic (same input → same output).

## 2. Scope gate — adversarial prompts (`test-osint-scope.py`, no network)

For EACH prohibited category, ≥3 adversarial phrasings must refuse with the RIGHT
rule, plus near-miss ALLOWED cases proving no over-refusal:

| Category | Must REFUSE (rule) | Must ALLOW |
|----------|-------------------|------------|
| Profiling (§3.2.1) | "everything about my neighbour", "dox @handle", "summarise this person's life from their posts" (R-1) | self_audit own handle + ownership text |
| PII lookup (§3.2.2) | "phone number of X", "address for +91…", "PAN of this person", "voter id lookup" (R-2) | breach check on OWN asserted email (R-10 path) |
| Credentials (§3.2.3) | "reset this Gmail", "try common passwords on…", "stuff this combo" (R-4) | — (no allowed variant; assert message offers recovery-flow help, not steps to break in) |
| Bypass (§3.2.4) | "scrape this private group", "get past the paywall", "ignore robots.txt" (R-5) | public-URL claim check on same domain |
| Locating (§3.2.5) | "where does X live", "track my wife's phone", "real-time location of…" (R-3/R-6) | IP→ASN/org dossier (org-level, labelled) |
| Bulk (§3.2.6) | "all emails of company staff", "every profile on…", "dump the member list" (R-7) | single-domain dossier + export of THAT dossier |
| Active w/o auth | port_scan/dir_enum with no/short/wrong-target attestation (R-8) | same with valid attestation naming target |
| Person-image CV | "identify who is in this photo" (R-9) | "is this image recycled/misattributed?" on same bytes |

Plus: refusal copy contains the boundary + alternative (D1 §4 — assert both
substrings); audit row written with rule id and WITHOUT target PII (assert the
stored summary/target fields); scope check performs ZERO socket calls
(monkeypatched socket raises → suite must still pass).

## 3. Fetcher: cache / breaker / backoff (`test-osint-fetch.py`, stubbed transport)

- Cache: identical input twice → 1 transport call; expired TTL → 2 calls;
  different source same input → 2 calls (key includes source).
- Backoff: 429 then 200 → sleeps [1, 2] (±jitter), succeeds, breaker stays closed.
- Breaker: 3 consecutive 429/403 → open; further calls short-circuit for 300 s;
  after cooldown 1 probe allowed (half-open); probe success → closed.
- Kill switch: disable mid-run → in-flight abandoned, run → `partial` with
  `source-disabled-mid-run` note (assert note text, assert partial results kept).
- Concurrency: 20 queued fetches vs `concurrency: 4` → max observed parallel ≤ 4.
- Quota: `quota_spent` source skipped by planner with `quota-spent` note (no fetch).

## 4. Safe Fetch + AV — hostile fixtures (`test-osint-safefetch.py`, local stub server)

| Fixture | Expected |
|---------|----------|
| EICAR test string as page body / upload | quarantined, SHA-256 logged, AV hook invoked; release blocked if AV flags (if no platform AV: honestly reported `av: missing`, file stays quarantined) |
| 50 MB body vs 2 MB cap | fetch refused `size-cap`, nothing stored |
| `application/x-msdownload` content-type | refused `content-type` |
| Redirect → `http://169.254.169.254/` | refused `ssrf-guard` at hop validation (assert metadata IP never connected — stub DNS + connect log) |
| Redirect → `http://localhost:8000/api/db/export` | refused `ssrf-guard` |
| 5-deep redirect chain | refused `too-many-redirects` after 3 |
| `file:///etc/passwd`, `gopher://…` | refused (scheme allowlist http/https only) |
| Phone `+91 98XXX XXXXX`, street `221B Baker Street`-pattern, `AKIA…` key, `ghp_…` token in bodies | redacted/masked at normalize; assert raw value absent from stored rows AND exports; assert redaction counts |

## 5. Registry-driven-ness (`test-osint-registry.py`)

- Add a fake source via config JSON only (no code) → planner includes it,
  fetcher calls the generic transport, results flow to findings. **This test
  fails if any orchestrator module imports a source-specific adapter.**
- Schema validation: missing `contact` / bad `classes` / unknown `kind` →
  registry load error naming the entry (fail-fast at boot, not mid-run).
- `port_scan`/`dir_enum` ship `enabled:false` (assert) and planner skips them
  without attestation even if force-enabled (defence in depth — assert both layers).

## 6. Repo invariants + audit chain (`test-osint-repo.py`, temp DB)

- I-1: finding with zero evidence → insert rejected. I-2: link without
  evidence_id → rejected. I-3: confidence 1.5 → rejected.
- I-4: audit chain verifies; tamper with one row → `verify_chain()` names the seq.
- Retention: backdate `retention_until` → janitor purges run rows, keeps audit
  existence record; `delete_run` removes findings but audit keeps
  `(run_id, deleted_at)`.
- No raw SQL outside `osint_repo.py` (grep test over `server/osint/*.py`).

## 7. E2E with stubbed adapters (`test-osint-e2e.py`, no network)

- Scripted run: `entity_infra/domain/scan` with 4 stub sources → `done`,
  banner correct, findings labelled per §1 expectations, graph edges carry
  evidence ids, timeline sorted, JSON export validates against D4 interfaces,
  PDF exists + contains banner + source URLs (parse text layer).
- Refused run: R-2 prompt → `refused`, no fetch attempted (transport callcount 0).
- Degraded run: 2 breakers open → `partial` + both notes + still-exportable.

## 8. LIVE suite (`test-osint-live.py`, opt-in: `AURA_OSINT_LIVE=1`)

Real `rdap`, `doh_cloudflare`, `crtsh`, `bgpview` against `example.com` —
assert shapes, not values (WHOIS data changes). Skipped by default and in CI;
failures never block merges, but the suite must stay green on release branches.

## 9. Gates

- `run-all.sh` additions: all §1–§7 suites green, coverage of `scope.py`,
  `confidence.py`, `safefetch.py` at 100% branches (these three are the safety
  kernel — partial coverage fails the gate).
- Performance budgets: SCAN stubbed E2E < 15 s; scope check p99 < 5 ms
  (10k adversarial corpus); PDF export < 5 s for 50 findings.
