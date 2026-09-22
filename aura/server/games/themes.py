"""AURA Game Studio — themes + single-file HTML shell.

Every generated game is one self-contained .html file: no external assets,
no network calls, all randomness client-side (renders are deterministic).
User input enters only through {{TITLE}} (HTML-escaped) and validated
numbers — there is no path for code injection.
"""

import html

PALETTES = {
    "dark": {"bg": "#0b1020", "fg": "#e8ecf8", "acc": "#4da3ff",
             "acc2": "#7dffb2"},
    "neon": {"bg": "#0a0014", "fg": "#f3e8ff", "acc": "#ff2fb3",
             "acc2": "#00f0ff"},
    "retro": {"bg": "#1a1207", "fg": "#ffe8c2", "acc": "#ffb52e",
              "acc2": "#7dd069"},
}
THEMES = tuple(PALETTES)
DEFAULT_THEME = "dark"

SHELL = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>{{TITLE}} &mdash; AURA Arcade</title>
<style>
:root{--bg:{{BG}};--fg:{{FG}};--acc:{{ACC}};--acc2:{{ACC2}};}
*{box-sizing:border-box;margin:0;padding:0;}
html,body{height:100%;}
body{background:var(--bg);color:var(--fg);
  font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  display:flex;flex-direction:column;align-items:center;
  padding:14px 10px 20px;overscroll-behavior:none;}
header{width:100%;max-width:640px;display:flex;align-items:baseline;
  justify-content:space-between;gap:10px;margin-bottom:10px;}
h1{font-size:20px;font-weight:700;white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;}
.badge{font-size:11px;letter-spacing:2px;color:var(--acc);
  border:1px solid var(--acc);border-radius:20px;padding:3px 10px;
  white-space:nowrap;}
.hud{display:flex;gap:14px;font-size:14px;margin-bottom:8px;flex-wrap:wrap;
  justify-content:center;}
.hud b{color:var(--acc2);}
canvas{border:2px solid var(--acc);border-radius:10px;max-width:96vw;
  touch-action:none;background:#000;}
.board{touch-action:manipulation;}
.controls{display:flex;gap:10px;align-items:center;margin-top:10px;
  flex-wrap:wrap;justify-content:center;}
button{font:inherit;cursor:pointer;color:var(--bg);background:var(--acc);
  border:none;border-radius:8px;padding:8px 18px;font-weight:700;}
button.ghost{background:transparent;color:var(--acc);
  border:1px solid var(--acc);}
button:active{transform:scale(0.97);}
.msg{min-height:22px;margin-top:8px;font-size:14px;color:var(--acc2);
  text-align:center;max-width:640px;}
.hint{margin-top:6px;font-size:12px;opacity:0.65;text-align:center;
  max-width:640px;}
footer{margin-top:auto;padding-top:14px;font-size:11px;opacity:0.5;}
{{EXTRA_CSS}}
</style>
</head>
<body>
<header><h1>{{TITLE}}</h1><span class="badge">AURA ARCADE</span></header>
{{BODY}}
<footer>Made with AURA Game Studio &mdash; click the game once, then use keys / touch.</footer>
<script>
{{SCRIPT}}
</script>
</body>
</html>
"""


def palette(theme):
    """Allowlisted palette — unknown theme falls back to dark."""
    return PALETTES.get(theme) or PALETTES[DEFAULT_THEME]


def shell(title, theme, body, script, extra_css=""):
    out = SHELL
    subs = (("TITLE", html.escape(title or "Untitled game", quote=True)),
            ("BG", palette(theme)["bg"]), ("FG", palette(theme)["fg"]),
            ("ACC", palette(theme)["acc"]), ("ACC2", palette(theme)["acc2"]),
            ("BODY", body), ("SCRIPT", script), ("EXTRA_CSS", extra_css or ""))
    for key, val in subs:
        out = out.replace("{{" + key + "}}", val)
    return out
