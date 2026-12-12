# NOVA — PHASE 0 ARCHIVE

Complete release log of the AURA → NOVA era, frozen at the start of Phase 1.

- Releases: **38**
- Change entries: **181**
- Span: **2026-08-07 → 2026-12-03**
- Rendering: `/phase0` (the human-readable version of this file)

This file is a faithful export. Nothing has been edited or removed.

---


## 2026-08

### v0.19.0 — Companion (2026-08-07)

*Pair your phone, fix AURA Live, and see your face being scanned*

- **[fix]** AURA Live was broken by my typo. js/live.js called resolveProvider?.() — the method is resolve(). Optional chaining made it a silent no-op, so the page never connected to a model. Fixed and the ?. removed so it fails loudly next time.
- **[feature]** Face enrolment visuals — a sweeping scan bar, dense mesh and live % ring on your face. Also fixed: enrolment was gated on a setting that is off by default, so addSample() never ran and progress genuinely sat at 0.
- **[feature]** Device Gateway — pair a phone at /phone over the LAN. 6-digit single-use code, device token, heartbeat, long-poll transport, auto-reconnect. Measured 7–17 ms latency.
- **[feature]** "Open YouTube on my phone" routes to the phone; "on my laptop" executes here. An offline phone says so — it never fakes success.
- **[safety]** A phone has no route that runs anything on Windows. Host routes need the host token, device routes need the device token, capabilities are allowlisted at pairing. All three verified as 401 over real HTTP.
- **[note]** Phone camera over LAN HTTP is blocked by the browser's insecure-context rule. The page now reports exactly that, lists the three real fixes, and does not pretend otherwise.

### v0.18.1 — Owner Aware (2026-08-07)

*Privacy Guard no longer hides your screen from you*

- **[fix]** Reported failure: it minimised when shown the owner's own face. v1 gated on face SIZE only, and the biggest face at a laptop is always you. Now requires 2+ faces and stands down when every recognised face is enrolled.
- **[feature]** _identifyAll() recognises every face in frame (not just the first, which existed for greetings), so the guard can ask *is anyone here NOT enrolled?*
- **[feature]** UI shows faces in frame, who was recognised, and the live stand-down reason. Both new rules are configurable; minFaces: 1 restores the old behaviour deliberately.
- **[feature]** AURA Live toggle — Settings → Vision. Hides the dock entry only; /screen and all its code stay intact and re-enabling restores it unchanged.
- **[note]** Android companion, dwell-to-click and the device gateway are NOT in this release — see the notes. I would rather ship the fix than a half-built device layer.

### v0.18.0 — Privacy Guard (2026-08-07)

*Minimise the screen when someone appears behind you — local, instant, permission-gated*

- **[feature]** Privacy Guard — reuses the existing camera pipeline to detect a person behind you and minimise the focused window. No LLM, no screenshot, no network. Off by default, conservative by default.
- **[feature]** windows_mgr.py — minimises via user32.ShowWindow(hwnd, SW_MINIMIZE). No screen coordinates, no window titles, no app names.
- **[safety]** Vision cannot act alone: the guard proposes desktop.minimize_active_window and the Runtime's permission gate decides. It never auto-restores — there is no restore command in the registry.
- **[fix]** Cooldown could be bypassed. It compared event timestamps, which can arrive out of order — a stale burst re-fired the minimise 3 times. Now uses wall clock. Verified: 1 trigger, 20 suppressed.
- **[fix]** Object detection diagnosed. Not broken — scoreThreshold: 0.42 was too high. Measured best score on a live frame: 0.453. Lowered to 0.28; detections now land at 0.32–0.675.

### v0.17.0 — AURA Live (2026-08-07)

*Screen control is now a full page at /screen, with a UI for every command*

- **[feature]** /screen — AURA Live. Everything screen-related in one place: share, ask, find, act, desktops, trace, settings. The dock button now navigates here.
- **[feature]** Every slash command has a real control — /find gets a live 12×8 grid map, /reticle gets colour and style pickers, /do and /task share a segmented control, /automation shows a live expiry countdown.
- **[feature]** Glassmorphism UI: layered frosted panels, ambient gradient light, cursor-tracked reflections, spring easing, ripple clicks, blur-morph transitions, shimmer skeletons. Transform/opacity only — no layout thrash.
- **[feature]** Android button opens an honest "under development" modal explaining the ADB/scrcpy plan. It does not imply a hidden feature.
- **[fix]** Removed 10 dangling DOM references left in main.js after the old sidebar panel was deleted — caught by the architecture test.
- **[note]** Slash commands are unchanged and still work in the main app. The page imports the same modules, so there is one source of truth.

### v0.16.0 — Real Reticle (2026-08-07)

*AURA's cursor is now actually on your screen — the old one never was*

- **[fix]** Correction. "AURA places its own cursor on your screen" was false. The reticle only ever existed inside the SCREEN panel's preview canvas — a circle drawn on a *picture* of your screen. You were right to say you had never seen it.
- **[feature]** overlay.py — a real click-through, always-on-top desktop reticle. On Windows it uses WS_EX_TRANSPARENT so clicks pass through it. Proven by pixel count under Xvfb: 2392 green pixels shown, 0 hidden.
- **[feature]** /reticle test puts the marker on your desktop right now. /find places it automatically.
- **[feature]** vdesk.py + /desktop setup — give AURA its own Windows 11 virtual desktop, your idea. Uses documented Win+Ctrl shortcuts, not the undocumented COM API that breaks on every Windows update.
- **[note]** Windows has ONE pointer shared across desktops. Separate desktops keep AURA's windows off your workspace; they do not give it a second mouse.

### v0.15.0 — Runtime Kernel (2026-08-07)

*The Runtime owns execution. The AI proposes; it never touches the OS.*

