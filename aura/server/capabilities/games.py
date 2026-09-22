"""Chat mini-games: rock-paper-scissors, number guess, hangman,
wordle, trivia. Sessions live in memory for the server process."""

import secrets
import time

FAIL = lambda code, message: {"ok": False, "code": code, "message": message}  # noqa: E731

SESSIONS = {}  # sid -> {game, state..., updated}
SID_N = [0]

WORDS_5 = ["APPLE", "HOUSE", "MUSIC", "LIGHT", "WATER", "HEART", "SMILE",
           "DANCE", "DREAM", "CLOUD", "PIANO", "RIVER", "STONE", "FLAME",
           "GRAPE", "HORSE", "QUEEN", "ROBOT", "TIGER", "WORLD"]
HANGMAN_WORDS = ["PYTHON", "GALAXY", "CASTLE", "PLANET", "BRIDGE", "GARDEN",
                 "DESERT", "COMPUTER", "KEYBOARD", "MOUNTAIN", "PUZZLE", "ROCKET"]
TRIVIA = [
    ("The Eiffel Tower is in Berlin. True or false?", "false"),
    ("Water boils at 100°C at sea level. True or false?", "true"),
    ("Octopuses have three hearts. True or false?", "true"),
    ("The Great Wall of China is visible from the Moon with the naked eye. True or false?", "false"),
    ("Light travels faster than sound. True or false?", "true"),
    ("Venus is the closest planet to the Sun. True or false?", "false"),
    ("Honey never spoils. True or false?", "true"),
    ("Humans have four lungs. True or false?", "false"),
]


def _new_sid():
    SID_N[0] += 1
    return "g%d-%d" % (int(time.time()) % 100000, SID_N[0])


def _get(params):
    sid = params.get("session")
    s = SESSIONS.get(sid) if sid else None
    if s is None:
        for sid2, s2 in list(SESSIONS.items()):
            if time.time() - s2.get("updated", 0) < 3600:
                s, sid = s2, sid2
                break
    return sid, s


def _touch(sid, s):
    s["updated"] = time.time()
    SESSIONS[sid] = s


# ── rock paper scissors ───────────────────────────────────────────────

_RPS_BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}


def rps(params):
    you = " ".join(str(params.get("move", "")).split()).lower()
    if you not in _RPS_BEATS:
        return FAIL("need_move", "Rock, paper or scissors? “Play rock”.")
    bot = secrets.choice(list(_RPS_BEATS))
    if you == bot:
        res, emoji = "tie", "🤝"
    elif _RPS_BEATS[you] == bot:
        res, emoji = "you win", "🎉"
    else:
        res, emoji = "I win", "😎"
    return {"ok": True, "data": {"you": you, "bot": bot, "result": res},
            "markdown": "%s You: **%s** · Me: **%s** — **%s!**" % (emoji, you, bot, res)}


# ── guess the number ──────────────────────────────────────────────────

def guess(params):
    sid, s = _get(params)
    if s is None or s.get("game") != "guess" or not params.get("session"):
        top = 100
        try:
            top = max(10, min(1000, int(params.get("max", 100))))
        except (TypeError, ValueError):
            pass
        sid = _new_sid()
        s = {"game": "guess", "target": 1 + secrets.randbelow(top),
             "max": top, "tries": 0}
        _touch(sid, s)
        if params.get("guess") is None:
            return {"ok": True, "data": {"session": sid, "max": top},
                    "markdown": "🔢 I'm thinking of a number from 1 to **%d**. Reply `guess <number>`." % top}
    try:
        g = int(params.get("guess"))
    except (TypeError, ValueError):
        return FAIL("need_guess", "Reply `guess <number>` (1–%d)." % s["max"])
    s["tries"] += 1
    if g == s["target"]:
        md = "🎉 **%d** — got it in %d %s!" % (
            g, s["tries"], "try" if s["tries"] == 1 else "tries")
        SESSIONS.pop(sid, None)
        return {"ok": True, "data": {"won": True, "tries": s["tries"]},
                "markdown": md}
    _touch(sid, s)
    hint = "higher" if g < s["target"] else "lower"
    return {"ok": True, "data": {"session": sid, "tries": s["tries"]},
            "markdown": "🔢 %d? Go **%s**. (try #%d)" % (g, hint, s["tries"] + 1)}


# ── hangman ───────────────────────────────────────────────────────────

def _hang_mask(word, got):
    return " ".join(c if c in got else "_" for c in word)


