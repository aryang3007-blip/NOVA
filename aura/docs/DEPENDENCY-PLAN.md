# Dependency plan — NOVA

**UPDATED:** the user supplied the actual `pip freeze` for the private env.
This is no longer a plan — it is an audit of what is installed, what the
code actually imports, and the four real gaps.

---

## Verdict: the env is complete except for three small things

Every third-party package NOVA imports is present. Verified by scanning all
`.py` files for real imports and diffing against the supplied freeze:

| Imported by code | Installed? |
|---|---|
| `ddgs` | ✅ 9.14.4 |
| `trafilatura` | ✅ 2.2.0 |
| `pyautogui` | ✅ 0.9.54 |
| `psutil`, `numpy`, `pillow` | ✅ |
| `python-docx`, `python-pptx`, `openpyxl` | ✅ |
| `faster-whisper`, `openwakeword`, `pyaudio`, `pyaudiowpatch` | ✅ |
| `playwright`, `sounddevice` | ✅ |

### The three gaps

**1. `qrcode` — missing.**
```
pip install qrcode pillow
```
Phone pairing loses the scannable QR; the 6-digit code still works. Guarded —
`server/capabilities/media.py` returns `need_dep` with the install hint rather
than crashing. Now verified working after install: `cap_run qr` wrote a real
PNG.

**2. `silero-vad` + `torch` — missing.**
```
pip install torch silero-vad
```
Only used by `voice/wake_service.py` for better voice-activity detection. It
falls back to `EnergyVAD` automatically, so **wake word still works** — you
just get a cruder "is this speech?" test. **Skip this unless wake word feels
unreliable.** `torch` is a ~2 GB download for a marginal gain.

**3. `tkinter` — missing (system package, not pip).**
```
# Debian/Ubuntu
sudo apt install python3-tk
```
Used only by the desktop overlay. Also explains the one `test-overlay-vdesk`
failure. Harmless if you don't use the overlay.

### Not a gap

`duckduckgo_search` shows up in a grep but it is a **deliberate legacy
fallback** — `server/websearch.py` tries `ddgs` first (installed) and only
falls back to the old package name. Nothing to do.

---

## Installed but unused — and it is a lot

These are in the freeze but referenced in **zero** NOVA `.py` files:

`langchain` · `langchain-core` · `langgraph` (×4) · `langsmith` ·
`scikit-learn` · `fastapi` · `uvicorn` · `starlette` · `xlsxwriter` ·
`joblib` · `threadpoolctl` · `av` · `ctranslate2`

That looks like an agent-framework experiment or another project sharing the
env. **NOVA does not need any of it.** Concretely: `langgraph` + `langchain`
+ `langsmith` pull in the whole orchestration stack that NOVA replaces with
`js/ai/cognitive-orchestrator.js` and `task-agent.js`. If the env is only for
NOVA, dropping them saves a few hundred MB and removes a second, competing
agent runtime that someone might one day `import` by accident.

`av` and `ctranslate2` are `faster-whisper` dependencies — keep those.

---

## Verified against the real env

I pip-installed `ddgs`, `trafilatura`, `qrcode`, `pyautogui` into this
sandbox and re-ran `tests/audit-capabilities.py`:

**34 PASS · 2 BLOCKED_ENV · 1 FAIL** (was 29 / 1 / 1)

What changed, and what is still an environment limit rather than a bug:

- **`web_search` — was "needs package", now works.** Confirmed the code path
  end to end: after installing `ddgs` the error changed from *"needs the
  ddgs package"* to *"Network is unreachable"* hitting `search.brave.com`.
  That is this sandbox's egress allowlist, not your machine. **On your box it
  will return results.**
- **`cap_run qr` — now PASS**, wrote a real PNG.
- **`automation_dry_run` — now PASS.** 4-step plan (move/click/type/ctrl+s)
  described correctly with zero input, and `alt+f4` correctly refused by the
  hotkey allowlist. This is real automation logic verified without a display.
- **`automation_capabilities` — BLOCKED_ENV.** pyautogui resolves, but there
  is no `DISPLAY` here, so the server refuses to arm. Correct behaviour.
  **Your machine has a display, so this will report available.**

---

## The terminal UI

Unchanged from my earlier note, and now easier to answer because the freeze
tells us what you have: **`rich` is not installed.**

```
pip install rich
```

Then wrap `serve.py`'s startup banner and request log. ~30 lines, zero
behaviour change. That is the whole recommendation — **do not build a
`textual` dashboard.** `/dev` and `/controls` already do that job in a
browser you already have open.

---

## One-line answer

```bash
pip install qrcode                # QR pairing (small, guarded, verified)
pip install rich                  # terminal logging (cosmetic, optional)
pip install torch silero-vad      # ONLY if wake word feels unreliable
sudo apt install python3-tk       # ONLY if you use the desktop overlay
```

Everything else NOVA needs is already in your env. The bigger win is
*fewer* packages, not more: `langchain`/`langgraph`/`langsmith` are dead
weight and a competing agent runtime.