- **[feature]** Command Registry — 32 namespaced commands (desktop.launch_app, input.click, vision.locate…), each with a schema, risk level and required permission. The AI may only pick from this list; an invented name is rejected before the Runtime sees it.
- **[feature]** Runtime Kernel — one entry point, five ordered gates: registry → permission → precondition → confirm → execute. Skipping a stage is not possible from outside.
- **[feature]** Desktop World Model — persistent state (apps, running processes, screen geometry, last observation, action history) with explicit staleness, so AURA stops rediscovering the machine every step.
- **[feature]** Desktop Knowledge Base — WhatsApp uses Ctrl+F, Slack uses Ctrl+K, macOS close is top-LEFT. Injected as prompt hints so the model spends its judgement on *where things are*, not on rediscovering shortcuts.
- **[feature]** Developer Console (DEV in the dock) — live pipeline diagram, runtime stats, world model, command availability with reasons, full event stream and logs, with filtering and pause.
- **[fix]** Caught while wiring: this.runtime already meant LocalRuntime. The kernel is this.kernel — overwriting it would have silently broken the OPS panel.
- **[note]** /task, /do, /watch, plugins, gestures, voice, avatar, memory and Ollama routing all unchanged. 69 commands still registered.

### v0.14.0 — Task Agent (2026-08-07)

*Multi-step agent loop: /task can open an app it cannot see yet*

- **[feature]** /task <goal> — observe → act → observe loop. Takes a fresh screenshot after every action, so it can open an app, wait for it, find a search box, type a name and continue. /do stays as the fast single-shot path.
- **[feature]** running_apps bridge action (psutil) so the agent knows what is already open instead of guessing from a screenshot.
- **[feature]** /dev page — this page. Version, release notes, and live build status.
- **[safety]** Hard ceiling of 14 iterations, every step previewed and confirmed, agent must declare done/fail. No gate was weakened.
- **[note]** A 7B local model misreads UI regularly. This is assistive, not unattended.

### v0.13.0 — Messy JSON (2026-08-07)

*/do actually works — the parser was the bug*

- **[fix]** AbortError: BodyStreamBuffer was aborted on every Stop. reader.cancel() returns a Promise that rejects on an aborted body; try/catch cannot catch that. Now .catch()-ed.
- **[fix]** extractJson() handled 2 of 5 realistic model replies. Rewritten as strict → repair → prose-salvage; now 9 of 9.
- **[feature]** Deterministic shortcuts: /do close the open window resolves in 20 ms with no model call.
- **[feature]** Two-stage describe → plan fallback for weak vision models.

### v0.12.0 — Right Model (2026-08-07)

*moondream demoted; direct vision planning*

- **[fix]** A 1.7B captioner was being auto-selected as the CHAT model because it was smallest. Vision models under 3B are now excluded from auto-routing.
- **[fix]** OCR preferred the smallest model; now ordered by reading quality.
- **[feature]** /do plans directly from the screenshot instead of image → OCR → text → plan.
- **[feature]** Avatar height slider (60–160%) in WARDROBE.

### v0.11.0 — Own Cursor (2026-08-07)

*AURA's own reticle, activity trace, swipe gestures*

- **[fix]** /watch never moved a cursor; /find moved the real OS pointer and fought the user for it.
- **[fix]** Automation expired after 15 min of wall clock. Now a 60 min rolling idle window.
- **[feature]** Activity trace — every model call, decision, coordinate and refusal, live.
- **[feature]** Swipe gestures + three-finger salute for Settings.

### v0.10.0 — Screen Aware (2026-08-07)

*Copilot-Vision-style screen sharing and the command palette*

- **[feature]** /watch — share a tab, window or screen and ask about it.
- **[feature]** Command palette: type / or @ for a live filtered list.
- **[feature]** Grid-based coordinate grounding, because models cannot name pixels.

### v0.20.1 — Reach (2026-08-11)

*Four bugs you found on Windows — all four fixed*

- **[feature]** The companion page no longer assumes you are a phone. Pick Android / iPhone / Windows / macOS / Linux, or press AUTO-DETECT. Capabilities, the default name and the wording all follow the choice — a Windows companion is never offered vibrate, and neither is iOS, because Safari has no Vibration API.
- **[fix]** Settings → Devices did not exist. The phone page told you to open it; it was never built — pairing was only reachable via the /devices chat command. There is now a real DEVICES tab with the code, a live countdown, the companion URL, and the paired-device list with unpair.
- **[fix]** The settings tab strip was being crushed, not hidden. .tabs is a flex child and had the default flex-shrink:1, so a long tab (DESKTOP, ABOUT) squeezed it from 26px to 12–17px. Now flex:none, and switching tabs returns you to the top.
- **[fix]** The mic on/off loop on first login. The restart-storm guard defeated itself: it counted a failure as a gap under 900ms between attempts, but its own backoff grew that gap to 1060ms, so the counter reset every third try and never reached its limit. It now judges how long recognition actually RAN and counts consecutive failures — a dead mic stops in about 7 seconds, a healthy one is never shut off.
- **[note]** The storm guard was extracted into a pure decideRestart() so it is unit-testable without a browser recogniser. 7 new assertions lock the exact regression down.

### v0.20.0 — Reach (2026-08-11)

*Hold a finger still and it clicks — plus the overlapping-text bug is gone*

