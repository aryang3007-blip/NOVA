# OSINT Module — Deliverable 6: UI Wireframes

**Status:** DRAFT — produced per approval to proceed without per-deliverable gates.
**Date:** 2026-09-21
**Idiom:** AURA glass/rail aesthetic (matches `/screen`): ambient background, left
icon rail, glass topbar, view tabs. No libraries — SVG graph is hand-rolled
(no build step, no npm). All strings below are final copy unless marked ~draft.

---

## 1. Workspace layout (desktop-first, ≥1280px; stacks <900px)

```text
┌────┬─────────────────────────────────────────────────────────────────┐
│ rail  │ SCOPE BANNER (always visible, rendered from run row)          │
│    │ ┌─────────────────────────────────────────────────────────────┐ │
│ ◉  │ │ SELF-AUDIT · me@example.com · SCAN · passive only · run 01J… │ │
│    │ └─────────────────────────────────────────────────────────────┘ │
│ ⌖  │ COMMAND BAR: [target ________] [class ▾] [SCAN|DEEP] [RUN]      │
│    │ FINDINGS(n) GRAPH TIMELINE EVIDENCE REPORT AUDIT   [Export ▾]   │
│ ≋  ├───────────────────────────────────────────────────────────────┤ │
│    │                                                               │ │
│ ⚙  │  VIEW AREA (one tab at a time — see §2-§6)                    │ │
│    │                                                               │ │
└────┴─────────────────────────────────────────────────────────────────┘
Rail: ◉ workspace ⌖ new run ≋ sources ⚙ settings(→retention/keys) + ⌂ back to /
```

- **Pre-run state:** command bar + class explainer cards + source picker
  (each source: name, contact badge `passive|light|active`, quota, legal note,
  kill-switch state). Active probes show `🔒 attestation required`.
- **Running state:** progress bar (sources done/total), live trace lines
  ("`crtsh` … 14 subdomains · 1.2s"), cancel button. Polls `status` every 2 s.
- **Refused state:** refusal card with rule copy + alternative action buttons
  (D1 §4) — e.g. `[Scan my own identity instead]`. Refusal is also in Audit.

## 2. Findings tab (default) — grouped by confidence

```text
CONFIRMED (3) ─────────────────────────────────────────────────────────
▸ MX handled by Google Workspace                    [doh_cloudflare +1] ①
▸ Domain registered via Cloudflare Registrar, 2019  [rdap] ①
PROBABLE (4) ──────────────────────────────────────────────────────────
▸ Tech stack: nginx + Next.js                       [http_fingerprint +1]
UNVERIFIED (2) ────────────────────────────────────────────────────────
▸ Mentioned in 2 threat pulses (weak match)         [otx]
REFUTED (1) ───────────────────────────────────────────────────────────
▸ Claim "breached in 2024" — contradicted           [hibp + wayback_avail]
```

- Each row expands inline to its **Evidence list**: source, observed_at,
  normalized value, raw_ref, per-evidence confidence bar, derivation chain
  (`fetch#f881 → normalize:mx-extract → resolve:e_mx`).
- `Inference:`-prefixed sentences render in italics with an `inference` chip —
  never styled as fact.
- Masked values (`AKIA…••••`) carry a `masked` chip + tooltip "full value never
  stored"; phone/PII redactions show `[redacted · rule:pii-phone]`.

## 3. Graph tab — entities as nodes, links as edges

```text
                    ┌──────────┐
                    │ ① domain │──── resolves_to ────┌───────────┐
                    │ example… │   (green=confirmed) │ ② ip      │
                    └──────────┘                     │ 93.184.…  │
                          │ hosts                    └───────────┘
                    ┌─────▼────┐
                    │ ③ subdom │
                    │ api.exa… │···· cites ···· (grey=unverified)
                    └──────────┘
Legend: ── confirmed ── probable ── unverified ── refuted    [zoom +/−] [fit]
```

- Hand-rolled SVG, force-ish radial layout (run graph is small: ≤60 nodes;
  no physics lib). Drag to pan, wheel to zoom, click node/edge →
  **Evidence side panel** slides in (entity attributes + linked evidence +
  derivation). Edge colour = confidence (§D3.2.3); edge width = weight.
- `same_as` merges render as stacked nodes with a `merged ×n` badge; expanding
  shows the merge derivation (which keys matched).
- Empty state: "No links yet — run sources that emit relations (DNS, RDAP, CT)."

## 4. Timeline tab — keyed on observed_at

```text
2019-03-14 ● Domain registered (rdap)                              ─ confirmed
2024-06-02 ● Certificate issued, CN=example.com (crtsh)            ─ confirmed
2026-09-21 ● Latest MX observation (doh_cloudflare)                ─ confirmed
(~2021?)   ○ Asserted in page content: "founded 2021"              ─ asserted, weaker
```

- Two marker styles: `● observed` (we fetched it then) vs `○ asserted`
  (a date found inside content — weaker, tooltip explains).
- Click event → jumps to its finding + evidence.

## 5. Report tab — verdict + export

```text
VERDICT: MEDIUM — working picture, 2 gaps                         [score 64/100]
Factors: 3 confirmed · 4 probable · 2 unverified · 1 refuted ·
         2 sources skipped (quota-spent: virustotal; breaker-open: breachdirectory)
Redactions this run: 5 (3 phones, 2 secret values) · AV: clean (Defender)
[Download JSON bundle] [Download PDF] [Copy finding links] [Delete run]
```

- PDF contains: scope banner, verdict, findings w/ labels, evidence appendix
  (source URLs + timestamps), method note, redaction count, audit seq refs.
- Delete run = immediate purge (DPDP) with confirm modal; audit keeps the
  run's *existence* record (run id + deleted-at) but no target/findings.

## 6. Audit + Sources tabs

- **Audit:** table `seq · time · kind · run · summary`, filter by kind;
  refusal rows show rule id; hash-chain status line
  (`chain intact · 1,204 entries` or loud break warning). No delete affordance.
- **Sources:** registry cards with live state — breaker badge, quota left,
  `enabled` toggle (the kill switch, effective immediately), legal note,
  `credential: configured|missing` (never the secret), `authoritative` star.

## 7. Global behaviours

- Every async state has an honest empty/error: bridge-off → setup card with the
  exact command; source-skipped → banner chip, never silent; breaker-open →
  "retrying in 5:00" countdown.
- Keyboard: `/` focus target · `r` run · `1..6` tabs · `e` export · `Esc` close panel.
- Mobile (<900px): rail collapses to bottom bar; graph becomes a list with the
  same evidence panel (no SVG pan on small screens — honest degradation).