def hangman(params):
    sid, s = _get(params)
    if s is None or s.get("game") != "hangman" or not params.get("session"):
        sid = _new_sid()
        s = {"game": "hangman",
             "word": secrets.choice(HANGMAN_WORDS),
             "got": [], "wrong": 0}
        _touch(sid, s)
        if not params.get("letter"):
            return {"ok": True, "data": {"session": sid},
                    "markdown": "🎯 Hangman: `%s` (%d letters). Reply `letter <A-Z>` — 6 wrong guesses and I win." % (
                        _hang_mask(s["word"], s["got"]), len(s["word"]))}
    letter = " ".join(str(params.get("letter", "")).split()).upper()
    if len(letter) != 1 or not letter.isalpha():
        return FAIL("need_letter", "Reply `letter <A-Z>`.")
    if letter in s["got"]:
        return {"ok": True, "data": {"session": sid},
                "markdown": "🎯 Already tried **%s**: `%s` — %d wrong left." % (
                    letter, _hang_mask(s["word"], s["got"]), 6 - s["wrong"])}
    s["got"].append(letter)
    if letter not in s["word"]:
        s["wrong"] += 1
    mask = _hang_mask(s["word"], s["got"])
    if "_" not in mask.replace(" ", ""):
        SESSIONS.pop(sid, None)
        return {"ok": True, "data": {"won": True, "word": s["word"]},
                "markdown": "🎉 **%s** — you got it with %d wrong %s!" % (
                    s["word"], s["wrong"], "guess" if s["wrong"] == 1 else "guesses")}
    if s["wrong"] >= 6:
        SESSIONS.pop(sid, None)
        return {"ok": True, "data": {"won": False, "word": s["word"]},
                "markdown": "💀 Out of guesses — the word was **%s**. Rematch?" % s["word"]}
    _touch(sid, s)
    return {"ok": True, "data": {"session": sid},
            "markdown": "🎯 `%s` — %d wrong left. Tried: %s" % (
                mask, 6 - s["wrong"], ", ".join(sorted(s["got"])))}


# ── wordle ────────────────────────────────────────────────────────────

def wordle(params):
    sid, s = _get(params)
    if s is None or s.get("game") != "wordle" or not params.get("session"):
        sid = _new_sid()
        s = {"game": "wordle", "word": secrets.choice(WORDS_5), "tries": []}
        _touch(sid, s)
        if not params.get("word"):
            return {"ok": True, "data": {"session": sid},
                    "markdown": "🟩 Wordle: guess the 5-letter word. Reply `word <guess>` — 6 tries."}
    w = " ".join(str(params.get("word", "")).split()).upper()
    if len(w) != 5 or not w.isalpha():
        return FAIL("need_word", "Reply `word <5 letters>`.")
    target = s["word"]
    row, left = [], list(target)
    for i, c in enumerate(w):
        if c == target[i]:
            row.append("🟩")
            left[i] = ""
        else:
            row.append(None)
    for i, c in enumerate(w):
        if row[i] is None:
            if c in left:
                row[i] = "🟨"
                left[left.index(c)] = ""
            else:
                row[i] = "⬛"
    s["tries"].append("".join(row) + "  " + w)
    if w == target:
        SESSIONS.pop(sid, None)
        return {"ok": True, "data": {"won": True},
                "markdown": "🎉 **%s** in %d %s!\n%s" % (
                    w, len(s["tries"]),
                    "try" if len(s["tries"]) == 1 else "tries",
                    "\n".join(s["tries"]))}
    if len(s["tries"]) >= 6:
        SESSIONS.pop(sid, None)
        return {"ok": True, "data": {"won": False, "word": target},
                "markdown": "💀 Out of tries — it was **%s**.\n%s" % (
                    target, "\n".join(s["tries"]))}
    _touch(sid, s)
    return {"ok": True, "data": {"session": sid},
            "markdown": "\n".join(s["tries"]) + "\n\n_Try %d of 6._" % (len(s["tries"]) + 1)}


# ── trivia ────────────────────────────────────────────────────────────

def trivia(params):
    sid, s = _get(params)
    if s is None or s.get("game") != "trivia" or not params.get("session"):
        sid = _new_sid()
        order = list(range(len(TRIVIA)))
        # deterministic shuffle via secrets
        for i in range(len(order) - 1, 0, -1):
            j = secrets.randbelow(i + 1)
            order[i], order[j] = order[j], order[i]
        s = {"game": "trivia", "order": order, "idx": 0, "score": 0}
        _touch(sid, s)
        if params.get("answer") is None:
            q, _a = TRIVIA[order[0]]
            return {"ok": True, "data": {"session": sid},
                    "markdown": "🧠 Q1: %s\n\nReply `answer true` or `answer false`." % q}
    ans = " ".join(str(params.get("answer", "")).split()).lower()
    if ans not in ("true", "false", "t", "f", "yes", "no"):
        return FAIL("need_answer", "Reply `answer true` or `answer false`.")
    ans = "true" if ans in ("true", "t", "yes") else "false"
    _q, correct = TRIVIA[s["order"][s["idx"]]]
    hit = ans == correct
    if hit:
        s["score"] += 1
    s["idx"] += 1
    prefix = "✅ Correct!" if hit else "❌ Nope — it was **%s**." % correct
    if s["idx"] >= len(s["order"]):
        SESSIONS.pop(sid, None)
        return {"ok": True, "data": {"score": s["score"], "total": len(TRIVIA)},
                "markdown": "%s\n\n🏁 Final score: **%d/%d**." % (
                    prefix, s["score"], len(TRIVIA))}
    _touch(sid, s)
    q, _a = TRIVIA[s["order"][s["idx"]]]
    return {"ok": True, "data": {"session": sid, "score": s["score"]},
            "markdown": "%s (score %d)\n\n🧠 Q%d: %s" % (
                prefix, s["score"], s["idx"] + 1, q)}
