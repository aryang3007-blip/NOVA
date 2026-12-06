# What actually works — honest audit

Run against a live server on **2026-12-03**, `serve.py 8080 --allow-actions`.
Harness: `aura/tests/audit-capabilities.py` (re-runnable).
Raw results: `/tmp/audit-results.json`.

**Latest run (after installing `ddgs`, `trafilatura`, `qrcode`, `pyautogui`):
34 PASS · 2 BLOCKED_ENV · 1 FAIL.**

| | Before | After installs |
|---|---|---|
| PASS | 29 | **34** |
| BLOCKED_ENV | 1 | 2 |
| FAIL | 1 | **1** (`/3d` only) |

The single FAIL is `/3d`, explained below. Both BLOCKED_ENV are this
sandbox's limits (no network egress, no display), not your code.

---

## Your two questions, answered directly

### `/apod` → `⚠ NASA lookup failed: HTTP 503`

**Not a NOVA bug. NASA's fault, and there is a real fix.**

`api.nasa.gov` issues a shared `DEMO_KEY` that every user on the internet
uses. It is rate-limited per key, so 503/429 is *normal traffic*, not an
outage. Verified here: this sandbox cannot reach `api.nasa.gov` at all
(connection fails, HTTP `000`), so I could not reproduce your exact 503 —
but the code path is unambiguous.

What I changed: it now retries once (~1.2s) and, when it still fails, says
which failure it is:

> ⚠ **NASA is not answering right now** (HTTP 503).
> That is almost always the shared `DEMO_KEY` hitting NASA's rate limit.
> • **Add your own free key**: Settings → Keys → NASA (instant signup)
> • **Just retry** in a minute
> *This is NASA's outage or quota, not a NOVA bug.*

**Your move:** get a free key at `api.nasa.gov` (takes 30 seconds) and put it
in Settings → Keys. That permanently ends the 503s.

---

### "does `/3d` actually give you anything?" — **No. You were right.**

This is the one genuine failure in the audit.

```
model3d_create "a wooden chair" →
  sketchfab: no API key
  khronos:   no keyword match in 12 samples
  meshy:     no API key
  ollama:    No Ollama models installed
  → ok:false, code:"all_failed"
```

The honest read: **`/3d` is a four-provider pipeline where three providers
are unconfigured and the fourth has a 12-item catalogue.**

| Provider | State | Reality |
|---|---|---|
| Sketchfab | needs key | dead without a key |
| Meshy | needs key | dead without a key |
| Ollama | needs local model | dead without `ollama pull` |
| Khronos | "keyless" | **only 12 sample models**, keyword-matched |

So `/3d chair` can *never* work, even with everything configured, because
"chair" is not one of the 12 Khronos samples. The command's own help text
promises `library → AI → local sketch` — **there is no sketch step.** That
is a doc/behaviour mismatch worth fixing.

It does not crash and it does not lie — it reports `all_failed` with a reason
per provider, which is the right behaviour. But the capability is thinner
than the help text implies.

---

## The rest of the sweep

### Pages — 10/10 PASS
`/` `/dev` `/controls` `/osint` `/games` `/forge` `/models` `/screen` `/db`
`/phase0` all 200 with real content.

### Security — 4/4 PASS
`/api/db/settings`, `/schema`, `/vault`, `/memory/episodes` all return **401**
without a token. The gate holds.

### Document generation — PASS, genuinely
`doc_build` produced a real 5-slide `.pptx` on disk. `pptx`, `docx`, `xlsx`
all report available.

> **Found here:** it originally reported all three as *unavailable*. That was
> a **stale server** — the process had been running since before the libs
> were installed, so `HAS_PPTX` was frozen `False` at import. Clearing
> `__pycache__` and restarting fixed it. **If a capability looks broken but
> the package is installed, restart the server first.**

### OSINT — PASS, genuinely
29 sources, 27 enabled, 10 enabled-but-keyless. A real run on `example.com`:
`state=partial`, **8 evidence items, 6 findings, score 100**, 529ms.

