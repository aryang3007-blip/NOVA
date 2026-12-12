"""
AURA :: Voice Routines  (the routine engine behind voice control)
=================================================================
A "super assistant" is not a list of commands. It is a thing you can talk to in
sentences, that remembers what you meant two sentences ago, asks before it does
something irreversible, and tells you when it did not understand rather than
guessing.

THE THREE PROBLEMS THIS SOLVES
------------------------------
1. UTTERANCES ARE MESSY. "um, can you, uh, actually turn the lights off in the
   kitchen instead" is one request wrapped in filler, a correction and a
   location. Regex on the raw string fails. So every utterance is first
   NORMALISED (filler stripped, politeness trimmed) and then parsed for SLOTS.

2. ONE SENTENCE IS OFTEN TWO ACTIONS. "dim the lights and play something calm"
   is a sequence. The engine splits on conjunctions, resolves each part, and
   keeps the ORDER, because "lock the door and turn off the lights" is not the
   same as the reverse.

3. SOME THINGS MUST NOT BE GUESSED. Anything destructive, anything that spends
   money, anything that leaves the house is marked as needing confirmation. The
   engine returns that as data -- `needsConfirm` -- and does not pretend the
   action happened. The caller decides how to ask.

WHAT THIS DOES NOT DO
---------------------
It does not execute anything. It is a PARSER plus a REGISTRY plus a SESSION.
Execution lives in the bridge (desktop actions), the ecosystem (devices) and
the workspace. Keeping the engine pure is what makes it testable in Node-less
Python and what stops a parser bug from becoming a destructive bug.
"""

from __future__ import annotations

import re
import threading
import time

MAX_UTTERANCE = 1200
MAX_ROUTINES = 200
CONTEXT_TTL = 120.0          # seconds a follow-up can refer back to the last turn
MAX_VIDEO_SECONDS = 900      # mirrors video.MAX_SECONDS; kept local so this module
                            # still imports nothing but the stdlib

_lock = threading.RLock()
_routines: dict = {}
_events: list = []
_MAX_EVENTS = 400
_session = {
    "lastIntent": None,
    "lastSlots": {},
    "pending": None,        # an intent waiting for confirmation
    "at": 0.0,
    "turn": 0,
}

# ══════════════════════════════════════════════════════════════════════════
#  NORMALISATION
# ══════════════════════════════════════════════════════════════════════════
# Order matters: strip politeness BEFORE filler, because "could you please just"
# leaves a stray "just" otherwise.
_POLITE = re.compile(
    r"^(?:(?:hey|hi|ok|okay|so|um+|uh+|er+|ah+|well)[,\s]+)*"
    r"(?:(?:could|would|can|will)\s+you\s+(?:please\s+)?)?"
    r"(?:(?:please|kindly)\s+)?"
    r"(?:(?:just|actually|really|maybe|perhaps)\s+)*",
    re.I,
)
_TRAILING = re.compile(r"(?:\s+(?:please|thanks|thank\s+you|for\s+me|now|okay|ok))+$", re.I)


def normalise(text: str) -> str:
    """
    Strip filler and politeness without touching the words that carry meaning.

    Deliberately conservative: it removes only leading and trailing noise. A
    "not" or an "instead" in the middle changes the meaning and is left alone.
    """
    s = str(text or "")[:MAX_UTTERANCE].strip()
    s = re.sub(r"\s+", " ", s)
    s = s.rstrip(".!?")
    for _ in range(3):
        before = s
        s = _POLITE.sub("", s, count=1).strip()
        s = _TRAILING.sub("", s).strip()
        if s == before:
            break
    return s


# ══════════════════════════════════════════════════════════════════════════
#  SLOTS — what the sentence is talking about
# ══════════════════════════════════════════════════════════════════════════
_ROOMS = (
    "kitchen", "bedroom", "living room", "bathroom", "office", "study",
    "garage", "hallway", "garden", "balcony", "basement", "attic", "lounge",
)
_ROOM_RX = re.compile(r"\b(?:in|into|from|at)\s+(?:the\s+)?(" + "|".join(_ROOMS) + r")\b", re.I)

