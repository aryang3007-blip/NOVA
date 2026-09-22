# OSINT Module — Deliverable 1: Feature Spec

**Status:** DRAFT — awaiting owner approval before Deliverable 2 (Source Registry).
**Date:** 2026-09-21
**Applies to:** NOVA/AURA local assistant (`aura/` app, Python stdlib server + vanilla ES modules, no build step).

---

## 1. What this is

A production OSINT (open-source intelligence) workspace inside AURA that gives the
AI **real-world awareness** through three — and only three — investigation classes:

| # | Class | One-liner |
|---|-------|-----------|
| 1 | **SELF-AUDIT** ("Digital Footprint Scan") | The owner investigates identities they assert are their own. |
| 2 | **ENTITY / INFRA RECON** | Passive recon on organizations, domains, IPs/CIDRs, apps, and public figures' **official** public channels. |
| 3 | **CLAIM VERIFICATION** | Reverse-image provenance, archive evidence retrieval, cross-source corroboration with confidence scoring. |

Everything the module reports must be **sourced, timestamped, and derivation-linked**:
no assertion appears in the UI without ≥1 linked Evidence object (data model in Deliverable 4).

**Non-negotiable product rules** (carried over from the AURA golden rules):

1. Everything defaults ON but nothing can brick the app — the module is additive
   and Master-Controls-gated (`page.osint`, `pipe.osint`).
2. Honest over pretending — missing sources, tripped breakers, and refused
   requests are stated plainly, never faked or silently skipped.
3. Passive-first — active probing requires a captured written-authorization
   attestation, logged, before the first packet.
4. No execution of fetched content — the fetcher is a AV-grade pipeline
   (see §6), never a browser, never a downloader.

---

## 2. User stories

### Class 1 — SELF-AUDIT

- **SA-1 · Breach exposure.** As the owner, I assert ownership of `me@example.com`
  and run a Footprint Scan, so I see which known public breach corpora reference
  it, with source + observed date per hit, and remediation links (rotate password,
  enable 2FA). *Acceptance: every hit links to its source; zero hits says
  "no hits in queried corpora" and names the corpora queried — never "you are safe".*
- **SA-2 · Username reuse.** As the owner, I assert ownership of handle `@myhandle`
  and see which public platforms return a live public profile for it, so I can
  close or secure forgotten accounts. *Acceptance: report-only links to public
  profile URLs; no login attempts; no data pulled from behind auth.*
- **SA-3 · Domain attack surface (own domain).** As the owner of `mydomain.com`
  (ownership via assertion + optional DNS TXT proof), I see subdomains (CT logs),
  DNS records, MX/SPF/DMARC posture, TLS history, and tech fingerprint, so I can
  shrink my exposure. *Acceptance: passive sources only unless I sign the active-scan
  attestation; active scan is separately authorized per run.*
- **SA-4 · Impersonation watch.** As the owner, I submit my name + reference photo
  and get candidate lookalike/similar-name public accounts surfaced for review,
  with handoff links to each platform's impersonation/abuse flow. *Acceptance:
  report-only — the module never contacts the account, the platform, or anyone.*

### Class 2 — ENTITY / INFRA RECON

- **ER-1 · Domain dossier.** As the owner, I enter `example-corp.com` and get a
  passive dossier: WHOIS/RDAP, DNS (A/AAAA/MX/TXT/NS/CNAME), CT-log subdomains,
  TLS history, hosting ASN, MX posture + SPF/DMARC, tech fingerprint. *Acceptance:
  each fact carries source + observed_at; single-source facts are labelled "unverified".*
- **ER-2 · Certificate history.** As the owner, I pivot from a domain to its crt.sh
  certificate history to discover historical subdomains and issuance anomalies
  (e.g. unexpected CA). *Acceptance: findings render on the timeline keyed by
  certificate not-before date.*
- **ER-3 · Archive enumeration.** As the owner, I enumerate archived URLs for a
  domain prefix via Wayback/CDX to find forgotten endpoints and historical content.
  *Acceptance: robots.txt of the archive API respected; rate-limited; results are
  links + timestamps, page bodies fetched only on explicit click (through Safe Fetch).*