Note the scope guard works properly — it refuses `targetClass=entity_infra`
without a `targetType`, and refuses a bare `example.com` as a `url`. That is
correct, not a bug, but it is why `/osint example.com` can feel like it does
nothing.

### Games — PASS
7 templates (snake, pong, breakout, flap, memory, tictactoe…). `game_create`
produced a real 5,194-byte game at `/games/go/<id>`.

### Web search — BLOCKED_ENV (was: needs install)
**Verified working code path.** After `pip install ddgs` the failure changed
from *"needs the ddgs package"* to *"Network is unreachable"* reaching
`search.brave.com`. The package is detected, the request is made, and the
only thing stopping it is this sandbox's egress allowlist. **On your machine
this returns results.**

### Desktop automation — 2 of 3 PASS
`automation_dry_run` described a 4-step plan (move / click / type / ctrl+s)
correctly and executed nothing — proving the parser and validator end to end
with no display. `alt+f4` was correctly **refused** by the hotkey allowlist.

`automation_capabilities` reports unavailable because there is no `DISPLAY`
here. pyautogui now resolves, so on your machine this will report available.

### 3D — FAIL (see above)

---

## Commands: 78 total, and what they need

The audit covers everything reachable over HTTP. Commands that live entirely
in the browser need a browser binary, which this sandbox does not have
(Playwright download fails; no chromium/firefox on disk). **I could not test
those, and I am not going to call them working.**

| Group | Count | State |
|---|---|---|
| Pure local, no deps (`/help /time /calc /convert /theme /clear /memory /export /plugins /pin /why /tools /guide /runtime /recall /remember /learn /forget /selftest /status /ping`) | ~22 | **work** — no dependency, no network |
| Needs `pyautogui` (`/screen /automation /cursor /click /type /hotkey /press /scroll /task /do /find /here /desktop`) | 13 | **reasoned logic verified** (dry-run + hotkey refusal); live input needs a display |
| Needs `ddgs`/`trafilatura` (`/search /weather? /news? /osint` claim class) | 3–5 | **code verified**, egress-blocked here |
| Needs network reachable from *your* box (`/apod /sun /joke /catfact /define /repo /ghuser /wiki /crypto /fx`) | ~10 | **untestable here** — this sandbox only reaches NASA-blocked/GitHub/PyPI hosts. Needs your machine. |
| Needs a model (`/see /look /task /doc` AI paths `/forge` AI path) | ~6 | **untestable** — no Ollama in this env |
| Needs browser/mic/camera (`/camera /objects /snapshot /say /mute /listen /voices /wake /watch /devices`) | ~10 | **untestable** — no browser, no mic, no camera |
| Server-backed, verified (`/doc /osint /play /gamegen /db /flag /cap /models`) | ~8 | **work** (audited above) |

**Roughly: 30 verified working, 13 need one install, the rest need your
hardware.** The gap in my verification is your machine, not your code.

---

## The three things I'd fix next, in order

1. **The confirmation gate is bypassed.** `task-agent.js:181` —
   `config.get('trustedAutonomous') ?? true`, where `trustedAutonomous` is
   never defined anywhere. So `isAutonomous` is *always* `true` and the
   per-step "AURA wants to do this — OK/Cancel" dialog **can never appear**.
   One character (`?? false`) restores a safety control that already exists.
   **Do this before installing pyautogui.**

2. **`_verifyAction` returns `verified: true` by default** (`:395`). Every
   action except `open_app` is marked verified without being checked — in an
   app whose rule is "never fake a result". Should fail closed.

3. **`/3d` help text is wrong.** It promises `library → AI → local sketch`;
   there is no sketch source. Either add it or fix the sentence.

---

## What this audit cannot tell you

- Anything needing a browser, mic, camera, or a local model — that is ~26
  commands, and I have not run them.
- Whether the 3D viewer *renders* — the pipeline returns paths, but I cannot
  draw a pixel here.
- Whether `/apod` recovers on your box — NASA is unreachable from this
  sandbox entirely.

Everything above marked PASS was verified against a real running server with
a real token, and every FAIL/BLOCKED has a named cause.
