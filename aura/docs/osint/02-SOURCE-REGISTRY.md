# OSINT Module — Deliverable 2: Source Registry

**Status:** DRAFT — produced per approval to proceed without per-deliverable gates.
**Date:** 2026-09-21
**Rule:** adding a source = adding one config entry. Zero orchestrator code changes.

---

## 1. Registry entry schema

Every source is one entry in `osint.sources` (DB config key; file fallback
`server/osint/sources.json`). Fields marked `*` are required.

```jsonc
{
  "id": "rdap",                      // * stable id, ^[a-z0-9_]{1,32}$
  "name": "RDAP (IANA bootstrap)",    // * display name
  "classes": ["entity_infra"],       // * subset of: self_audit, entity_infra, claim_verify
  "kind": "api",                     // * api | direct_fetch | technique | local
  "contact": "none",                 // * none | light | active  (see §2)
  "endpoint": "https://rdap.org/{tld}/{target}",
  "auth": "none",                    // * none | api_key | token
  "vault_key": null,                 // vault slot when auth != none, e.g. "osint.virustotal"
  "rate_limit": "8/sec, burst 20",   // * human + machine readable (parsed in D5)
  "concurrency": 4,                  // * max parallel in-flight to this source
  "cost_per_call": 0.0,              // * USD; free-tier caps go in notes
  "free_tier": "unlimited (fair use)",
  "ttl_cache_days": 7,               // * identical input inside TTL never re-hits
  "timeout_s": 12,
  "max_bytes": 1048576,
  "allowed_targets": ["domain"],     // domain | ip | cidr | asn | email | handle | url | image | claim
  "legal_notes": "Public registration data directory. RDAP terms of the queried RIR apply.",
  "tos_gate": false,                 // V2: require first-use acceptance (D1 §7)
  "enabled": true,                   // THE KILL SWITCH — flippable at runtime, no redeploy
  "authoritative": true              // facts from here can reach 'confirmed' (D5 §6)
}
```

## 2. Contact levels (the passive-first rule, enforced in code)

| Level | Meaning | Attestation? | Examples |
|-------|---------|--------------|----------|
| `none` | Third-party data only; target never contacted | No | RDAP, CT logs, DNS-over-HTTPS, Wayback, HIBP, BGPView |
| `light` | ≤3 direct requests to target infra, no brute force, no exploitation | No, but logged | single safe page fetch, favicon/headers grab, public-profile existence check |
| `active` | Port scan, banner grab, directory/service enumeration | **Yes — per-run written attestation, or hard block** | `port_scan`, `dir_enum` (V1 ships registry entries DISABLED by default) |

## 3. The registry — 26 sources (free-tier-first)

### Class 1 · SELF-AUDIT

| # | id | Source | kind / contact | Auth / cost | Rate limit | TTL | Legal / notes |
|---|----|--------|----------------|-------------|------------|-----|---------------|
| 1 | `hibp_breaches` | HaveIBeenPwned — breach lookup by email | api / none | api_key — **paid from ~$3.50/mo** (no free API tier; website search is free but scraping it violates ToS, so API-only) | 1 / 1.5s | 30d | Owner's asserted email only. Key in vault. |
| 2 | `hibp_pwnedpasswords` | HIBP Pwned Passwords (k-anonymity) | api / none | none — **free** | fair use | 30d | Only the SHA-1 prefix (5 chars) leaves the machine — full password never transmitted. Privacy-preserving by design. |
| 3 | `breachdirectory` | BreachDirectory community API | api / none | api_key — **free tier** (~10 lookups/day; verify at implementation) | 10/day | 30d | Free-tier fallback behind HIBP. Re-verify tier before V1 ships. |
| 4 | `username_profiles` | Public-profile existence checks (technique adapter: GitHub, X, Instagram, Reddit, …) | technique / light | none — free | 1 / 2s global | 14d | Asserted-own handle only. Public profile URLs only; 200 = exists, 404 = free; never authenticate, never scrape followers/posts. Respects robots.txt per host. |
| 5 | `gravatar` | Gravatar hash existence | api / none | none — free | fair use | 30d | MD5(email) existence = "this email registered an avatar". Weak signal, labelled as such. |
| 6 | `github_users` | GitHub Users API (public profile) | api / none | none free @60/hr; token → 5000/hr | 60/hr (anon) | 7d | Public fields only. Token optional via vault. |

