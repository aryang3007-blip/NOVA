# NOVA Game Forge

**Status:** MVP implemented and tested. Parallel subsystem — the existing
template Studio (`/games`) and one-shot `/gamegen` are untouched.
**Code:** `aura/server/games/forge/` · **UI:** `/forge` · **Voice:** `/forge …`
**Tests:** `python3 tests/test-forge.py` (134 assertions) + 21 voice assertions.

---

## 1. Technical architecture

```
voice / text / UI
      │  "/forge <idea>" · forge_create · forge_modify · forge_undo …
      ▼
server/games/forge/api.py           action surface (JSON, job ids, no secrets)
      ▼
pipeline.py                         Phases 1-7 orchestration, one thread per job
   ├── spec.py        idea → Game Design Specification, scope slicing
   ├── prompts.py     spec → provider prompt (build / modify / repair)
   ├── files.py       provider text → files, then the safety gate (+ node --check)
   ├── build.py       HTTP load test, smoke checks, status vocabulary
   ├── projects.py    project store, immutable versions, source-only ZIP
   └── providers/
         base.py      GameGenerationProvider interface
         arena.py     Arena AI adapter          (remote, first choice)
         ollama.py    local Ollama adapter      (offline fallback)
         demo.py      bundled ECHO project      (pipeline proof, no key)
```

Everything provider-specific (URL, auth header, model id, request JSON,
response parsing, error mapping) lives in `providers/arena.py`. Swapping in a
new backend is one new file plus one registry line; nothing above changes.

Long jobs run in a daemon thread and return a `jobId` immediately, so the HTTP
handler, the voice loop and the UI stay responsive. `forge_job` reports the
stage list the Build Progress panel renders.

**Data layout** (`<data-dir>/forge/projects/<16-hex-id>/`):

```
meta.json        spec, status, provider, versions[], log, usage, exports
v1/ v2/ v3/ …    immutable snapshots (index.html, assets/, README.md)
current/         working copy served by the preview route
exports/         source-only ZIPs
```

---

## 2. Arena AI integration investigation

Verified from **official documentation only** (platform.arena.ai, read
2026-11-01). Where a fact is *not* published, it says so.

| Question | Finding | Confidence |
| --- | --- | --- |
| Is there an API? | Yes — Arena publishes an API dashboard with keys, usage and billing at `platform.arena.ai`. | **Verified** |
| Base URL | `https://api.arena.ai/v1` (OpenAI-compatible). The Claude Code guide uses `https://api.arena.ai` as an Anthropic-style gateway base with no `/v1`. | **Verified** |
| Model ids | `coding-router-preview` ("Arena Coding Router"), 1,000,000 context, 128,000 output, text+image in, text out, tool calls on, no reasoning variants. Keys can be limited to a subset of models. | **Verified** |
| Endpoints | OpenAI-compatible chat completions (the docs show `@ai-sdk/openai-compatible` pointed at `/v1`), model discovery on the gateway. This adapter uses `POST /v1/chat/completions` and `GET /v1/models`. | **Verified from docs** |
| Authentication | `Authorization: Bearer <key>` (the Claude Desktop gateway config explicitly requires the Bearer scheme). Keys are created at `platform.arena.ai/dashboard/keys` and shown once. | **Verified** |
| Key restrictions | **Free-router keys only work in the Claude Code app.** Cowork, print mode and the Agent SDK return `403 organization_client_restricted`; the docs say workspaces with API access can use them. A plain HTTP integration therefore needs a key whose workspace has API access. | **Verified** |
| Pricing / free tier | Not published on the public docs pages (the pricing page is behind sign-in). AURA does not guess: `estimate_usage()` says "estimate only". | **Unverified** |
| Rate limits | Not published. The adapter treats 429/5xx as retryable and surfaces the provider's own message. | **Unverified** |
| Redistribution of generated output | Not stated publicly. Treat generated code as the user's project for local use; check your workspace terms before publishing. | **Unverified** |
| Website automation | Not used. No scraping, no browser automation, official HTTP API only. | **By design** |
| Live integration test | **Not performed** — this development sandbox cannot reach `api.arena.ai`. The adapter's request/response shapes are covered by unit tests; the user runs **Test** on the Forge page for the real handshake. If it fails, Forge says exactly why (401 → key/plan, 429 → rate limit, 5xx → provider) and falls back to local Ollama instead of faking a build. | **Honest gap** |