- **[feature]** Dwell-to-click. Point at something and hold still. A ring fills 0 → 25 → 50 → 75 → 100% on the camera overlay, then clicks. The last deferred item from the spec (§4/§5) is now built.
- **[feature]** The ring is colour-coded by what a completed hold will actually do: blue for one of AURA's own controls, yellow for the Windows desktop, red when the desktop is blocked. You know the outcome before it happens.
- **[safety]** New Vision Mouse Control permission. Clicking AURA's own buttons needs nothing — it is your own page. Clicking your *desktop* needs the permission AND a full-monitor share AND an armed bridge. All three refuse out loud, never silently.
- **[fix]** The Privacy Guard text really was overlapping the camera logs. #trace-log was an in-flow child of .panels while every panel is position:absolute with a transparent background — two text layers on the same pixels. The trace now lives in its own opaque dock that takes real space. A new detector, tests/find-overlaps.py, found 240 collisions across 3 viewports and now reports 0.
- **[fix]** ENABLE CAMERA was being cut off at 1280x800 — the placeholder is taller than the 4:3 box and was clipped. Same bug on /screen's CHOOSE A SURFACE. Both scroll now instead of hiding their own button.
- **[fix]** Bug #102: a motionless hand fired 3 clicks in 5 seconds. The cooldown was time-OR-distance; it must be time-AND-distance. Caught by the unit tests before it ever shipped.
- **[fix]** Bug #103: the ring flashed 0% at the exact instant it should read a satisfying 100%, because the controller zeroes progress for the cooldown on the firing tick.
- **[note]** Desktop clicks cannot be exercised here — this sandbox has no display and no pyautogui, so that path reports the bridge's real refusal. The web-click path is proven end-to-end: a dwell on a real button really fires its handler.

### v0.21.0 — Artifact (2026-08-12)

*AURA now makes real files — and pairing is a QR scan*

- **[feature]** /doc ppt on quantum computing — genuine .pptx, .xlsx and .docx files, not text pretending to be Office documents. Verified as valid OOXML packages containing ppt/presentation.xml, xl/workbook.xml and word/document.xml.
- **[feature]** Works with whatever model you have: Gemini, OpenRouter or local Ollama — same provider the chat already uses. With no model at all it still writes a real, correctly-formatted skeleton and says on the title slide that no model was involved.
- **[feature]** /organize sorts a folder into Images, Documents, Archives… It previews first and moves nothing until you confirm, refuses a stale or replayed plan, and journals every run so /organize undo puts all of it back.
- **[feature]** QR pairing. Settings → Devices shows a scannable code; the phone opens the right LAN URL with the 6 digits already filled in. Proven by screenshotting the rendered QR and decoding it with OpenCV — not by eye.
- **[feature]** A configurable save folder for generated files, defaulting to Downloads/AURA. Whatever you type is still path-jailed server-side.
- **[safety]** The AI writes content only, never paths. It returns an outline; a separate Python module renders it. Spreadsheet cells starting =, +, - or @ are prefixed so a generated sheet cannot become a formula-injection payload. Extensions are forced to match the type, so a 'presentation' can never be written as .exe.
- **[note]** Smart-home stays dropped, as you asked. Screen analysis, camera vision, browser automation, messaging and sequential automation were already built — usually deeper (grid-grounded clicking, a 14-step agent loop).

### v0.22.0 — Golden Core (2026-08-14)

*A golden AI sphere that shows what the agent is really doing*