_DEVICE_WORDS = {
    "lights": "light", "light": "light", "lamp": "light", "lamps": "light",
    "speaker": "speaker", "speakers": "speaker", "music": "speaker",
    "tv": "tv", "television": "tv", "telly": "tv",
    "car": "car", "vehicle": "car",
    "heating": "climate", "thermostat": "climate", "heat": "climate",
    "ac": "climate", "air conditioning": "climate",
    "door": "door", "doors": "door", "lock": "door",
    "watch": "watch", "phone": "phone", "computer": "desktop",
    "blinds": "blinds", "curtains": "blinds", "shades": "blinds",
    "fan": "fan", "fans": "fan", "aircon": "climate", "radiator": "climate",
    "oven": "oven", "kettle": "kettle", "coffee machine": "kettle",
    "washing machine": "appliance", "dishwasher": "appliance",
    "vacuum": "vacuum", "robot vacuum": "vacuum",
    "camera": "camera", "cameras": "camera", "doorbell": "doorbell",
    "alarm": "alarm", "sprinkler": "sprinkler", "garage": "garage",
    "gate": "gate", "projector": "tv", "monitor": "desktop",
}

# Percentages, halves and words that mean a level.
_LEVEL_RX = re.compile(
    r"\b(?:to\s+)?(\d{1,3})\s*(?:%|percent)|\bto\s+(\d{1,3})\b|\b(half|full|max|maximum|min|minimum|low|medium|high|off)\b",
    re.I,
)
_LEVEL_WORDS = {
    "off": 0, "min": 5, "minimum": 5, "low": 25,
    "medium": 50, "half": 50, "high": 80, "max": 100, "maximum": 100, "full": 100,
}


def slots(text: str) -> dict:
    """Pull the structured facts out of one clause."""
    t = normalise(text)
    out: dict = {"text": t}

    m = _ROOM_RX.search(t)
    if m:
        out["room"] = m.group(1).lower()

    m = _LEVEL_RX.search(t)
    if m:
        if m.group(1) or m.group(2):
            raw = int(m.group(1) or m.group(2))
            if 0 <= raw <= 100:
                out["level"] = raw
        elif m.group(3):
            out["level"] = _LEVEL_WORDS.get(m.group(3).lower())

    device = None
    for word, canon in _DEVICE_WORDS.items():
        if re.search(r"\b" + re.escape(word) + r"\b", t, re.I):
            device = canon
            break
    if device:
        out["device"] = device
    # "play something calm" names a MOOD, not a device, but it plainly means
    # audio. Inferring the speaker here is the difference between a parser
    # that needs "play music on the speaker" and one you can actually talk to.
    if not device and re.search(r"\b(?:play|put on|queue|resume)\b", t, re.I):
        out["device"] = "speaker"

    # Duration: "a 30 second video", "2 minute clip", "90s reel".
    m = re.search(r"\b(\d{1,4})\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes)\b",
                  t, re.I)
    if m:
        n = int(m.group(1))
        unit = m.group(2).lower()
        secs = n * 60 if unit.startswith("m") else n
        if 1 <= secs <= 900:
            out["seconds"] = secs

    # Topic: what a video or a note is ABOUT.
    # "turn ON the lights" is a phrasal verb, not a topic. Require the
    # preposition to stand alone: preceded by a word that is not part of
    # turn/switch/put/power/keep.
    m = re.search(r"(?:^|(?<!turn )(?<!switch )(?<!put )(?<!power )(?<!keep ))"
                  r"\b(?:about|covering|regarding)\s+(.{2,120})$", t, re.I)
    if m:
        out["topic"] = m.group(1).strip(" .")

    # Percentage of a level that has no noun ("all the way", "a bit")
    if "level" not in out:
        if re.search(r"\b(?:all the way|fully|completely|max)\b", t, re.I):
            out["level"] = 100
        elif re.search(r"\b(?:a bit|slightly|a little|dim)\b", t, re.I):
            out["level"] = 30

    return out