Because of that last row, the fallback chain matters: Arena → local Ollama →
a clear "connect a provider" error. There is no path that reports success
without files, and no path that invents output.

---

## 3. Provider interface

`providers/base.py` — `GameGenerationProvider`:

| Method | Contract |
| --- | --- |
| `check_availability()` | `{available, needs_key, reason}` — never raises, never returns a key |
| `get_capabilities()` | `{streaming, max_bytes, models, notes}` |
| `generate_project(spec, prompt)` | normalized `{ok, text, provider, model, ms, usage, error, retryable}` |
| `modify_project(spec, files, change, prompt)` | targeted change; only changed files expected back |
| `repair_project(spec, files, errors, prompt)` | smallest safe correction |
| `cancel_generation(job_id)` | best-effort between calls |
| `estimate_usage(spec)` | token estimate for the UI |
| `normalize_response(raw)` | provider payload → the normalized result |
| `test_connection()` | cheap authenticated proof the key works |

Normalized result = `dict` with `ok, text, provider, model, ms, usage, error,
retryable`. The pipeline only ever reads that.

Adapters: **Arena** (remote), **Ollama** (reuses `server.ollama_proxy`),
**Demo** (bundled ECHO, explicitly requested only, always labelled `bundled`).

Selection: `auto` = Arena (if a key exists) → Ollama (if running) → error.
An explicit provider still gets the other as a fallback so one bad key does not
end a build.

---

## 4. Security and sandboxing

**Credentials**
- Stored in the existing OS vault (`persistence/vault.py`: DPAPI on Windows,
  user-bound encryption elsewhere), provider name `arena`. `ARENA_API_KEY` is
  accepted for development only.
- The key is read server-side only. It is never returned by any action, never
  logged, never sent to the browser, never written into a project or a ZIP.
- Forge tests assert that no capability payload contains a secret field or a
  bearer-shaped string.

**Generated code — deny-by-default gate (`files.inspect`)**

| Blocked (error → Build failed, never runs) | Warned (runs, status says so) |
| --- | --- |
| absolute paths, `..` traversal, drive letters | `alert/prompt/confirm` |
| any extension outside html/css/js/json/md/txt/svg/glsl + media | `localStorage` not wrapped in try/catch |
| any external URL, remote `fetch`/XHR/WebSocket/beacon/importScripts | placeholder text (`TODO`/`coming soon`) |
| `eval`, `new Function`, `document.write` | missing README |
| `child_process`, `require('child_process')`, `os.system`, subprocess, `powershell`, `cmd.exe`, `reg add`, `rm -rf`, `format c:` | references to assets that were not generated |
| service workers (hidden persistence) | index without an obvious input listener |
| credential-shaped strings (`sk-…`, `AKIA…`, `ghp_…`, JWT, long bearer) | package.json deps (approval list, never auto-installed) |
| files > 256 KB, projects > 512 KB or > 40 files | |
| JavaScript syntax errors (`node --check`) | |

**Runtime**
- Previews are served from the project's immutable version directory by the
  main server with: `Content-Security-Policy: default-src 'none'; script-src
  'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self'
  data: blob:; connect-src 'none'; frame-ancestors 'self'`,
  `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`.
- Generated games get no network, no framing by other origins, no access to the
  AURA app origin's storage cookies (separate path, no script-level bridge).
- Launch tests bind `127.0.0.1:0` in a temp dir and are torn down immediately.
- Paths are re-validated at write time (`files.write_tree`) as defence in depth.

**Not claimed:** this is not a VM jail. A generated game runs in the browser
sandbox with a strict CSP and a hard no-network policy, which is the right
control for static browser games; it is not a container for native code, and
the MVP never runs native code.

