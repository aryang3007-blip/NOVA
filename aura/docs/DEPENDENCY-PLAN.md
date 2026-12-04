# Dependency plan — NOVA

Not installed, not implemented. A plan for **your** private env.

---

## Read this first: the list you found is mostly the wrong list

The packages in your message fall into three buckets, and only one bucket
belongs in NOVA.

**Bucket A — NOVA already declares these and they are simply not installed
here.** `ddgs`, `trafilatura`, `pyautogui`, `qrcode`, `pyaudio`,
`faster-whisper`, `openwakeword`. These are already in `requirements.txt`
with comments explaining what each unlocks. Nothing to decide — just install.

**Bucket B — plausible, but solve a problem you don't have.** `sympy` (only
worth it if `/calc` needs real algebra, and it currently handles
sqrt/sin/^/!/pi fine), `watchdog` (you have no file-watching feature), and
`pipecat-ai` (see the warning below).

**Bucket C — do not add.** `emoji`, `pyperclip`, `manim`, `pygame-ce`.
`pyperclip` duplicates the clipboard path NOVA already has; `pygame-ce`
would be a *second* game runtime next to the seven HTML5 templates that
already work; `manim` is 400 MB of LaTeX toolchain for videos NOVA never
makes.

**`pipecat-ai` specifically — do not install.** It is a framework that wants
to *own* the audio pipeline: it brings its own WebRTC transport, its own
STT, its own TTS, and its own event loop. NOVA's voice layer is already
built (`voice/wake_service.py`, `js/voice/`, the token-gated `/api/voice`
events, the browser fallback). Dropping pipecat in means a second
competing audio stack with two sources of truth for "is the mic open".
That is the single most likely way to break wake-word detection, which
currently works and is security-gated. Skip it.

**`supervision` — nice, but second.** It is a thin wrapper over
`ultralytics`/YOLO, and it would pull in a full CV stack for a job that
`mediapipe` already does in the browser today. Revisit *after* the vision
question in the report.

---

## What actually to install, in priority order

### Priority 1 — unblocks features that currently fail for the user

```bash
pip install ddgs trafilatura
```

**Why:** this is the `/search` and `/web` path. Right now `/search` returns
`"Web search needs the 'ddgs' package"` — the audit caught this live. It is
the single biggest silent hole in the command list, because web research
feeds `/osint`'s `claim_verify` class too.

```bash
pip install qrcode pillow
```

**Why:** phone pairing QR. Without it pairing still works via the 6-digit
code, so this is comfort, not capability.

### Priority 2 — unblocks the headline feature the user is asking about

```bash
pip install pyautogui
```

**Why:** `/screen`, `/click`, `/type`, `/hotkey`, `/press`, `/scroll`,
`/automation`, `/cursor`, `/task`, `/do`, `/find`, `/here` are **all** dead
without it. That is 12 of 78 commands plus the entire task agent. This is
the largest single capability unlock on the list.

**Read this before you do:** pyautogui is the most dangerous dependency in
the project — it can click anything and type anywhere. It is off by default
and needs arming, but see the report: the confirmation gate that is supposed
to stand between the model and your desktop **is currently bypassed**. Do not
install this and then hand it to a 7B model until that is fixed.

### Priority 3 — voice

```bash
pip install numpy pyaudio faster-whisper openwakeword
```

**Why:** the always-on wake word service. The browser fallback already works,
so this buys accuracy, not existence. On Windows use `pyaudiowpatch`.

### Priority 4 — display, optional

```bash
pip install textual
```

**Why:** *only* if you want the **terminal UI** to look good, which is the
other thing you asked about. See the next section — but note this is a
different question from NOVA's browser UI.

### Explicitly skip

`rich` is already good, but `textual` supersedes it for a TUI. Do not install
both. `manim`, `sympy`, `emoji`, `pyperclip`, `pygame-ce`, `pipecat-ai`.

---

## The terminal UI

You said the current terminal UI "sucks and just does its job". That is
accurate, and it is a **scope choice, not a defect**.

`serve.py` is deliberately stdlib-only — it prints a startup banner and then
a stream of access log lines. It has no TUI, no progress bars, no colour
beyond what the terminal gives it.

Three options, in order of how much I'd recommend them:

**1. `rich` for logging — ~30 lines, low risk, do this.**
Wrap the request log and the startup banner. You get coloured status codes,
a clean services table on boot, and readable tracebacks. It changes nothing
about how NOVA behaves. This is the highest value-per-line change available.

**2. `textual` for a real dashboard — ~300 lines, medium risk, maybe.**
A live TUI showing request rate, active runs, wake-word state, OSINT queue.
Genuinely useful for you as the operator. But it is a *second* front-end
competing with `/dev` and `/controls`, which already do this in a browser.
Ask yourself honestly whether you'd use a terminal when the browser is open.

**3. Leave it.** The terminal is a log. A log that logs well is not a problem.

My recommendation: **option 1, and only when you're already in that file.**
Do not build a TUI. You have a working browser UI; the terminal's job is to
tell you when something broke.

---

## The one-line answer

```bash
# unblocks the most, in this order
pip install ddgs trafilatura qrcode
pip install pyautogui                    # ONLY after the confirm-gate fix
pip install numpy pyaudio faster-whisper openwakeword
pip install rich                         # for the terminal, optional
```

Six of those are already promised by `requirements.txt` — they were never
installed in this env, which is why `/search` looked broken. Nothing here is
a new dependency decision except `rich`, and that one is cosmetic.