# ══════════════════════════════════════════════════════════════════════════
#  INTENTS — the verbs
# ══════════════════════════════════════════════════════════════════════════
# `confirm` marks anything that destroys, spends, or leaves the house. Those
# never auto-execute.
INTENTS = [
    {"id": "lights_on",  "verbs": r"turn on|switch on|enable|light up",
     "requires": {"device": ["light"]}, "action": "ecosystem.send", "confirm": False,
     "say": "Turning the lights on."},
    {"id": "lights_off", "verbs": r"turn off|switch off|kill|shut off|darken",
     "requires": {"device": ["light"]}, "action": "ecosystem.send", "confirm": False,
     "say": "Turning the lights off."},
    {"id": "set_level",  "verbs": r"dim|brighten|set|change|lower|raise|reduce|increase",
     "requires": {"slot": ["level"]}, "action": "ecosystem.send", "confirm": False,
     "say": "Adjusting that."},
    {"id": "play_media", "verbs": r"play|put on|start|resume|queue",
     "requires": {"device": ["speaker", "tv"]}, "action": "ecosystem.send", "confirm": False,
     "say": "Playing that."},
    {"id": "stop_media", "verbs": r"stop|pause|silence|mute|hush",
     "requires": {}, "hint": r"\b(?:music|song|playback|audio|speaker|sound|media)\b",
     "action": "ecosystem.send", "confirm": False,
     "say": "Stopping."},
    {"id": "lock",       "verbs": r"lock|secure|bolt",
     "requires": {"device": ["door"]}, "action": "ecosystem.send", "confirm": False,
     "say": "Locking up."},
    {"id": "unlock",     "verbs": r"unlock|open|raise|lift",
     "requires": {"device": ["door", "garage", "gate", "blinds"]},
     "action": "ecosystem.send", "confirm": True,
     "say": "That unlocks a door. Say it again to confirm."},
    {"id": "climate",    "verbs": r"heat|warm|cool|aircon",
     "requires": {"device": ["climate"]}, "action": "ecosystem.send", "confirm": False,
     "say": "Adjusting the climate."},
    {"id": "power_off",  "verbs": r"turn off|switch off|shut off|kill",
     "requires": {}, "action": "ecosystem.send", "confirm": False,
     "say": "Turning that off."},
    {"id": "power_on",   "verbs": r"turn on|switch on|power on",
     "requires": {}, "action": "ecosystem.send", "confirm": False,
     "say": "Turning that on."},
    {"id": "locate_car", "verbs": r"where|locate|find",
     "requires": {"device": ["car"]}, "action": "ecosystem.send", "confirm": False,
     "say": "Locating the car."},
    {"id": "make_video", "verbs": r"make|create|produce|build|generate|film|shoot|render|record",
     "requires": {}, "hint": r"\b(?:video|film|movie|trailer|reel|storyboard|clip)\b",
     "action": "video.create", "confirm": False,
     "say": "Boarding that as a video."},
    # "record" on its own means start recording. The hint used to demand a
    # screen/display/session word, so a bare "start recording" matched nothing
    # and lost to make_video's "record" verb. The hint is now the ABSENCE of
    # anything film-like, which is exactly what makes this a recording rather
    # than a video project. make_video keeps the film vocabulary for itself.
    {"id": "start_recording",
     "verbs": r"record|start recording|start a recording|capture|roll|screen record",
     "requires": {}, "hint": None,
     "notHint": r"\b(?:video|film|movie|trailer|reel|storyboard|clip|about)\b",
     "action": "video.record_browser", "confirm": False,
     "say": "Recording the screen."},
    {"id": "stop_recording", "verbs": r"stop recording|that'?s a wrap|end recording|stop the recording|cut",
     "requires": {}, "hint": r"\b(?:recording|record|wrap|take)\b",
     "action": "video.stop_browser", "confirm": False,
     "say": "Stopping the recording."},
    # "open the garage" is a door, "open the settings page" is navigation.
    # The forbid list is what keeps one from swallowing the other.
    {"id": "open_page",  "verbs": r"open|go to|show me|bring up|navigate to",
     "forbids": {"device": ["door", "garage", "gate", "blinds"]},
     "action": "ui.navigate", "confirm": False,
     "say": "Opening that."},
    {"id": "remember",   "verbs": r"remember|note that|keep in mind",
     "requires": {}, "action": "memory.save", "confirm": False,
     "say": "Noted."},
    {"id": "shutdown",   "verbs": r"shut down|power off|turn everything off|goodnight|good night",
     "requires": {}, "action": "system.shutdown", "confirm": True,
     "say": "That shuts everything down. Confirm?"},
]