---

## 5. Game Design Specification schema

`spec.FIELDS` (all strings except the list fields):

`title, hook, genre, perspective, platform, core_action, core_loop,
controls[], win_condition, fail_condition, level_structure, visual_direction,
sound_direction, ui_elements[], technology, prohibited[], scope, scope_class,
slice_note`

- `from_idea(text)` is deterministic and offline: keyword/hint reading for
  genre, perspective, mechanics (echo/rewind, plates, portals, gravity,
  stealth), controls, prohibitions ("no combat"), UI hints, tone.
- Unknown stays unspecified — the blueprint never invents mechanics.
- `normalise(dict)` coerces provider/user specs: clamps every field, drops
  unknown keys, fills prototype defaults.
- `completeness()` returns **at most one** essential question. Forge never
  blocks a build on questions: it records the assumption in the job log.
- `classify_scope()` → `Prototype | Small Game | Medium Project | Unsupported`.
  Excessive asks (Unreal/Unity/multiplayer/AAA/open-world) are sliced to a
  vertical slice that keeps the central mechanic, with `slice_note` explaining
  the cut. Nothing is silently dropped.

---

## 6. Prompt-construction system

`prompts.py`, three prompts, all built from the spec only:

- **build** — objective, full spec block, required files (`index.html`,
  `assets/game.js`, `assets/style.css`, `README.md`), completion criteria
  (loads, controls work, win reachable, fail path recoverable), prohibitions,
  "no placeholders", "tell the truth if you can't finish".
- **modify** — one change, current file list, "return only files you changed",
  "keep everything else identical", previous build output.
- **repair** — exact failures (inspection errors, smoke failures, non-200
  assets), current source, "smallest safe correction, do not redesign".

`SYSTEM` is shared by every provider, so switching providers cannot change the
contract. Prompts are deterministic for a given spec (asserted in tests).

---

## 7. Build-and-repair workflow

1. `inspect()` — safety + syntax. Any error → **Build failed**, nothing served.
2. `serve_and_fetch()` — write a temp tree, serve it, GET `index.html` and
   every referenced asset, require 200 for each.
3. `smoke()` — entry point, drawing target, input listener, frame loop, end
   condition, styling.
4. Status from evidence only: no errors and no warnings → **Tested
   successfully**; warnings → **Running with warnings**; errors → **Build
   failed**.
5. Repair: up to **2** attempts, each a smallest-correction prompt containing
   the exact errors; merged files are re-inspected and re-launched. Attempt
   count is asserted in tests. No infinite loops, no silent downgrade.
6. Version saved with the report attached; the status the user sees is the
   status of that exact version.

---

## 8. MVP implementation plan (delivered)

| Phase | Delivered |
| --- | --- |
| 1 Idea | `spec.from_idea`, blueprint markdown, one essential question max |
| 2 Scope | `classify_scope` + vertical-slice note |
| 3 Prompt | build/modify/repair builders |
| 4 Generate | Arena adapter + Ollama fallback + registry + normalized results |
| 5 Validate | deny-by-default gate, dependency approval list, secrets block |
| 6 Build/test | HTTP launch test, smoke checks, capped repair, honest statuses |
| 7 Edit/versions | `forge_modify` (checkpoint first), `forge_undo`, `forge_checkpoint` |
| UI | `/forge`: idea chat, blueprint, progress, preview, files, change box, versions, export, provider panel |
| Export | source-only ZIP + `NOVA-FORGE-SPEC.json`, no meta/log/keys |
| Voice | `/forge <idea>`, `status`, `edit`, `undo`, `export`, `demo`, `list`; page nav "open forge" |
| Demo | ECHO, bundled, built through the real pipeline |

Entry points: `dispatch("forge_*")` from `server/bridge.py` (so it inherits
`--allow-actions` + `X-AURA-Token`), page route `/forge`, preview
`/forge/preview/<id>/…`, play `/forge/play/<id>/…`, download
`/forge/export/<id>.zip`.