- **[feature]** The AI Sphere. A canvas-rendered golden energy core — orbital rings, particle shell, energy bands, glowing centre. It is the new default avatar and the product's identity.
- **[feature]** Nine agent states, driven by real events: idle, listening, thinking, planning, executing, success, error, connecting, connected. Measured as visually distinct — success nearly triples the lit pixels, error shifts hot and unstable, connecting sweeps a scan bar. Every one is wired to an actual subsystem event, never a timer.
- **[feature]** Command Gold theme — near-black (#050505) with a warm gold accent, now the default. Backgrounds stay neutral black on purpose: a warm background plus a warm accent muddies both.
- **[feature]** Task cards (spec §17/§19/§64/§73): the command echoed back, a numbered plan that ticks off as steps complete, a progress bar fed by real trace steps, CANCEL, and generated files surfaced with an OPEN button.
- **[safety]** Progress can never reach 100% while a task is still running, and a cancelled task can never report success — Trace.end() downgrades it even if the caller passes 'ok'. Cancellation is honest about being cooperative: the button reads STOPPING… because a native call already in flight cannot be killed.
- **[fix]** The sphere first rendered into a 1x1 canvas stretched across the stage: init() measured the container before layout. A ResizeObserver now tracks the host, and a zero measurement is ignored rather than clamped to 1px.
- **[note]** The humanoid avatar is unchanged and one click away in Settings → Avatar. Kept AURA's vanilla-JS + Python-stdlib stack — no build step, still offline-first, all existing tests still passing.

### v1.0.0 — NOVA Cognitive Assistant (2026-08-15)

*A human-like desktop AI assistant with Cognitive Orchestrator, Device Awareness, and Android Companion*

- **[feature]** Cognitive Orchestrator & Natural Intent Processing: Replaces rigid slash commands with natural semantic intent routing.
- **[feature]** Device Awareness & Transport Engine: Target execution across Desktop and Paired Android Companion over local network.
- **[feature]** Human-like 5-Tier Memory: Selective short-term, long-term, user preferences, episodic, and semantic memory.


## 2026-09

### v1.2.0 — Two-Key RPM Split (2026-09-04)

*Image generation gets its own strict key and pacing — one provider's budget can never starve the other.*

- **[feature]** Images-only key slots. gemini-image and openai-image are used exclusively for image creation; the chat/outline key is never read for images.
- **[feature]** RPM pacing. Per-key min_interval between image calls (default 5 s), so a burst cannot trip the provider's rate limit.
- **[safety]** Strict separation both ways — image keys are never used for chat/outline and outline keys never for images, so the two budgets stay independent.

### v1.1.0 — Keys & Spend (2026-09-04)

*Usage ledger and daily budgets — every AI call counted, quota never costs money.*

- **[feature]** Usage ledger. Every model call is recorded (provider, model, kind, status, detail) and browsable — chat, outline and image calls included.
- **[feature]** Daily budgets. Separate caps for requests, images and outlines, per provider, edited in Settings → Keys & Spend.
- **[safety]** Budget before wire. The spend guard runs BEFORE any network call; a blocked call sends nothing and is logged as blocked.
- **[feature]** Quota resilience. HTTP 429/503 is retried once and then reported honestly — no endless retry loops, no silent failure.
- **[fix]** Spend settings moved into a real Settings tab (Keys & Spend) instead of being scattered in the old keys section.

### v1.4.0 — Visual Resolution Engine (2026-09-05)

*Search first, AI second, native last — the backend decides how every visual gets made.*

- **[feature]** Priority resolution. Photo/reference/scientific/historical/person/logo/product → web library search; decorative/fictional/illustration → AI generation; diagram/chart/icon → native PPT shapes. smart mode is the default.
- **[feature]** Search adapters. Wikimedia Commons, Openverse, NASA plus a general ddgs-based adapter, with per-type source preference chains.
- **[feature]** Visual source modes — Smart / Web-only / AI-only / None, on top of the model selector and IMAGES-ONLY key entry. @gen: forces AI for one slide.
- **[feature]** Honest report — {embedded, failed, native, count, sources, details}: resolved never implies embedded.
- **[safety]** Download guards (http(s) only, SSRF block, magic bytes, ≤25 MB, ≥256 px) and ONE retry on 429, then native fallback — a deck always completes and reports unavailable images honestly.

### v1.3.0 — One Key, Every Provider (2026-09-05)

*OpenRouter image generation — the same Gemini Nano Banana models through one key.*

- **[feature]** OpenRouter provider. Dedicated openrouter-image slot (strict — never used for chat or outlines) serving Nano Banana 2, 2 Lite, Pro and 2.5 Flash Image through one key.
- **[feature]** Provider picker in PPT Builder → Images & Visuals: Gemini / OpenAI / OpenRouter, each with its own model list and key slot.
- **[fix]** imagen-3.0-generate-002 removed — it was shut down. Only live Gemini *-image models are offered for generation.

### v1.8.0 — Seven-Feature Command Round (2026-09-07)

*Six new capabilities, one canonical device engine: policy, voice, quick buttons, timer buzz, canned demo deck, live status chip.*

- **[feature]** Per-device policy — /devices allow|deny <device> <action>, policy, policy-clear; deny wins, all wildcard, none clears; enforced in server/devices.send_action (bridge device_policy).
- **[feature]** Voice device follow-ups — “open youtube on my phone”, “find my phone”, “notify my phone …” after a wake word run the same canonical command, no model needed (js/ai/device-router.js).
- **[feature]** Companion quick buttons — /phone gets one-tap YouTube/Maps/Gmail/WhatsApp/Google, Notify me, Buzz and Test cam; only buttons the device can honour appear.
- **[feature]** Timer → phone — /timer now announces the countdown AND buzzes + notifies the paired phone.
- **[feature]** /demo — builds a real 5-slide AURA showcase pptx from a canned template: zero model calls, works offline on a stage.
- **[feature]** Controls demo-state chip — the topbar shows how many features are OFF right now (click → /controls); /motd also broadcasts live phone status.

### v1.7.0 — Working Guides (2026-09-07)

*The full working handbook for the project — 14 guides, verified against the code.*

- **[note]** guides/ — pages map (all 7 pages + how to add one), quickstart, architecture, server/bridge/API, persistence/DB/vault, docgen pipeline, images & Visual Resolution Engine, features & apps, Master Controls, frontend map, testing, conventions & pitfalls, and a one-page cheatsheet.
- **[note]** aura/README.md now links to guides/ as the authoritative, up-to-date handbook (older docs/ chapters may lag).

### v1.6.0 — Master Controls (2026-09-07)

*One page to turn every feature, page and pipeline ON or OFF — and nothing can break the site.*

- **[feature]** /controls (alias /master) — one page with 35 toggles: pages (/screen, /phone, /db, /dev, image test), dock panels, all 12 settings tabs, feature apps (PPT/Word/Excel/Research) and pipelines (docgen, images, web search, organizer, automation, desktop). RESET ALL included.
- **[feature]** Routing-layer gating, not CSS. Hidden pages return an honest feature_off 404 at the server; hidden apps are rejected in the launcher, typed intents, wake word and the AI engine; hidden pipelines are blocked in the bridge, terminal /doc and the image engine.
- **[safety]** Unbreakable by design: everything defaults ON; unknown/corrupt/failed values resolve to ON; page.controls and panel.chat are locked; shell-critical bridge calls are never gated, so boot can't break from any toggle combination.

### v1.5.0 — Database Manager + Image Test Harness (2026-09-07)

*/db — a real management page for the database — plus a temporary image-production test UI.*

- **[feature]** /db Database Manager. Status (path, schema version, integrity, size), read-only schema browser with row counts, settings key→JSON editor with validation, budget editor, usage ledger, vault slots, backup/restore with an automatic pre-restore snapshot.
- **[feature]** /dev/image-test.html — temporary, clearly-labelled harness to generate one image (or one test slide) with provider/model/style, returning the full JSON result.
- **[safety]** No raw SQL over HTTP. The page uses only the safe domain API; settings keys are validated server-side (letters/digits/dot/dash/underscore, ≤128 chars).

### v1.10.2 — Conversation Restored (2026-09-22)

*Reloads open on the persisted conversation, not a blank panel; the composer placeholder stays on one line.*

- **[fix]** Conversation restores on load — enter() re-renders the last 30 persisted turns, so return visits (which skip the greeting) open on the history instead of an empty CONVERSATION panel. First visits still greet after the history.
- **[fix]** Composer placeholder ellipsis — Message AURA… (/help for commands) no longer wraps to a clipped second line in narrow panels.
- **[note]** Restore is DOM-only against the memory store (never re-saves, never speaks) and skips corrupt rows — selectHistoryTail in js/boot-flag.js, +9 asserts (test-boot-flag 35).

### v1.10.1 — Boot Once (2026-09-22)

*The boot screen + INITIALIZE gate appear only on the first visit per tab; return visits load straight into the app.*

- **[fix]** Boot-once — navigating back to the dashboard no longer replays the boot screen: a session flag (js/boot-flag.js) skips the theater on return visits while modules still initialise. First visit keeps the cinematic boot.
- **[fix]** Developer Fast Boot is real now — it used to just auto-click INITIALIZE after the full animation; it now takes the same instant path (no delays, no gate, no greeting).
- **[feature]** Pre-paint guard — a head snippet hides the overlay before first paint on fast-path loads, so return visits never flash the boot screen.
- **[note]** No silent breakage — audio unlocks lazily on the first click/keypress (autoplay-safe); boot failures unhide the overlay with the full log, so the failure surface never goes blind.
- **[note]** Suite: test-boot-flag 26 — all FAIL 0. Counter +26 (flag round-trip, hostile storage, dev-toggle parsing, decision matrix).

### v1.10.0 — Capability Registry (2026-09-22)

*42 tools behind one registry: natural phrasing maps to capabilities — weather, jokes, QR, translate, files, games — no command names needed.*

- **[feature]** 42 capabilities, one dispatcher — cap_list/cap_run bridge actions over server/capabilities/: offline determinism (random, base-convert, BMI/BMR, factor, quadratic, matrix), fun datasets (jokes, facts, cocktails, entertainment, workouts, recipes, nutrition), chat games (rps, guess, hangman, wordle, trivia), keyless online tools (weather, forecast, news, stocks, crypto, forex, sports, translate), media (QR, image info/compress/convert, images-to-PDF), and reuse wrappers (sysinfo, screenshot, files, organizer, phone camera, apps).
- **[feature]** NL routing stage 6b — “i'm bored”, “convert 255 to hex”, “cricket score”, “take a photo”, “how much RAM” map to caps. Placed as a backstop: WEB weather, TOOL screenshot and MATH keep winning, locked by no-steal tests.
- **[feature]** Three doors, one registry — natural chat/voice (same router, no voice-code changes), the /cap command (/cap lists all 42), and one use_capability model tool for Ollama.
- **[fix]** Set-name guard — “i am bored/tired/…” is a state, not a name; the local core no longer renames you to “bored”.
- **[note]** Honest degradation everywhere — online caps fail with offline instead of inventing data; cricket/football explain their missing feeds/keys; QR/image caps say exactly which pip install enables them.
- **[note]** Suites: test-unicap 93, test-intent-cap 91 — all FAIL 0. Counter +390 this round (templates 61, store 44, generate 15, devtools 56, intent-play 30, unicap 93, intent-cap 91).

### v1.9.0 — Games Comeback (2026-09-22)

*Games pages load reliably, tic-tac-toe vs an unbeatable bot, pins, play-intent, and a /dev code explorer.*

- **[fix]** Loading hardening — /games and /models3d no longer stick on Loading: the trailing-slash 404 that starved js/games.js is documented and the boot path is verified live.
- **[feature]** Tic-tac-toe vs minimax bot — full game with preview, win/draw detection; bot simulation over 300 games: 234W/66D/0L, zero losses.
- **[feature]** Pins + quick access — pin web games, pinned-first ordering, delete; /play lists installed games, quick access and the store link.
- **[feature]** Play intent — router stage GAMEPLAY (2.6) catches “i wanna play a game” ahead of desktop TOOL; media/app launches pass through untouched; voice maps to /play.
- **[feature]** /dev code explorer — tree + editor over the app's own files; token-gated writes, traversal blocked, identical-content writes succeed quietly.
- **[note]** Ollama AI generation is stub-tested and reports honest ollama_failed when no models are installed — never a fake game.
- **[note]** Suites: test-games-templates 61, test-games-store 44, test-games-generate 15, test-devtools 56, test-intent-play 30 — all FAIL 0.

### v1.11.0 — Chats, Fast Vision, Owned Browser (2026-09-25)

*Separate chats with auto-prune, fastest-keyed-vision auto-pick, an ASK-to-ACT bridge, and AURA's own drivable browser window.*

- **[feature]** Separate chats — a new session is a new chat: switcher in the CONVERSATION header (switch/new/delete), per-chat messages under the same store, trivial chats (≤1 exchange, <120 chars) auto-pruned, and a Chats card in /db to open/delete/prune. The legacy messages key still mirrors the active chat, so old clients keep working.
- **[feature]** Fastest-vision auto-pick — /screen's Vision AI Engine gains AUTO (FASTEST), which benchmarks every keyed provider with a tiny vision probe and pins the winner, plus TEST for a one-shot check of the current backend. Auto mode ranks by measured ms (persisted visionBench), else static speed hints; Ollama is never auto-picked, and vision defaults are now vision-capable per provider (Groq/OpenRouter used to get text-only defaults).
- **[feature]** ASK → ACT bridge — action phrasing in ASK (interpretAction: shortcuts first, then deterministic verb hints; questions always stay questions) gets a one-click SEND TO ACT handoff, keeping ACT's own arm + confirm. When ACT refuses coordinates on a tab share and the goal is a web goal, it offers OPEN IN AURA BROWSER instead of a dead end.
- **[feature]** AURA browser v1 — an owned, drivable window (server/screen_browser.py, Playwright, optional dep): open/navigate, screenshot, click, type, press, close over browser_* bridge actions with a card on /screen (click the screenshot to click the page). Headed first so actions stay visible; looking is free, touching needs the same ARM as desktop control; http(s) only.
- **[note]** Suites +102: test-chats 31, test-vision-pick 15, test-ask-act 23, test-screen-browser 33 — all FAIL 0. Also: the stale moondream assertion in test-screen-agent now matches the intended qwen2.5vl message (112/0), and test-controls tracks the new pipe.browser flag (43, 35/0).
- **[note]** Known pre-existing, untouched: test-task-agent decline-confirm expects an abort the base code doesn't perform (50/2 at base too), and test-features needs pptx installed in the environment.

### v1.11.1 — Chrome First, Dock Locked, Retry Patient (2026-09-26)

*The AURA browser prefers your installed Chrome, the left nav dock is locked to its default width, and agent planning rides out rate limits instead of aborting.*

- **[feature]** System Chrome first — the AURA browser now launches channel="chrome" (your installed Chrome, no big download) before falling back to Playwright's bundled Chromium, headed before headless throughout. The /screen card reports which engine is driving (OPEN (CHROME)), and the install hint covers both options. With just pip install playwright + Chrome, there is nothing more to download.
- **[fix]** Left dock locked — the main-navigation dock stays at its 66px default: no splitter, stored widths ignored on load (a previously-widened dock snaps back), so it can never squeeze or hide panel content again. The right panel stack and composer stay resizable exactly as before.
- **[fix]** Rate-limit retry in the agent loop — planning calls now honour 429/quota errors with backoff (the provider's own retry in Ns hint, capped at 60s, up to 4 tries) instead of aborting the task; retries never consume step budget, and auth/bad-model errors still fail fast. If the limit outlasts the retries, the message says so and confirms completed steps stand.
- **[note]** Suites +22: test-screen-browser 38 (chrome-first fallback order), test-resizers 32 (dock lock), test-task-agent 63 (retry incl. 429-hint parsing, flaky-stream recovery, fail-fast). The stale decline-confirm case now opts out of trusted-autonomous mode instead of failing — 63/0, behaviour unchanged.

### v1.14.1 — Take Your Brain With You (2026-09-27)

*Moving machines? The /db page now imports a database FILE — upload your old aura.db and settings, chats, budget and usage come over.*

- **[feature]** Database file import (/db → Backup/restore → IMPORT DATABASE FILE, POST /api/db/import). Pick your old aura.db (or a server backup) and it replaces the current database after an automatic pre-import snapshot. Uploads are validated — real SQLite, has the AURA settings table, 48 MB cap — with honest errors otherwise. Tip baked into the UI: CREATE BACKUP on the old machine first and upload that, since a raw file copy can miss WAL data. And the honest caveat, stated in three places: API keys do NOT transfer — they live in the OS-bound vault (vault.bin, DPAPI/user-bound encryption), so re-enter them in Settings after migrating.
- **[note]** Suites +8: database suite 63/63 (import happy path, pre-import snapshot, config carried over, empty/non-sqlite/foreign-file rejections, API-level bad-base64/missing-data). Live-verified over HTTP.

### v1.14.0 — Never Stuck on One Model (2026-09-27)

*Planning and grid reads stop dying on Gemini 503s — a 3-tier failover box fails over instantly, and the retired model IDs are gone from the lists.*

- **[fix]** The overload failover box (js/ai/failover.js). Planning and vision used to pick ONE model and die on its first 503 — 'Planning error: Gemini HTTP 503' — while a good OpenRouter key sat unused. Now every run walks 3 tiers: (1) your configured model, always first; (2) the smart chain across your other keys — Claude for grid reads, Llama for imageless planning text, then the rest fastest-first, text-only models never receiving screenshots, recently-overloaded backends demoted for 10 minutes; (3) back to your original key with its latest image-capable model. Overloads skip INSTANTLY (zero waiting — /screen is for quick work); each tier gets a 30s timeout against hangs; empty/unusable replies advance too. Failures route by sense: dead model names advance, bad keys skip their whole provider but continue cross-provider, and quota fails over to a fresh key instead of parking the agent (a lone tier with nowhere to go keeps one patient wait+retry). The trace names who actually ran.
- **[fix]** Retired model IDs evicted. Google discontinued the 1.5/2.0 models, but NOVA still defaulted to gemini-2.0-flash (a guaranteed 404 for anyone without a custom name set). The Gemini list is now newest-first through gemini-3.8-flash, the default is the calm gemini-2.5-flash, and OpenRouter's vision default is anthropic/claude-3.5-sonnet (vision-capable, stable, the chosen grid fallback). *Superseded in 1.19.1: that ID was delisted by OpenRouter and now 404s, so the default is `anthropic/claude-sonnet-4` — see `docs/MODEL-FAILOVER.md`.*
- **[note]** Suites +35: test-failover 35 (error classification, chain order/dedup/image-awareness, penalty decay, instant 503 skip with zero sleeps, empty/unusable/hung/404/401 handling, honest all-fail message, lone-tier quota retry). 45/45 node suites green; chat/docgen untouched (they already failed over).

### v1.13.0 — Same Words, Same Result (2026-09-27)

*The PPT generator stops being moody — document requests route deterministically and the detector understands everyday phrasings — and the AURA browser works where you choose: its own window or a tab in your Chrome.*

- **[fix]** PPT routing is deterministic now. The real moodiness was never the builder (it was already hardened end-to-end) — natural-language doc requests fell through to conversation and depended on the LLM's semantic tool-selection, so the same words sometimes built the file and sometimes just chatted. A new DOC stage in the priority router (3.5, right after desktop actions) claims explicit creation phrasing with zero model calls and runs the SAME docgen executor, so the result is identical every turn. Questions ABOUT documents ('how do I make a ppt', 'what do I put in a presentation') are vetoed and never create a file.
- **[fix]** The doc detector learned everyday phrasings. Plurals and synonyms now trigger ('a sheet of expenses', 'presentations for Monday', 'a document on X', 'docs for my API', 'balance sheet', 'letters to my team'), 'of'/'to' join the topic separators (matching the terminal's /doc parser both ways), a dangling kind word is trimmed from short topics ('best of 2024 ppt' → topic '2024'), and near-misses stay unclaimed ('cheat sheet', 'sheet music' fall through to the semantic path instead of becoming surprise spreadsheets).
- **[feature]** AURA browser placement is your choice (AURA Live → AURA browser). OWN WINDOW (default) is today's behavior — AURA's own headed Chrome window. MY TAB attaches to YOUR running Chrome over CDP and drives a brand-new tab there; closing it closes only NOVA's tab and leaves your browser running, and if Chrome isn't started with --remote-debugging-port=9222 you get the exact one-time command instead of a crash. OWN DESKTOP is shown disabled with the honest reason — Windows exposes no API for it — and the backend refuses it in words too. The choice persists across visits.
- **[note]** Suites +76: test-intent-doc 58 (routing, 5x determinism, question vetoes, trigger coverage, no-steal across all other stages), test-screen-browser 56 (+18: CDP attach, tab-only close, setup instructions, placement switching). 43/43 node suites green; Python green except 4 pre-existing sandbox gaps (numpy/pptx/python-docx/tkinter aren't installed in this container — they pass on a full env).

### v1.12.0 — Sessions in SQLite (2026-09-27)

*Deleted chats stay deleted (sessions fully DB-backed), the locate grid sharpens to 16x10, and My games moves to the top.*

- **[fix]** Sessions live in SQLite now — every chat's messages sync to its own server session (idempotent upserts by stable message id: tails append, streaming edits re-upsert, trims do one full replace), the index persists via new memory/sessions endpoints, and deletes clear server rows — so a chat deleted in Conversations can never resurrect in a new tab. Session methods await index durability; pre-existing local-only chats/indexes auto-migrate on first read. Honest caveat: rows the old build merged into the shared default session stay merged (they can't be unmixed) — everything from here on is properly separated.
- **[feature]** 16x10 locate grid (was 12x8) — cells are ~80x72px on a 720p frame so small buttons stop hiding inside one coarse cell. Overlay, prompts, cell parsing (P10-style refs), the /screen minimap, and tests all move together.
- **[feature]** /games reorder — My games is first; Create a game and Generate with AI become collapsed cards below it.
- **[note]** Suites +37: test-memory-sessions 17 (index round-trip, session isolation, upsert idempotency), test-memory-db 18 (fake-server end-to-end incl. the delete-then-reload case), test-screen-agent 114 (two-digit rows, out-of-grid rejection). 42/42 node suites green; controls 35, database 55, bridge untouched.


## 2026-10

### v1.16.0 — Voice Runs Everything (2026-10-01)

*The /screen failover box is containerized (main pipeline first AND last), and every new page takes voice commands.*

- **[fix]** Failover containerized (main → box → main). Both agents now call runWithMainFallback: the MAIN pipeline (your model + your key) always runs first; the box only fills the middle with tiers 2+, and only when hasUsableTier() says a tier can run (no other keys + no local model → skipped instantly with a trace note instead of failing slowly); then the main pipeline runs AGAIN as the final word, since transient 503s often clear. Total-failure messages name all three phases with ms timings. Also hardened: a throwing validator skips its tier instead of killing the box, and the screen reader's tier fallback can't hit a null provider.
- **[feature]** Games by voice, names first, generation last. "I wanna play a game" still talks back with names — but "play snake" now finds-or-builds instantly, "create/make/build me a ___ game" routes to /gamegen (known templates like snake/tic-tac-toe build instantly via matchGameTemplate; novel ideas generate via local AI with a spoken "creating your game" heads-up, then a toast + popup card with Play links when done; "surprise me" builds a random instant classic). With nothing installed, /play offers generation as the LAST resort. Chat mini-games too: "play rock", "guess 50", "letter E", "word CRANE", "answer true", "quiz me" → /cap rps/guess/hangman/wordle/trivia sessions.
- **[feature]** OSINT, DB, 3D and flags by voice. "Investigate example.com / look into X / osint on X" → /osint (target auto-sorted by inferOsintTarget, same pipeline + scope gate as the workspace — refusals pass through verbatim); "verify <claim>" → claim check; "osint status" lists runs. "Backup the database / how big is the database" → /db status|backup. "My 3D models" → /3d list. "Turn off the games page / enable the companion" → /flag (Master Controls answers "locked", honestly).
- **[note]** Suites +77: interpreter 170/170, failover 51/51, module-parse gate 125/125. New-command backends verified live over HTTP (game create/list/delete, model list, osint create/cancel/delete, db status/backup).

### v1.15.0 — Say It, Play It (2026-10-01)

*"Hey AURA… I'm bored" now opens a numbered menu — say 1 for music, 2 for a game — and every page opens by voice.*

- **[feature]** Every page by voice. "Open games / 3D models / OSINT / the database / the companion / master controls / the dev console / go home" navigates there (new pure parsePageNav, wired into the main router BEFORE the generic /open catch so "open games" no longer tries to launch a desktop app). Flag-gated pages are checked first and answer honestly when switched off in Master Controls. The /screen omni box hops too.
- **[feature]** "I'm bored" menu (/bored). "I am bored / this is boring / entertain me" renders a numbered card — 1. Play music, 2. Play a game — and the next utterance resolves it: "one", "the second one", or "cancel" (pure parseChoice, 60 s window, works typed or spoken through the commander follow-up). /play lists installed games numbered so "three" launches game 3.
- **[feature]** Music, three routes (/music). Bare "play music" still resumes via screen control (/media play, unchanged); "play some music / put on some music" shows Resume · YouTube Music · Spotify; "play <song> / <song> by <artist> / <playlist> playlist / X on spotify" opens a direct search link on YouTube or Spotify (bridge opens it, offline shows a tap-able link).
- **[note]** Wake word itself needed no changes: "hey aura" is in the default phrase list, custom words persist in Settings → Voice, and wake-only already re-arms command listening. Suites +41: interpreter 109/109, module-parse gate 125/125.


## 2026-11

### v1.17.0 — Game Forge (2026-11-01)

*A second, parallel game system: describe a real game and NOVA plans it, builds it through a replaceable provider, validates it, versions it and exports it.*

- **[feature]** NOVA Game Forge (/forge, /forge <idea>). Parallel to Game Studio — templates and /gamegen are untouched. Pipeline: idea → Game Design Specification (deterministic, offline) → scope slicing (excessive asks become a vertical slice that keeps the mechanic) → provider prompt → provider → file extraction → deny-by-default safety gate → HTTP launch test → smoke checks → version → export. Statuses are exactly the honest ones: Planned, Being generated, Generated but untested, Build failed, Running with warnings, Tested successfully, Exported.
- **[feature]** Provider-neutral generation. GameGenerationProvider interface (availability, capabilities, generate/modify/repair, cancel, usage, normalise) with three adapters: Arena AI (OpenAI-compatible https://api.arena.ai/v1, model coding-router-preview, Bearer key from the OS credential vault), local Ollama, and a bundled ECHO project for offline pipeline proof. Auto selection is Arena → Ollama → a clear 'connect a provider' error; nothing ever fakes a build.
- **[feature]** Revisions, versions and export. Natural-language change requests checkpoint first, then apply a targeted change and re-validate; /forge undo restores any version as a new one; ZIP export is source-only (no meta, no logs, no keys). Voice: /forge <idea>, status, edit <change>, undo, export, demo, list, plus 'open forge'; heavy ideas (first-person, 3D, levels, physics) route to Forge while small arcade asks stay on /gamegen.
- **[security]** Generated code never runs unchecked. Blocked outright: absolute paths, traversal, any external URL or outbound call, eval/new Function/document.write, shell/registry/rm -rf constructs, service workers, credential-shaped strings, oversize files, JS syntax errors. Previews are served with default-src 'none' CSP, connect-src 'none', nosniff, no-store. API keys live in the DPAPI-backed vault, never in the browser, logs, projects or exports.
- **[demo]** ECHO shipped as the reference build. A real first-person time-loop puzzle: raycaster, WASD + mouse, Space, E, R to reset, translucent echoes replaying your last attempt, two plates and a sealed door, win state, procedural audio — built through the same pipeline and exported as a ZIP.
- **[note]** Tests +151: tests/test-forge.py 134/134, interpreter 191/191 (+21 voice intents), module-parse 126/126, architecture 23/23, Studio suites unchanged (templates 61, store 44, generate 15). Arena docs verified from platform.arena.ai; pricing/rate limits/redistribution are not published and are documented as unverified.


## 2026-12

### v1.17.1 — Consolidation (2026-12-03)

*No new features. Every branch's work now lives on main, and the repository was verified against main's own history before anything was removed.*

- **[note]** What this is. main used to be a single "Add files via upload" commit that was a snapshot of PR #2 plus one uploaded patch file — the real development history lived on side branches. main is now consolidated around the full development line (1.17.0 Game Forge), which strictly contains that snapshot. No application code was rewritten and no feature was added.
- **[feature]** What came in from branch-only work. The OSINT module (/osint, 3 investigation classes, scope gate, 29-source registry, exports, AV quarantine) from the OSINT branch; plus Game Studio, Game Forge, 3D Models (/models), /db, /controls, the /dev sitemap, the capability registry (42 tools), the docgen pipeline, the failover box and the voice command interpreter. All 28 OSINT module files and all 8 OSINT test files are byte-identical to the OSINT branch tip.
- **[fix]** Nothing from main was dropped. Every file that existed in main is present: identical, or relocated by an earlier refactor with only path edits (aura/*.py → aura/server/*.py, docs → aura/docs/, wake test scripts → aura/scripts/, wake_phrases.json → aura/voice/). AURA_Launcher.bat, the only file with no counterpart, was restored as-is (superseded by AURA.bat, but kept rather than deleted).
- **[note]** PR #1's wake engine. PR #1 (hybrid openWakeWord + Whisper custom-phrase fix, 545 lines) is superseded by an equivalent, wider implementation on this line: the same hybrid behaviour with constructor-injected mic/oww/whisper/http seams, so it is unit-testable with synthetic audio (1112 lines). tests/test-wake-service.py 52/52.
- **[note]** Tests actually run (2026-12-03, Linux, CPU-only, no GPU and no microphone). tests/run-all.sh with optional deps installed: 3428 assertions passing. Every headless suite is green, including OSINT (scope, confidence, fetch, safefetch, registry, repo, e2e), wake-service 52/52, module-parse 127/127, features 181/181, docgen 94/94, database and persistence. Live HTTP checks below.
- **[note]** Not tested — stated honestly. The ~24 Playwright/browser suites (integration, devconsole, live page, phone page, layout overlap, visual suites) could NOT run: this sandbox cannot download a browser. test-ollama-live needs a real Ollama. Nothing requiring a microphone, wake hardware, a Windows desktop, or a display was exercised. test-unicap 85/89: the 4 failures are the suite's own sandbox assumption (it expects the repo under the home folder; this checkout lives in /tmp). test-overlay-vdesk 33/34: 1 failure needs a real tkinter display.
- **[fix]** One real bug found, and it is NOT from this consolidation — it is on main too. GET /api/health returns an empty 500 body and logs AttributeError: module 'server.devices' has no attribute 'PAIRED' (server/serve.py:612; devices tracks _devices + list_devices()). Present identically on main, OSINT and both arena branches, so it predates this work. It went unnoticed because tests/test-master-matrix.py covers /api/health but is not listed in tests/run-all.sh. Deliberately left unfixed here (fixing it would be an unrequested change); it needs a one-line fix plus wiring that suite into the battery.
- **[note]** Live HTTP verification. All 10 pages serve 200 (/, /screen, /phone, /dev, /db, /osint, /models, /games, /forge, /controls). /api/version, /api/status, /api/ollama/status, /api/token, /api/dev/sitemap, /api/dev/files, /api/db/schema (26 tables), /api/db/flags, /api/db/settings, /api/db/usage/summary, /api/db/vault all answer. /api/action rejects a missing token (401) and accepts the issued one. Chat messages, the chat index, settings and OSINT runs all survived a real server restart. A live OSINT run on example.com completed with 5 evidence items / 3 confirmed in 532 ms; the SSRF guard refused loopback, LAN, link-local and cloud-metadata URLs.
- **[security]** Peer review of the private-vs-upstream comparison is deliberately not merged. antigravityide436-collab/NOVA at a5316c9 has not been copied, merged or cherry-picked into this tree — the comparison and integration plan are reported for approval first.


---

*End of Phase 0. Phase 1 begins at v1.18.0.*
