"""NOVA Game Forge — prompt construction (Phase 3).

Every provider sees the same contract, so swapping providers cannot change
what AURA asks for. Prompts are built from the GDS only — never from raw
chat history — so a revision cannot quietly rewrite the whole game.
"""

SYSTEM = (
    "You are the build engine for NOVA Game Forge. You produce small, complete, "
    "playable browser-game projects. Rules:\n"
    "1. Reply with files only, each in a fenced block whose info string is the "
    "relative path, e.g. ```index.html — nothing outside the blocks except a "
    "single `# <title>` line at the very top.\n"
    "2. Paths are relative, never absolute, never contain '..'. Allowed: "
    "index.html, assets/*.js, assets/*.css, README.md. No package.json unless "
    "the spec asks for a build step.\n"
    "3. No network at all: no CDN, no external fonts, no remote images, no "
    "fetch/XHR/WebSocket calls to other hosts. Everything inline or local.\n"
    "4. Total under 200 KB. Vanilla JavaScript. It must run by opening "
    "index.html from a local static server.\n"
    "5. No placeholders: no TODO, no 'coming soon', no stubbed functions. "
    "Every control listed in the spec works.\n"
    "6. No alert/prompt/confirm, no localStorage outside try/catch, no eval, "
    "no new Function, no document.write.\n"
    "7. Include README.md with one-paragraph setup + controls.\n"
    "8. Finish: the game loads, responds to input, and its win state is "
    "reachable. If you cannot finish, produce the smallest thing that works "
    "and say so in README.md — never pretend."
)


def _list(items, prefix="- "):
    return "\n".join(prefix + str(i) for i in items) if items else "- (none)"


def spec_block(spec):
    return "\n".join([
        "TITLE: %s" % spec["title"],
        "HOOK: %s" % spec["hook"],
        "GENRE: %s" % spec["genre"],
        "PERSPECTIVE: %s" % spec["perspective"],
        "PLATFORM: %s" % spec["platform"],
        "CORE ACTION: %s" % spec["core_action"],
        "CORE LOOP: %s" % spec["core_loop"],
        "CONTROLS:\n" + _list(spec["controls"]),
        "WIN: %s" % spec["win_condition"],
        "FAIL: %s" % spec["fail_condition"],
        "LEVELS: %s" % spec["level_structure"],
        "VISUAL: %s" % spec["visual_direction"],
        "AUDIO: %s" % spec["sound_direction"],
        "UI:\n" + _list(spec["ui_elements"]),
        "TECHNOLOGY: %s" % spec["technology"],
        "PROHIBITED:\n" + _list(spec["prohibited"]),
        "SCOPE: %s — %s" % (spec["scope_class"], spec["scope"]),
    ])


def build_prompt(spec):
    """Phase 4 request. Deterministic for a given spec (testable)."""
    return "\n\n".join([
        "Build this game prototype completely.",
        "GAME DESIGN SPECIFICATION\n" + spec_block(spec),
        "DELIVERABLES\n"
        "- index.html: the whole game shell.\n"
        "- assets/game.js: all game code (canvas/WebGL).\n"
        "- assets/style.css: layout and HUD.\n"
        "- README.md: what it is, how to run, controls, win condition.\n"
        "COMPLETION CRITERIA\n"
        "- Opens from a static server with no console errors.\n"
        "- Every control in CONTROLS changes what happens.\n"
        "- The WIN condition is reachable by a player in under five minutes.\n"
        "- The FAIL/restart path returns to a playable state.\n"
        "Do not add systems outside this spec. Do not use external assets.",
    ])


def modify_prompt(spec, files, change_request, log=None):
    """Phase 7 — smallest targeted change, files in, files out."""
    file_list = "\n".join(sorted(files)) or "(no files)"
    body = "\n\n".join([
        "Make ONE targeted change to an existing generated game.",
        "CHANGE REQUEST: %s" % change_request,
        "GAME SPECIFICATION\n" + spec_block(spec),
        "CURRENT FILES: " + file_list,
        "CONSTRAINTS\n"
        "- Return ONLY the files you changed, each as a ```<path> block.\n"
        "- Files you do not change must not be returned.\n"
        "- Keep everything else identical: same controls, same win condition, "
        "same visual language unless the request names them.\n"
        "- The result must still load with no console errors.\n"
        "RULES\n" + "\n".join(
            "- " + line for line in SYSTEM.split("Rules:\n", 1)[-1].split("\n")
            if line.strip() and not line.startswith(("2.", "8."))),
    ])
    if log:
        body += "\n\nLAST BUILD OUTPUT\n" + str(log)[:2000]
    return body


def repair_prompt(spec, files_with_content, errors):
    """Phase 6 repair request: exact errors, smallest safe correction."""
    parts = ["The generated game failed checks. Fix ONLY what is broken.",
             "GAME SPECIFICATION\n" + spec_block(spec),
             "FAILURES\n" + "\n".join("- " + e for e in errors[:20]),
             "CURRENT FILES"]
    for name, text in files_with_content:
        parts.append("```%s\n%s\n```" % (name, text[:20000]))
    parts.append(
        "INSTRUCTIONS\n"
        "- Return the complete corrected contents of every file you touch.\n"
        "- Make the smallest safe correction. Do not redesign the game.\n"
        "- If a failure is unfixable in that file, say which file and why in "
        "README.md and still return valid code.")
    return "\n\n".join(parts)