---

## 9. Test plan

`tests/test-forge.py` — 130 assertions, no network, no key, temp data dir:

- spec: reading, controls, prohibitions, scope slicing, normalisation, blueprint
- prompts: completeness, determinism, modify/repair content
- extraction: fenced paths, bare html/js fences, duplicates, raw documents
- safety: every blocked pattern above, warnings, approvals, oversize, syntax
- build: tested / running-with-warnings / build-failed, launch requests, smoke,
  repair-error extraction
- projects: ids, versions, checkpoint, restore, traversal guards, ZIP contents
- adapters: missing key, documented model/base URL, completion parsing,
  401/429 mapping, no key leakage
- pipeline: repair loop, capped retries, no-provider error, modify + checkpoint
- demo: ECHO builds, is tested, ships four files, implements the mechanics,
  launches, exports
- api: capabilities, spec, empty/bad input refusal, no secret field

`tests/test-command-interpreter.mjs` — 191 assertions (+21 for Forge voice,
including non-hijack guards: "forge a sword", "i like to forge metal",
"export the game", "play some game", "make me a snake game" stays Studio).

Run everything: `bash tests/run-all.sh`, or the two commands above.

---

## 10. ECHO demonstration project

`server/games/forge/demo_echo/` — a real, playable project:

- `index.html`, `assets/style.css`, `assets/game.js` (~380 lines), `README.md`
- hand-written DDA raycaster, no dependencies, no network
- first-person WASD + mouse look + Space jump + E interact + **R resets the room**
- every reset leaves a translucent **echo** that repeats the recorded attempt
- two pressure plates and a sealed door: you cannot hold both — an echo must
- reset counter, objective HUD, win state, procedural WebAudio cues
- no combat, no inventory, no dialogue

Built through the *real* pipeline (`/forge demo`): spec → files → safety gate →
HTTP launch test → smoke checks → version 1 → ZIP. It is the offline proof that
the workflow is complete, and the template for what a provider should return.

---

## 11. Known limitations

1. **No live Arena handshake from this sandbox.** Shapes are unit-tested; the
   real call is one click away (`Test`) and its errors are surfaced verbatim.
2. **Pricing, rate limits and redistribution terms are not published.** Forge
   never guesses them.
3. **Static projects only.** No bundlers, no `npm install`, no native engines.
   `package.json` dependencies are listed for approval and *not* installed —
   the project is treated as a static site, or marked failed.
4. **Headless visual verification is optional and absent here.** Without a
   headless browser Forge cannot prove pixels or input latency; it proves the
   page loads over HTTP, the JS parses, and the code contains the hooks. The
   UI says "tested" for exactly those checks — never "fun" or "looks right".
5. **Local Ollama builds are simpler** than Arena builds. Quality is whatever
   the local model produces; the gate is identical.
6. **Revision targeting is whole-file.** `modify` returns files, not diffs, so
   very large files cost more tokens than a patch would.
7. **One project at a time in the UI.** Projects are all stored and listed, but
   the page focuses on the selected one.
8. **Cancel is cooperative.** It stops between provider calls, not mid-HTTP.

---

## 12. Recommended next phase

1. **Streaming generations** for Arena (SSE) with a live file tree — the
   adapter already isolates the request shape.
2. **Patch-style revisions** (unified diffs + apply/verify) to cut token cost
   and make "smallest change" literal.
3. **Headless smoke run** with a bundled runner (optional Playwright, no
   install prompt) that captures console errors and takes a screenshot as
   evidence in the version report.
4. **Second provider** (OpenAI-compatible endpoint or a local coding model) to
   prove the adapter boundary with real traffic.
5. **Gameplay probes**: synthetic key events and a win-state assertion, so
   "controls respond" and "win reachable" become measured rather than inferred.
6. **Export targets**: folder export, itch.io-ready zip, and a shareable
   static bundle.
7. **Voice-native discussion loop**: Forge asks its one essential question
   aloud and waits, instead of recording an assumption.
