# AURA Game Studio

Create arcade games in one click, preview them inline, play them full-page,
and share them as links. No code, no build step, no network calls — every
game is a single self-contained HTML file.

## For players

- Open **🎮 GAMES** in the dock, or go to `/games`.
- Pick a template (Snake, Pong, Breakout, Flappy Clone, Memory Match,
  Minesweeper), set a title, theme, and difficulty, and press **Create**.
- Each game card offers:
  - **Preview** — plays inline in a sandboxed frame, right in the gallery.
  - **Play ↗** — opens the game full-page (`/games/go/<id>` redirects to
    `/games/play/<id>`). This link is shareable: anyone it is sent to plays
    the same saved game.
  - **Delete** — removes the game permanently (with a confirm step).
- High scores persist per browser via localStorage on the full-page view.
  (Inside the sandboxed preview frame the browser blocks storage, so Best
  stays 0 there — play full-page for scores that stick.)

## For operators

| Item | Detail |
|---|---|
| Flags | `page.games` (gallery page, default ON), `pipe.games` (create/list/delete pipeline, default ON). Saved games stay playable when either is off |
| Storage | `<data-dir>/games/<id>/index.html + meta.json` (`~/.aura` / `%LOCALAPPDATA%/AURA`, or `AURA_DATA_DIR`) |
| Routes | `GET /games` (gallery, flag-gated) · `GET /games/play/<id>` (game bytes) · `GET /games/go/<id>` (302 → play URL) |
| Bridge | `game_capabilities`, `game_create`, `game_list`, `game_delete` — same token + `--allow-actions` transport as all AURA actions |

## Safety notes

- Templates are code shipped with AURA, never user input. The only
  user-controlled bytes in a game file are the **title** (HTML-escaped) and
  **clamped numbers** (speed, rows, mines…); unknown params are dropped.
- Game ids are 16 hex chars, validated before any filesystem access —
  `/games/play/../../x` can only ever 404.
- Gallery previews run in `sandbox="allow-scripts"` frames (no same-origin),
  so a game cannot touch AURA's storage or cookies.
- Games make zero network requests and embed zero external assets.

## Adding a template (developers)

1. Write `render_<id>(clean)` in `server/games/arcade.py` or `casual.py`
   using `themes.shell(title, theme, body, script, css)`; keep JS
   dependency-free and wrap `localStorage` in try/catch.
2. Register `{id, name, desc, params, render}` in that module's `GAMES` tuple.
3. Add render markers to `tests/test-games-templates.py` (it also runs
   `node --check` on every game's script automatically).

## Tests

`test-games-templates` (54: catalog, markers, escaping, clamping, JS syntax)
and `test-games-store` (39: roundtrip, traversal rejection, honest errors),
both in `run-all.sh`; gallery/dock/route/flag/bridge coverage lives in the
GAMES section of `test-features.py`.