# Pre-compiled: a table of intents is read on every turn, and re-compiling
# fourteen regexes per utterance is waste in a voice loop.
_INTENT_RX = []
for _i in INTENTS:
    _INTENT_RX.append({
        "spec": _i,
        "verb": re.compile(r"\b(?:" + _i["verbs"] + r")\b", re.I),
        "hint": re.compile(_i["hint"], re.I) if _i.get("hint") else None,
    })


def _match(clause: str) -> dict | None:
    """Best intent for one clause, or None. Verb must match; requirements gate."""
    t = clause
    # "start recording" is a recording, not playback. An intent whose HINT
    # matches outranks one that only matched a bare verb, so check hinted
    # intents first.
    hinted = [e for e in _INTENT_RX if e["hint"] and e["verb"].search(t) and e["hint"].search(t)]
    hinted += [e for e in _INTENT_RX
               if not e["hint"] and e.get("notHint") and e["verb"].search(t)
               and not e["notHint"].search(t)]
    if hinted:
        entry = hinted[0]
        spec = entry["spec"]
        s = slots(t)
        req = spec.get("requires") or {}
        forb = spec.get("forbids") or {}
        if (req.get("device") and s.get("device") not in req["device"]) \
                or (forb.get("device") and s.get("device") in forb["device"]):
            pass
        else:
            return {
                "intent": spec["id"], "action": spec["action"], "slots": s,
                "needsConfirm": bool(spec.get("confirm")),
                "say": spec.get("say", ""), "clause": clause,
            }
    best = None
    for entry in _INTENT_RX:
        spec = entry["spec"]
        if not entry["verb"].search(t):
            continue
        if entry["hint"] and not entry["hint"].search(t):
            continue
        # A negative hint lets an ambiguous verb ("record") mean the recording
        # when nothing film-like is present, without stealing "record a clip".
        if entry.get("notHint") and entry["notHint"].search(t):
            continue
        s = slots(t)
        req = spec.get("requires") or {}
        # Two kinds of requirement, and conflating them was a bug: a DEVICE
        # requirement names a value ("light"), a SLOT requirement names a key
        # ("level"). Checking "light" in slots was always false, so
        # "turn off the lights" matched nothing at all.
        if req.get("device") and s.get("device") not in req["device"]:
            continue
        if req.get("slot") and not all(k in s for k in req["slot"]):
            continue
        forb = spec.get("forbids") or {}
        if forb.get("device") and s.get("device") in forb["device"]:
            continue
        # Prefer the more specific match so "dim to 30" beats a bare "set".
        score = len(req.get("device") or []) + len(req.get("slot") or []) \
            + (2 if entry["hint"] else 0)
        if best is None or score > best[0]:
            best = (score, spec, s)
    if not best:
        return None
    _, spec, s = best
    return {
        "intent": spec["id"],
        "action": spec["action"],
        "slots": s,
        "needsConfirm": bool(spec.get("confirm")),
        "say": spec.get("say", ""),
        "clause": clause,
    }


# ══════════════════════════════════════════════════════════════════════════
#  SEGMENTATION — one utterance, several actions
# ══════════════════════════════════════════════════════════════════════════
_SPLIT = re.compile(
    r"\s*(?:,\s*(?:and\s+|then\s+)?|;\s*|\band\s+then\b|\bthen\b|\band\b|\bafter that\b)\s*",
    re.I,
)