### Class 2 · ENTITY / INFRA RECON

| # | id | Source | kind / contact | Auth / cost | Rate limit | TTL | Legal / notes |
|---|----|--------|----------------|-------------|------------|-----|---------------|
| 7 | `rdap` | RDAP via IANA bootstrap | api / none | none — free | 8/s | 7d | `authoritative: true`. Preferred over WHOIS (structured, RIR-blessed). |
| 8 | `whois_tcp43` | Classic WHOIS port 43 | technique / none | none — free | 1/s per server | 7d | Fallback when RDAP is thin. Parsed best-effort; unparsed → raw evidence only. |
| 9 | `doh_cloudflare` | DNS-over-HTTPS (Cloudflare) | api / none | none — free | fair use | 1d | A/AAAA/MX/TXT/NS/CNAME/SOA. Short TTL — DNS changes fast. |
| 10 | `doh_google` | DNS-over-HTTPS (Google, backup) | api / none | none — free | fair use | 1d | Queried only if Cloudflare fails/opens breaker. |
| 11 | `crtsh` | crt.sh certificate transparency | api / none | none — free | 1/s | 7d | `authoritative: true` for cert facts. Historical subdomain discovery. |
| 12 | `bgpview` | BGPView (ASN / prefix / IP) | api / none | none — free | fair use | 7d | Hosting ASN, announcements, RIR data. |
| 13 | `ipapi` | ip-api.com (IP geolocation-ish/ISP) | api / none | none — free @45/min | 45/min | 7d | ISP/org/ASN only. City-level geo is labelled approximate; never used to locate people (§3.2.5). |
| 14 | `abuseipdb` | AbuseIPDB reputation | api / none | api_key — **free 1k/day** | 1000/day | 3d | Confidence-weighted reputation signal, never a verdict alone. |
| 15 | `virustotal` | VirusTotal (domain/IP/URL/hash) | api / none | api_key — **free 500/day** | 500/day, 4/min | 3d | Reputation + passive DNS. Quota-guarded: planner skips when daily budget spent. |
| 16 | `otx` | AlienVault OTX pulses | api / none | api_key — **free** | 10k/day | 3d | Threat-intel context for domain/IP. |
| 17 | `urlscan` | urlscan.io search | api / none | api_key — **free** (search) | fair use | 3d | Historical scan verdicts; we never submit scans of third parties (submission = active). |
| 18 | `safebrowsing` | Google Safe Browsing v4 | api / none | api_key — **free generous** | 10k/day | 1d | Malware/phishing verdict for URLs in scope. Doubles as AV-adjacent URL check. |
| 19 | `wayback_cdx` | Wayback CDX (archived URLs) | api / none | none — free | 1/2s | 14d | Respects archive.org terms; prefix enumeration + timestamps; bodies fetched only on click via Safe Fetch. |
| 20 | `grepapp` | grep.app public code search | api / none | none — free | fair use | 7d | Public repos only. **Secret values masked at normalize time**; location + type only. |
| 21 | `github_code` | GitHub code search | api / none | token — free tier rates | 10/min | 7d | Same masking rule as grep.app. Token optional; skipped without one. |
| 22 | `http_fingerprint` | Single safe GET (headers/tech markers) | direct_fetch / light | none — free | 1/target/run | 7d | ONE request per target per run. Server header, cert, HTML generator-meta. Logged as light contact. |
| 23 | `shodan` | Shodan host history (passive use) | api / none | api_key — **free tier limited** | 100/mo (free) | 14d | We query THEIR historical scan data — we do not scan. Quota-guarded. |
| 24 | `port_scan` | TCP connect scan (top ports) | technique / **active** | n/a | 1 run at a time | 0d | **SHIPS DISABLED. Requires per-run attestation + explicit arming.** Localhost/RFC-1918 of OTHERS never scannable — attestation must name the target. |
| 25 | `dir_enum` | HTTP path enumeration (small wordlist) | technique / **active** | n/a | 1 run at a time | 0d | **SHIPS DISABLED. Same attestation rule as port_scan.** |