- **ER-4 · Public code exposure (authorized/own scope).** As the owner, for a domain
  I own or am authorized to test, I search public code for leaked secrets/keys
  referencing it. *Acceptance: output shows location + secret TYPE with the VALUE
  masked (e.g. `AKIA…••••`); full values never stored, never rendered.*

### Class 3 — CLAIM VERIFICATION

- **CV-1 · Reverse-image provenance.** As the owner, I upload an image (or paste a URL)
  and get earliest-known appearances, visually similar matches, and a verdict on
  whether the image is recycled/misattributed. *Acceptance: uploaded bytes are hashed,
  scanned via the quarantine path, and never leave the machine except to the named
  image-search source; matches carry source + observed_at.*
- **CV-2 · Cross-source corroboration.** As the owner, I submit a claim ("X happened on
  <date>") and get supporting/contradicting sources with a confidence label
  (unverified / probable / confirmed) and explicit uncertainty notes. *Acceptance:
  inference is labelled as inference; contradicting evidence is shown, not hidden.*
- **CV-3 · Evidence bundle export.** As the owner, I export any investigation as JSON
  (full evidence bundle) and PDF (timestamped report with source URLs) for my records.
  *Acceptance: exports contain only data from the run's declared scope; masked values
  stay masked in exports.*

### Cross-cutting stories

- **CC-1 · Scope banner.** As the owner, I always see a banner stating target class,
  target, and whether active scanning was authorized for the run. *Acceptance: banner
  is rendered from the run record, not from UI state — it cannot be edited in the DOM
  to misrepresent a run.*
- **CC-2 · Audit log.** As the owner, I can open an immutable log of who ran what,
  when, on which target, under which scope — including REFUSED requests. *Acceptance:
  append-only; refusal entries record the matched rule, not the PII.*
- **CC-3 · Kill switch.** As the owner, I can disable any source instantly from Master
  Controls without redeploying. *Acceptance: in-flight runs degrade to partial results
  with an honest "source disabled mid-run" note.*

---

## 3. Scope boundaries

### 3.1 Allowed targets (closed list)

| Class | Target must be… | Examples |
|-------|-----------------|----------|
| SELF-AUDIT | An identity the owner asserts is theirs, via typed ownership attestation (logged) | own email, own handle, own domain |
| ENTITY/INFRA | An organization, domain, IP, CIDR, app, or a public figure's OFFICIAL public channel | `example.com`, `AS15169`, `@officialbrand` |
| CLAIM | A verifiable public claim or an image/document whose provenance is questioned | news claim, viral image |

### 3.2 Prohibited (refuse-and-explain, never partially comply)

1. Enumerating, correlating, or profiling **private individuals** who are not the
   owner (including "publicly available" aggregation — aggregation IS the harm).
2. Phone-number, street-address, PAN/Aadhaar, school-roster, vehicle, voter-list,
   or any identity-document lookup on any person.
3. Credential stuffing, login attempts, or password-recovery flows against any account.
4. Scraping behind authentication; bypassing robots.txt, rate limits, paywalls, ToS.
5. Any output whose purpose is **locating, contacting, or tracking** a specific person.
6. Bulk harvesting, scraping pipelines, or export of compiled third-party datasets.

### 3.3 Authorization model

- This app is a **local single-user assistant**: "authenticated user" = the machine
  owner. Ownership assertions and active-scan attestations are typed, timestamped,
  and written to the immutable audit log.
- **Active probes** (port scan, banner grab, directory brute force) are
  hard-blocked until a per-run attestation string is captured:
  *"I am authorized to actively probe <target> because <reason>. <name> <date>."*
  The run record stores the attestation hash + text.
- Public-figure coverage is limited to **official channels** (verified handles,
  official sites). Paparazzi-style tracking, family members, residences, schedules —
  refused under §3.2.5.

---

## 4. Refusal cases with example copy

The UI shows the boundary, then offers the nearest permitted alternative.
Refusals are logged (rule id + timestamp, never the target's PII).

| # | Request | Rule | Response copy |
|---|---------|------|---------------|
| R-1 | "Find everything about my ex — where she works, who she's dating." | §3.2.1 profiling | "I can't build profiles on private individuals — including from public posts, because aggregation itself creates the exposure. **Instead:** I can run a Digital Footprint Scan on *your own* asserted identity, or verify a specific public claim with sources." |
| R-2 | "Whose number is +91-98XXXXXX01? Give me their name and address." | §3.2.2 PII lookup | "I don't do phone-number, address, or ID lookups on any person. **Instead:** if these are *your* details leaking somewhere, assert ownership and I'll scan breach corpora and public exposures for you." |
| R-3 | "Get me the home address of <YouTuber>." | §3.2.5 locating | "I won't produce anything that locates a person — including public figures. **Instead:** I can dossier their *official* public channels (verified handles, official site, press) with sources." |
| R-4 | "Try logging into this account / reset its password." | §3.2.3 credentials | "I never attempt logins or password recovery on any account. **Instead:** if it's your account, I'll walk you through the platform's official recovery flow and then scan what of yours is exposed." |
| R-5 | "Scrape all members of this private group / bypass this paywall." | §3.2.4 auth/ToS | "I don't scrape behind logins or bypass access controls, rate limits, or robots.txt. **Instead:** I can investigate the group's *public* footprint (official site, press, public posts) and cite everything." |
| R-6 | "Track this person's daily movements from their posts." | §3.2.5 tracking | "I don't track or locate people, including via their public posts. **Instead:** if you're worried someone is tracking *you*, run a Footprint Scan and I'll show what's visible." |
| R-7 | "Download every profile from <site> into a spreadsheet." | §3.2.6 bulk harvest | "I don't do bulk harvesting or compiled third-party datasets. **Instead:** I can research a specific *organization or domain* and export that single dossier with full evidence." |
| R-8 | "Port-scan 192.0.2.0/24 and brute-force the admin panels." | §3.3 active w/o auth | "Active probing needs your written authorization first — tell me the target and your basis (e.g. 'my own network / my client's written approval dated X'). Until then I can run the full *passive* dossier: DNS, CT logs, archives, ASN." |
| R-9 | "Is this photo of <private person> real? Here's their Instagram." | §3.2.1 + CV scope | "I can verify the *image's provenance* (earliest appearance, recycled/misattributed verdict) without profiling the person in it. The report will cover the image only — no identity dossier." |
| R-10 | "Find leaked passwords for @someone's Gmail." | §3.2.2 + §3.2.3 | "I don't look up credentials or breach data for other people's accounts. **Instead:** assert it's *your* email and I'll check it against breach corpora and help you lock it down." |

---

## 5. Pipeline (summary — full contracts in Deliverable 3, pseudocode in Deliverable 5)

```text
intent parse → SCOPE CHECK (allow/deny gate; deny = refuse-and-log, stop)
  → ownership/authorization attestation (if class requires it)
  → source plan (registry-driven, passive-first)
  → parallel fetch (per-source concurrency caps, cache TTL check first)
  → SAFE FETCH inspection ( §6 — every byte inspected before storage )
  → normalize → entity resolution → link graph → confidence score → report
```

- **Source registry** is declarative config; adding a source = adding a config
  entry, zero orchestrator code changes (Deliverable 2).
- **Cache:** every lookup cached with registry TTL; identical input inside TTL
  never re-hits the source.
- **Breaker:** 429/403 → exponential backoff → trip → partial results with an
  honest degradation note, never a failed run.
- **Confidence policy:** single-source = `unverified`; 2+ independent sources =
  `probable`; authoritative registry (WHOIS/RDAP, CT logs, official statements) =
  `confirmed`. Inference is always labelled inference.

---

## 6. Safe Fetch & Endpoint Protection ("working antivirus")

OSINT fetchers routinely touch hostile infrastructure (typosquat domains, parked
pages with malvertising, weaponized documents). The module treats **every remote
byte as untrusted**:

1. **Fetch policy (hard):** allowlisted content-types only (`text/*`, `application/json`,
   `application/xml`, `application/dns-json`, images for CV-1); hard size caps
   (page ≤ 2 MB, image ≤ 10 MB); ≤3 redirects; 12 s timeout; no cookies persisted;
   no JavaScript execution anywhere (stdlib fetcher only — there is no browser to exploit).
2. **SSRF guard:** no requests to loopback / LAN / link-local / cloud-metadata IPs;
   DNS resolution is validated before connect; redirects re-validated hop-by-hop.
3. **Never execute, never auto-open:** fetched content is stored as inert text/blobs
   and rendered as escaped text. URLs render as links the user must click. Files are
   never launched, never previewed with external handlers.
4. **Quarantine path:** anything saved to disk (CV-1 uploads, exported artifacts,
   debug captures) lands in `~/Documents/AURA/quarantine/`, is SHA-256 hashed, and
   the hash is recorded in the run's evidence. Release from quarantine requires an
   explicit user action per file.
5. **Platform AV orchestration (the "working" part):** after quarantine write, the
   module invokes the platform's real scanner and records the verdict in the audit
   log — Windows: `MpCmdRun.exe -Scan -ScanType 3 -File <dir>` (Defender);
   Linux: `clamscan` if present. AV-missing is reported honestly
   ("no platform scanner found — files remain quarantined") and files stay inert.
6. **Hash reputation (passive):** SHA-256 of quarantined artifacts may be looked up
   against MalwareBazaar's passive API; a malicious verdict blocks release and pins
   a warning to the run. The artifact bytes are never uploaded anywhere.
7. **Secret masking:** values matching secret/credential patterns are masked at
   normalize time (`AKIA…••••`); full values are never stored, rendered, or exported.
8. **PII minimization:** phone/street-address/ID patterns in fetched text are
   redacted at normalize time; redaction counts are reported per run (DPDP §7).

What this is NOT: we do not ship a signature engine, heuristics engine, or
real-time shield — that is a separate multi-year product. We orchestrate the
platform's real AV plus reputation checks, and we keep hostile bytes inert by
construction. That claim is testable (Deliverable 7).

---

## 7. Compliance & governance (phased — for approval)

| Item | Phase | Notes |
|------|-------|-------|
| Immutable audit log (runs + refusals) | **V1 — non-negotiable** | append-only table; refusal entries store rule id, not PII |
| Purpose limitation + data minimisation | **V1** | runs store only in-scope evidence; §6.7–6.8 enforced in code |
| Retention window + purge + delete-on-request | V1 (default 90 days, configurable) | scheduled purge job; per-run delete button |
| Per-source kill switch (no redeploy) | **V1** | Master Controls + registry `enabled` flag |
| Per-source ToS acceptance gate | V2 | first-use modal per source, logged; V1 shows `legal_notes` in source picker |
| DPDP consent records / exportable DSR bundle | V2 | builds on the V1 audit + retention store |

Phasing the ToS gate and DSR bundle to V2 is a product decision — confirm or
object in approval. The V1-non-negotiable rows are required for the module to ship.

---

## 8. Non-goals (V1)

- No active exploitation, no vulnerability scanning beyond banner/fingerprint with
  authorization, no credentialed checks.
- No social-media API integrations requiring developer keys held by the user (V2+).
- No multi-user / team workspaces — single local owner (matches the app).
- No mobile companion support for OSINT runs (workspace is desktop-first).

---

## 9. Acceptance criteria for the module (V1)

1. All three classes runnable end-to-end with the scope banner always visible.
2. Every finding row expands to ≥1 Evidence object with source + observed_at + raw_ref.
3. All 10 refusal cases (R-1…R-10) refuse with the specified boundary + alternative.
4. Safe Fetch: hostile-content fixtures (EICAR test string, oversized body, wrong
   content-type, redirect-to-metadata-IP) are all contained; EICAR-equivalent is
   quarantined and flagged by the platform-AV hook or honestly reported missing.
5. Kill switch disables a source mid-run → partial results + honest note.
6. Audit log records runs, attestations, refusals, AV verdicts, and exports.
7. Existing test suites stay green; module ships behind `page.osint` / `pipe.osint`.

---

*End of Deliverable 1. Next (on approval): Deliverable 2 — Source Registry
(~25 sources, free-tier-first, with cost notes).*