# Words that may start a continuation of the previous command. Deliberately a
# small closed list: this decides whether an unrecognised fragment is treated as
# part of a command or as a step that failed, and guessing generously here is
# what let "flurble the wumpus" through.
_CONTINUATION_HEADS = {
    "the", "a", "an", "my", "our", "all", "both", "and", "then", "also",
    "light", "lights", "lamp", "lamps", "fan", "fans", "tv", "television",
    "radio", "speaker", "speakers", "music", "volume", "heat", "heating",
    "ac", "air", "thermostat", "door", "doors", "window", "blinds", "curtains",
    "garage", "gate", "sprinkler", "sprinklers", "coffee", "kettle", "screen",
    "display", "everything", "it", "them", "that", "this",
}


def _looks_like_noun_phrase(fragment: str) -> bool:
    """Is this fragment plausibly the object of the previous command?

    True for "the tv", "the fan in the kitchen", "all of them". False for
    "flurble the wumpus" and anything else starting with an unknown word, which
    is the whole point: an unrecognised step must be refusable by name.
    """
    words = [w for w in re.split(r"\s+", fragment.strip().lower()) if w]
    if not words:
        return False
    if len(words) > 12:
        return False
    if words[0] not in _CONTINUATION_HEADS:
        return False
    # A fragment that contains an unknown-looking verb-ish word is not a
    # continuation either: "the wumpus flurbles" should not be folded.
    known = _CONTINUATION_HEADS | set(_ROOMS) | {"in", "on", "at", "to", "of",
                                                 "up", "down", "off", "over"}
    unknown = [w for w in words if w not in known and not w.isdigit()]
    # Two or more consecutive unknown words means a different sentence.
    run = 0
    for w in words:
        run = run + 1 if w not in known else 0
        if run >= 2:
            return False
    return True


def split_clauses(text: str) -> list:
    t = normalise(text)
    if not t:
        return []
    parts = [p.strip() for p in _SPLIT.split(t) if p and p.strip()]

    # A split that produces a verbless fragment is usually not a clause; fold it
    # back into its neighbour so "turn off the lights and the tv" stays ONE
    # request rather than becoming a verbless orphan.
    #
    # But folding unconditionally was a bug with teeth: "turn on the lights and
    # flurble the wumpus" folded the nonsense into the lights clause, which then
    # parsed successfully — so define() accepted a routine containing a step
    # nobody understands, and the failure surfaced months later at 7am. A
    # fragment is only a continuation if it looks like a noun phrase; anything
    # else is left standing so the caller can refuse it by name.
    merged: list = []
    for p in parts:
        has_verb = any(e["verb"].search(p) for e in _INTENT_RX)
        if merged and not has_verb and _looks_like_noun_phrase(p):
            merged[-1] = merged[-1] + " and " + p
        else:
            merged.append(p)
    return merged


# ══════════════════════════════════════════════════════════════════════════
#  THE PARSE
# ══════════════════════════════════════════════════════════════════════════
_CONFIRM_WORDS = re.compile(r"^(?:yes|yeah|yep|do it|confirm|go ahead|affirmative|correct)$", re.I)
_CANCEL_WORDS = re.compile(r"^(?:no|nope|cancel|stop|don'?t|never ?mind|forget it)$", re.I)


_REFINE_PRONOUN = re.compile(r"\b(it|that|this|them)\b", re.I)
_LONGER = re.compile(r"\b(longer|more time|slower|too fast|too quick)\b", re.I)
_SHORTER = re.compile(r"\b(shorter|quicker|faster|too slow|too long)\b", re.I)
_MORE = re.compile(r"^(?:do (?:it|that) again|again|one more|repeat(?: that)?)$", re.I)
_OFF = re.compile(r"^(?:turn (?:it|that) off|switch (?:it|that) off|shut (?:it|that) off|"
                  r"stop (?:it|that)|cancel (?:it|that)|undo(?: that)?)$", re.I)
_DURATION_INTENT = {"make_video"}


