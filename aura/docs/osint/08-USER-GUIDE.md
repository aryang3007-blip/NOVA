# AURA OSINT — User Guide

How to run investigations, read results, and export reports. For setup,
sources, antivirus, and retention, see `09-OPERATOR-GUIDE.md`.
Spec: `01-FEATURE-SPEC.md`. UI map: `06-UI-WIREFRAMES.md`.

## Opening the workspace

- Click the **🛰 OSINT** button in the dock, or open `/osint`.
- If the button is missing, the operator has turned the page off (`page.osint`
  flag). Everything else in AURA keeps working.

## The three investigation types

| Type | Use it for | You give |
|---|---|---|
| **Infrastructure** | A domain, IP, CIDR range, or ASN you own or are allowed to assess | The indicator |
| **Breach exposure** | "Are *my* details leaking anywhere?" | Your email or handle, plus an ownership assertion |
| **Claim check** | "Is this claim true?" | The claim text; say whether you bring supporting evidence or want it challenged |

Depth: **Scan** (fast, passive sources only) or **Deep** (more sources, slower).
Deep never touches active probing unless you also tick the authorization box.

## Starting a run

1. Pick the type, enter the target, pick a depth.
2. **Authorization checkbox** (Deep runs that could actively probe): only tick
   it if you have *written* permission to probe the target. The exact text you
   agree to is stored with the run and shown in the audit view.
3. Press **Run**. Progress streams in; you can cancel any time. Cancelling
   stops scheduled work — results gathered so far stay visible.

## Refusals are a feature

Some requests are refused with an explanation and an alternative — for
example, lookups that would identify, locate, or profile a private person,
credential or bypass requests, or bulk collection. A refusal:

- performs **zero** network fetches,
- tells you which boundary rule fired and why,
- suggests the closest allowed alternative (e.g. breach self-scan instead of
  a lookup on someone else).

Refused runs appear in history marked `refused` so the decision is auditable.

## Reading results

**Banner first.** Every finished run shows one of:

- `COMPLETE` — all planned sources answered.
- `DEGRADED` — some sources failed, were skipped (quota, breaker, kill
  switch), or need a key. The banner lists exactly which.
- `REFUSED` — stopped at the safety gate (see above).

**Score header.** One number (0–100) plus a plain verdict:

| Verdict | Meaning |
|---|---|
| HIGH | Multiple strong sources agree |
| MEDIUM | Working picture — verify before acting |
| LOW | Thin or single-source — verify before trusting |
| SPECULATIVE | Do not act on this |
| CONTESTED | Sources disagree — read the refuted findings |
| NO EVIDENCE | Nothing to score — never a fake number |

**Findings.** Each finding carries one label:

- `confirmed` — an authoritative registry (DNS/RDAP/RIR data, official
  source) states it.
- `probable` — two or more *independent* sources agree. Two feeds quoting
  the same upstream record count as one.
- `unverified` — single source. Treat as a lead, not a fact.
- `refuted` — an authoritative source contradicts it. Shown, never hidden.

Every finding lists its evidence with source names and observed times. If two
sources disagree, the finding is marked contested and both sides stay visible.

**Other tabs.** Entities & links (what was seen and how it connects), Timeline
(when each step ran), and Audit (the tamper-evident log of the run, including
your attestation text and any refusal).

## Exports

- **JSON** — the full bundle: run, findings, evidence, entities, links,
  timeline, audit digest. Always available.
- **PDF** — a readable report with the same verdicts and labels. Generated
  locally; no extra software needed.
- Exported files land in `Documents/AURA/osint-exports` (releases from
  quarantine are prefixed `released-`).

## Your data

- Everything is stored in AURA's local database on your machine — no cloud.
- Runs expire automatically after the retention window (default 90 days,
  set by your operator) and are then purged, including findings and evidence.
- **Delete run** removes a run and all its data immediately. The audit log
  keeps one line — "run deleted by owner" — with no target and no findings.
- Files the scanner quarantines can never be opened from the workspace.
  Release requires a clean verdict plus your explicit per-file confirmation,
  and the release is audit-logged.

## Limits, stated plainly

- Passive sources first: AURA reads public records and APIs; it does not
  hack, log in as you, or bypass paywalls/rate limits.
- Active probing exists only behind the written-authorization checkbox, and
  only against targets you name.
- No API keys are included: sources that need a key show `needs-key` in the
  banner until your operator configures one.
- If the pipeline is turned off (`pipe.osint`), the workspace shows a notice
  and your saved runs stay readable — nothing is lost.