### Class 3 · CLAIM VERIFICATION

| # | id | Source | kind / contact | Auth / cost | Rate limit | TTL | Legal / notes |
|---|----|--------|----------------|-------------|------------|-----|---------------|
| 26 | `web_search` | Existing AURA websearch (ddgs + trafilatura) | local / none→light | none — free | inherits pipeline | 3d | Reuses `server/websearch.py` through Safe Fetch. Snippet = none; page read = light. |
| 27 | `bing_visual` | Bing Visual Search | api / none | api_key — **free F0 tier** (~1k/mo) | 3/s (F0) | 30d | Reverse-image. Upload bytes hashed + quarantined first (D1 §6). |
| 28 | `wayback_avail` | Wayback Availability (page snapshots) | api / none | none — free | 1/2s | 14d | "What did this URL say on <date>?" — archive evidence retrieval. |
| 29 | `phishtank` | PhishTank verdicts | api / none | api_key — free | fair use | 1d | For URLs cited in claims ("this link is a phish"). |

> 29 entries: 26 planned-enabled + 2 active probes shipped disabled + technique
> adapters. All passive defaults are free or free-tier. Only paid item with no
> free tier: `hibp_breaches` API key (~$3.50/mo) — the module degrades honestly
> without it (`breachdirectory` free tier + k-anon password check still work).

## 4. Cost summary

| Source | Monthly cost (typical owner use) |
|--------|----------------------------------|
| Everything except HIBP API | **$0** (free / free-tier; quota guards prevent overage) |
| `hibp_breaches` key | ~$3.50/mo (optional; module works without it) |
| Tokens the owner may add (GitHub, others) | $0 (raise rate limits only) |

Quota-guard rule: sources with daily caps (`virustotal`, `abuseipdb`, `shodan`)
get a planner-level budget; when spent, the run continues WITHOUT them and the
report states exactly which sources were skipped and why.

## 5. Deliberately excluded sources (with reasons — audit-facing)

| Excluded | Reason |
|----------|--------|
| TinEye / Google Lens scraping | No free API; scraping violates ToS (§3.2.4). `bing_visual` free tier instead. |
| HIBP website scraping | Violates ToS; API key required. Paid key is the honest path. |
| Social-media firehoses / paid people-search (Spokeo-class) | Purpose-built for §3.2.1/§3.2.2 violations. Never. |
| Combo-list / stealer-log marketplaces | Trafficking in stolen credentials; DFIR teams use vetted feeds, not this module. |
| Shodan on-demand scanning | Active scanning of third parties without attestation. Historical-data queries only. |
| Censys paid tiers | Good product, no usable free tier for V1; revisit in V2. |

## 6. Registry governance

- **Kill switch:** `enabled: false` via API (`POST /api/db/osint/sources/{id}`) or
  Master Controls; takes effect immediately, including mid-run (in-flight fetches
  to that source are abandoned; run degrades to partial).
- **Adding a source:** append one JSON entry + adapter only if `kind` needs a new
  transport (api/direct_fetch/technique transports already exist). No orchestrator
  changes, ever — enforced by test (D7 §5).
- **V2 ToS gate:** `tos_gate: true` entries will require a first-use acceptance
  modal; V1 surfaces `legal_notes` in the source picker (D1 §7).