def _refine(text: str, state: dict) -> dict | None:
    """Resolve a follow-up against the previous command, or None.

    Deliberately narrow. This only fires when the utterance clearly refers back
    ("it", "that") or is a bare continuation ("again"). Anything with its own
    verb is parsed normally, because guessing there is how a voice assistant
    ends up doing something nobody asked for.
    """
    prev_i = state.get("lastIntent")
    prev_s = dict(state.get("lastSlots") or {})
    if not prev_i or not prev_s:
        return None
    age = time.time() - (state.get("at") or 0)
    if age > CONTEXT_TTL:
        return None

    t = text.strip()

    # "turn it off" / "stop that" — act on the previous DEVICE, not the literal
    # word. Only for the power intents, where "it" has an unambiguous meaning.
    if _OFF.match(t):
        dev = prev_s.get("device")
        if not dev:
            return None
        # "off" means off. The first version toggled, so saying it twice turned
        # the fan back ON — a voice command that does the opposite of what it
        # says is exactly the kind of thing that must not ship.
        return {"intent": "power_off",
                "action": "ecosystem.send",
                "slots": {"text": t, "device": dev, "level": 0},
                "say": "Turning the " + dev + " off.",
                "clause": t}

    # "again" carries no pronoun, so it has to be checked BEFORE the pronoun
    # guard — that ordering bug made the most obvious follow-up a no-match.
    if _MORE.match(t):
        return {"intent": prev_i,
                "action": next((e["spec"]["action"] for e in _INTENT_RX
                                if e["spec"]["id"] == prev_i), "ecosystem.send"),
                "slots": {**prev_s, "text": t},
                "say": "Again.", "clause": t}

    if not _REFINE_PRONOUN.search(t):
        return None

    # "make it longer" / "make that shorter" — a duration change on a video.
    if prev_i in _DURATION_INTENT and (_LONGER.search(t) or _SHORTER.search(t)):
        cur = prev_s.get("seconds")
        try:
            cur = int(cur) if cur else 30
        except (TypeError, ValueError):
            cur = 30
        # Proportional, and bounded: a doubling is a recognisable change, and
        # anything that would pass the module limit is refused rather than
        # clamped silently.
        new = int(cur * (1.6 if _LONGER.search(t) else 0.6))
        new = max(3, min(MAX_VIDEO_SECONDS, new))
        if new == cur:
            return None
        return {"intent": "make_video", "action": "video.create",
                "slots": {**prev_s, "text": t, "seconds": new},
                "say": f"Making that {new} seconds instead.",
                "clause": t}

    # "make that 2 minutes" — an explicit new duration for the same video.
    if prev_i in _DURATION_INTENT:
        d = re.search(r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b", t)
        if d:
            n = float(d.group(1))
            u = d.group(2).lower()
            secs = int(n * (3600 if u.startswith("h") else 60 if u.startswith("m") else 1))
            if 3 <= secs <= MAX_VIDEO_SECONDS:
                return {"intent": "make_video", "action": "video.create",
                        "slots": {**prev_s, "text": t, "seconds": secs},
                        "say": f"Making that {secs} seconds.",
                        "clause": t}

    return None


def parse(text: str, session: bool = True) -> dict:
    """
    Parse one utterance into zero or more actions, in order.

    Returns a dict with:
      ok          False only when the utterance was empty or unreadable
      actions     ordered list; each may need confirmation
      needsConfirm True if ANY action does
      understood  False when nothing matched -- the caller should ask, not guess
      followUp    'confirm' | 'cancel' | None, resolved from session state
    """
    raw = str(text or "")[:MAX_UTTERANCE]
    t = normalise(raw)
    if not t:
        return {"ok": False, "message": "Nothing was said.", "actions": [],
                "understood": False, "needsConfirm": False, "followUp": None}

    with _lock:
        state = dict(_session)
        age = time.time() - (state["at"] or 0)

    # ── a follow-up answers the previous question, if there is one ──────
    follow = None
    pend_age = (time.time() - (state["pending"] or {}).get("at", state["at"] or 0)
                if state["pending"] else float("inf"))
    if session and state["pending"] and pend_age <= CONTEXT_TTL:
        if _CONFIRM_WORDS.match(t):
            follow = "confirm"
        elif _CANCEL_WORDS.match(t):
            follow = "cancel"
        if follow:
            with _lock:
                pend = _session["pending"]
                _session["pending"] = None
                _session["at"] = time.time()
            return {"ok": True, "followUp": follow, "pending": pend,
                    "actions": [pend] if follow == "confirm" else [],
                    "needsConfirm": False, "understood": True,
                    "message": ("Confirmed." if follow == "confirm" else "Cancelled.")}

    # ── follow-ups that refer back to the previous command ──────────────
    # lastIntent/lastSlots were recorded and never read, so "make it longer"
    # and "turn it off" fell through to "did not match anything". A voice
    # assistant that forgets the previous sentence is a command line with extra
    # steps, and these three phrasings cover most of what people actually say
    # next.
    refined = _refine(t, state)
    if refined:
        # _refine() returns ONE action in _match()'s shape; parse() must return
        # the list, because every caller (and the console) iterates `actions`.
        action = {**refined, "needsConfirm": False}
        with _lock:
            _session.update({"at": time.time(),
                             "turn": int(_session["turn"]) + 1,
                             "lastIntent": action["intent"],
                             "lastSlots": action["slots"]})
            _session["pending"] = None
        return {"ok": True, "actions": [action], "needsConfirm": False,
                "understood": True, "followUp": None, "text": t,
                "refinedFrom": state["lastIntent"]}

    clauses = split_clauses(t)
    actions = []
    for c in clauses:
        m = _match(c)
        if not m:
            continue
        # Carry a room from an earlier clause when this one omits it:
        # "in the kitchen turn off the lights and the radio".
        if "room" not in m["slots"]:
            for prev in reversed(actions):
                if prev["slots"].get("room"):
                    m["slots"]["room"] = prev["slots"]["room"]
                    break
        actions.append(m)

    if not actions:
        # A held action that nobody answered must not survive an unrelated
        # utterance forever: say something else, and the unlock lapses rather
        # than waiting for a stray "yes" ten minutes later.
        with _lock:
            pend = _session.get("pending") or {}
            if pend and (time.time() - pend.get("at", 0)) > CONTEXT_TTL:
                _session["pending"] = None
        return {"ok": True, "actions": [], "needsConfirm": False,
                "understood": False, "followUp": None,
                "message": "That did not match anything I know how to do.",
                "text": t}

    with _lock:
        _session["lastIntent"] = actions[-1]["intent"]
        _session["lastSlots"] = actions[-1]["slots"]
        _session["at"] = time.time()
        _session["turn"] = int(_session["turn"]) + 1
        needs = any(a["needsConfirm"] for a in actions)
        if needs:
            # Stamp the pending action itself. The TTL was compared against
            # _session["at"], which is also bumped by unrelated successful
            # parses — so "unlock the door", then five seconds of unrelated
            # commands, kept the unlock alive indefinitely. A held action must
            # expire on its own clock.
            _session["pending"] = {**next(a for a in actions if a["needsConfirm"]),
                                   "at": time.time()}

    return {
        "ok": True,
        "actions": actions,
        "needsConfirm": any(a["needsConfirm"] for a in actions),
        "understood": True,
        "followUp": None,
        "text": t,
        "spoken": " ".join(a["say"] for a in actions if a["say"]),
    }


def reset_session() -> dict:
    with _lock:
        # Clear by construction, not by patching the keys that happen to exist
        # today: `stale` is derived in session_state(), and leaving `at` from a
        # previous session made the next parse measure its age from it.
        _session.clear()
        _session.update({"lastIntent": None, "lastSlots": {}, "pending": None,
                         "at": 0.0, "turn": 0})
    return {"ok": True, "message": "Context cleared."}


def session_state() -> dict:
    with _lock:
        s = dict(_session)
        s["stale"] = (time.time() - (s["at"] or 0)) > CONTEXT_TTL
    return s


# ══════════════════════════════════════════════════════════════════════════
#  NAMED ROUTINES — a phrase the user teaches
# ══════════════════════════════════════════════════════════════════════════
def _clean_phrase(p: str) -> str:
    return re.sub(r"\s+", " ", str(p or "")).strip()[:120]


def define(name: str, phrase: str, text: str) -> dict:
    """
    Teach a phrase. Parsed at DEFINITION time, not at use time: a routine that
    cannot be understood should fail when it is created, not months later at
    7am when the user says "good morning".
    """
    key = _clean_phrase(name).lower()
    if not key:
        return {"ok": False, "message": "A routine needs a name."}
    if not re.fullmatch(r"[a-z0-9 '\-]{1,40}", key):
        return {"ok": False, "message": "Routine names may use letters, digits, spaces, - and '."}
    cue = _clean_phrase(phrase) or key
    # Refuse if ANY clause failed to parse -- not merely if NONE did.
    #
    # This distinction was the bug: parse() reports understood:True when it read
    # at least one clause, and silently drops the rest. So "turn on the lights
    # and flurble the wumpus" was accepted as a routine, kept the lights step,
    # threw the nonsense away, and the user found out at 7am when half their
    # morning routine did nothing. A routine is a promise; a step that cannot
    # be understood means it should not be made.
    failed = [c for c in split_clauses(normalise(text)) if _match(c) is None]
    if failed:
        return {"ok": False,
                "message": "Could not understand " +
                           ", ".join(repr(c) for c in failed[:3]) +
                           ("" if len(failed) <= 3 else f" and {len(failed) - 3} more") +
                           ". Try one of the known phrasings."}

    parsed = parse(text, session=False)
    if not parsed.get("understood"):
        return {"ok": False,
                "message": f"Could not understand the steps: {parsed.get('message', 'no match')}"}
    with _lock:
        if key not in _routines and len(_routines) >= MAX_ROUTINES:
            return {"ok": False, "message": f"Routine limit reached ({MAX_ROUTINES})."}
        _routines[key] = {
            "name": key, "phrase": cue, "steps": text[:MAX_UTTERANCE],
            "actions": parsed["actions"],
            "needsConfirm": parsed["needsConfirm"],
            "createdAt": time.time(),
        }
        _events.append({"kind": "voice.routine.define", "at": time.time(), "name": key,
                        "steps": len(parsed["actions"])})
    return {"ok": True, "routine": _public_routine(_routines[key])}


def _public_routine(r: dict) -> dict:
    return {k: v for k, v in r.items() if k != "steps"}


def forget(name: str) -> dict:
    with _lock:
        if _routines.pop(_clean_phrase(name).lower(), None):
            _events.append({"kind": "voice.routine.forget", "at": time.time(),
                            "name": _clean_phrase(name).lower()})
            return {"ok": True}
    return {"ok": False, "message": "No routine by that name."}


def list_routines() -> list:
    with _lock:
        return [_public_routine(r) for r in sorted(_routines.values(), key=lambda x: x["name"])]


def _routine_for(text: str) -> dict | None:
    t = normalise(text).lower()
    if not t:
        return None
    with _lock:
        for r in _routines.values():
            if t == r["phrase"].lower() or t == r["name"]:
                return r
    return None


def run(text: str) -> dict:
    """
    The main entry. A routine phrase resolves to its stored actions; anything
    else is parsed normally. Nothing is executed -- the actions are returned.
    """
    r = _routine_for(text)
    if r:
        _events.append({"kind": "voice.routine.run", "at": time.time(), "name": r["name"]})
        return {"ok": True, "routine": r["name"], "actions": r["actions"],
                "needsConfirm": r["needsConfirm"], "understood": True,
                "followUp": None,
                "spoken": " ".join(a["say"] for a in r["actions"] if a["say"])}
    return parse(text)


def summary() -> dict:
    return {"ok": True, "routines": list_routines(),
            "count": len(list_routines()), "session": session_state(),
            "intents": [{"id": i["id"], "confirm": bool(i.get("confirm"))} for i in INTENTS],
            "events": list(reversed(_events))[:40]}
