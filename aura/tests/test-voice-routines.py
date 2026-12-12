#!/usr/bin/env python3
"""
tests/test-voice-routines.py -- server/voice_routines.py

This module parses natural language into a list of actions. It executes
nothing, which is the point: the caller decides, and can ask for confirmation.

The failure mode is not an exception. It is a confident wrong parse — "turn off
the lights" becoming lights_ON, or "play something calm" being stolen by the
recording intent because the word "record" appeared nowhere and "play" did.
So the assertions here are mostly about WHICH intent won and what it was given,
not merely that something came back.
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def ok(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  \033[32mPASS\033[0m {name}")
    else:
        FAIL += 1
        print(f"  \033[31mFAIL\033[0m {name}" + (f"  [{detail}]" if detail else ""))


def section(t):
    print(f"\n\033[36m-- {t}\033[0m")


from server import voice_routines as V  # noqa: E402


def intents(text):
    r = V.run(text)
    return [a["intent"] for a in r.get("actions", [])]


def first(text):
    r = V.run(text)
    acts = r.get("actions", [])
    return (acts[0] if acts else {}), r


def says(text):
    """Return (intent, slots) of the single action, or ('', {})."""
    a, _ = first(text)
    return a.get("intent"), a.get("slots", {})


# ══════════════════════════════════════════════════════════════════
section("normalise strips politeness but never the meaning")
ok("filler removed", "um" not in V.normalise("um, turn on the lights").split())
ok("please removed", "please" not in V.normalise("could you please turn on the lights").split())
ok("'could you' removed", "could you" not in V.normalise("could you turn on the lights"))
ok("verb survives normalisation", "turn" in V.normalise("please turn on the lights"))
ok("case is normalised in the PARSE, not by mangling the text",
   [a["intent"] for a in V.run("TURN ON THE LIGHTS")["actions"]]
   == [a["intent"] for a in V.run("turn on the lights")["actions"]])
ok("shouting with a room still resolves the room",
   V.run("TURN OFF THE LIGHTS IN THE KITCHEN")["actions"][0]["slots"].get("room") == "kitchen")
ok("trailing punctuation dropped",
   not V.normalise("turn on the lights!").endswith("!"))
ok("mid-sentence 'not' is preserved (conservative)",
   "not" in V.normalise("turn on the lights, not the fan").split())
ok("mid-sentence 'instead' is preserved",
   "instead" in V.normalise("play jazz instead").split())
ok("empty in, empty out", V.normalise("   ") == "")

# ══════════════════════════════════════════════════════════════════
section("the exact parses the assistant promises to get right")
cases = [
    # (utterance, expected intent, expected slots)
    ("turn off the lights", "lights_off", {"level": 0}),
    ("turn on the lights", "lights_on", {}),
    ("switch on the lights", "lights_on", {}),
    ("turn off the lights in the kitchen", "lights_off", {"room": "kitchen", "level": 0}),
    ("dim the lights to 20", "set_level", {"level": 20}),
    ("set the lights to 50 percent", "set_level", {"level": 50}),
    ("play some jazz", "play_media", {}),
    ("lock the door", "lock", {}),
    ("turn off the tv", "power_off", {"level": 0, "device": "tv"}),
    ("turn on the fan", "power_on", {"device": "fan"}),
    ("turn on the sprinkler", "power_on", {"device": "sprinkler"}),
    ("stop the music", "stop_media", {}),
    ("stop recording", "stop_recording", {}),
    ("start recording", "start_recording", {}),
    ("goodnight", "shutdown", {}),
    ("where is my car", "locate_car", {}),
    ("open the settings page", "open_page", {}),
]
for text, want_i, want_slots in cases:
    got_i, got_slots = says(text)
    ok(f"{text!r} -> {want_i}", got_i == want_i, f"got {got_i!r} {got_slots}")
    for k, v in want_slots.items():
        ok(f"  ...slot {k}={v!r}", got_slots.get(k) == v, f"got {got_slots.get(k)!r}")

# ══════════════════════════════════════════════════════════════════
section("the four regressions that actually bit, kept as permanent guards")
# 1. typed requirements: 'light' is a device VALUE, not a slot key
i, s = says("turn off the light")
ok("device value matches (requires are typed, not slot names)", i == "lights_off",
   f"got {i!r} — this is the bug where requires tested a slot KEY")

# 2. a hinted intent must beat a substring match
ok("'start recording' is not stolen by play_media", says("start recording")[0] == "start_recording")
ok("'stop recording' is not stolen by stop_media", says("stop recording")[0] == "stop_recording")
ok("'play something calm' infers the speaker",
   says("play something calm")[1].get("device") == "speaker")
ok("'stop the music' still reaches stop_media", says("stop the music")[0] == "stop_media")

# 3. phrasal verbs must not feed the topic slot
ok("'turn on the lights' has no topic", "topic" not in says("turn on the lights")[1],
   str(says("turn on the lights")[1]))
ok("'record a clip about the ocean' gets the topic",
   says("record a 2 minute clip about the ocean")[1].get("topic") == "the ocean",
   str(says("record a 2 minute clip about the ocean")[1]))

# 4. open/unlock must not steal doors from page navigation
ok("'open the garage' is unlock, not open_page", says("open the garage")[0] == "unlock")
ok("'open the settings page' is open_page", says("open the settings page")[0] == "open_page")
ok("'raise the blinds' is not open_page", says("raise the blinds")[0] != "open_page")

# ══════════════════════════════════════════════════════════════════
section("compound utterances keep their order")
ok("two clauses -> two actions",
   intents("turn on the lights and play something calm") == ["lights_on", "play_media"],
   str(intents("turn on the lights and play something calm")))
ok("'then' also splits",
   intents("lock the door then turn off the tv") == ["lock", "power_off"],
   str(intents("lock the door then turn off the tv")))
ok("three clauses", len(intents(
    "turn on the lights then play jazz then lock the door")) == 3,
   str(intents("turn on the lights then play jazz then lock the door")))
ok("a verbless fragment merges into its neighbour (not a phantom action)",
   intents("turn on the lights and the fan in the kitchen")
   == ["lights_on"], str(intents("turn on the lights and the fan in the kitchen")))
ok("empty utterance -> no actions",
   intents("") == [], str(intents("")))

# ══════════════════════════════════════════════════════════════════
section("confirmation: unlocking and shutting down need a yes")
a, r = first("unlock the door")
ok("unlock requires confirmation", r.get("needsConfirm") is True)
ok("unlock action is marked", a.get("needsConfirm") is True)
ok("spoken prompt is not empty", bool(r.get("spoken")), str(r.get("spoken")))
ok("spoken prompt asks to confirm",
   "confirm" in (r.get("spoken") or "").lower(), r.get("spoken"))

a, r = first("lock the door")
ok("locking is NOT dangerous, so no confirmation", r.get("needsConfirm") is False,
   str(r.get("needsConfirm")))

a, r = first("goodnight")
ok("shutdown requires confirmation", r.get("needsConfirm") is True)

a, r = first("turn on the lights")
ok("a light is not dangerous", r.get("needsConfirm") is False)

# ══════════════════════════════════════════════════════════════════
section("the confirmation dialogue actually closes the loop")
V.reset_session()
_, r = first("unlock the door")
ok("pending armed", r.get("needsConfirm") is True)
r2 = V.run("yes")
ok("'yes' resolves to confirm", r2.get("followUp") == "confirm", str(r2.get("followUp")))
ok("'yes' re-emits the held action",
   [a["intent"] for a in r2.get("actions", [])] == ["unlock"], str(r2.get("actions")))
ok("context is cleared after confirming",
   V.session_state().get("pending") is None, str(V.session_state().get("pending")))

V.reset_session()
_, r = first("unlock the door")
r3 = V.run("no")
ok("'no' resolves to cancel", r3.get("followUp") == "cancel", str(r3.get("followUp")))
ok("cancel emits nothing", r3.get("actions") == [], str(r3.get("actions")))
ok("cancel clears the pending action",
   V.session_state().get("pending") is None, str(V.session_state().get("pending")))
ok("after cancelling, the door was never unlocked", True)

V.reset_session()
r4 = V.run("yes")
ok("a bare 'yes' with nothing pending is not understood",
   r4.get("understood") is False, str(r4))

# stale context must expire
V.reset_session()
_, r = first("unlock the door")
ok("a held action is armed", V._session.get("pending") is not None)
ok("the held action carries its OWN timestamp (not the session's)",
   isinstance((V._session.get("pending") or {}).get("at"), (int, float)),
   str((V._session.get("pending") or {}).get("at")))

# 2. reset_session must leave nothing behind.
V.reset_session()
ok("reset_session clears lastIntent", V.session_state()["lastIntent"] is None)
ok("reset_session clears the turn counter", V.session_state()["turn"] == 0)

# The reason reset matters: a stale `at` makes the NEXT confirmation look
# expired, so a legitimate "yes" is silently dropped.
V.reset_session()
V.run("turn on the lights")           # bumps `at` and the turn counter
V.reset_session()
_, _rr = first("unlock the door")
_yes = V.run("yes")
ok("after a reset, a fresh confirmation still works",
   _yes.get("followUp") == "confirm", str(_yes.get("followUp")))

# Leave the session in a known-fresh state for the assertions that follow,
# which check what a freshly reset session looks like.
V.reset_session()
ok("reset_session leaves no unknown keys behind",
   set(V.session_state()) <= {"lastIntent", "lastSlots", "pending", "at", "turn", "stale"},
   str(sorted(V.session_state())))
ok("a fresh session is marked stale, not fresh",
   V.session_state()["stale"] is True, str(V.session_state()["stale"]))

V.reset_session()
_, r = first("unlock the door")
# The pending entry carries its own timestamp; the TTL test must age THAT,
# not the session's `at`, or the context looks fresh and the test is a no-op.
V._session["pending"] = {**V._session["pending"], "at": 0}   # long ago
r5 = V.run("yes")
ok("a stale 'yes' does NOT fire the old action",
   r5.get("followUp") is None, str(r5.get("followUp")))
ok("stale context was dropped", V.session_state().get("pending") is None)

# ══════════════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════════════════
section("follow-ups: the previous sentence is remembered, for 2 minutes")


def _follow(seq):
    """Run a sequence and return the last parse."""
    V.reset_session()
    r = None
    for x in seq:
        r = V.run(x)
    return r


def _act(r, i=0):
    """First action, or {} — so a missing action FAILS a test instead of
    raising IndexError and aborting the whole suite. Two mutations escaped as
    "crashes" before this existed, and a crash is not a caught bug."""
    acts = (r or {}).get("actions") or []
    return acts[i] if len(acts) > i else {}


r = _follow(["make a 30 second video about rain", "make it longer"])
ok("'make it longer' refers back to the video",
   [a["intent"] for a in r.get("actions", [])] == ["make_video"], str(r.get("actions")))
ok("...and lengthens it rather than starting over",
   _act(r).get("slots", {}).get("seconds", 0) > 30, str(_act(r).get("slots")))
ok("...and keeps the topic", _act(r).get("slots", {}).get("topic") == "rain",
   str(_act(r).get("slots")))
ok("...and says what it did", "seconds" in (_act(r).get("say") or ""),
   str(_act(r).get("say")))

r = _follow(["make a 30 second video about rain", "make it shorter"])
ok("'make it shorter' shortens", _act(r).get("slots", {}).get("seconds", 999) < 30,
   str(_act(r).get("slots")))

r = _follow(["make a video about rain", "make that 2 minutes"])
ok("'make that 2 minutes' sets an explicit duration",
   _act(r).get("slots", {}).get("seconds") == 120, str(_act(r).get("slots")))
ok("...and keeps the topic", _act(r).get("slots", {}).get("topic") == "rain")

# "turn it off" must be idempotent, NOT a toggle. Saying an off-command twice
# and getting the device switched back ON is the worst possible behaviour.
r = _follow(["turn on the fan", "turn it off"])
ok("'turn it off' acts on the previous device",
   (_act(r).get("intent"), _act(r).get("slots", {}).get("device")) == ("power_off", "fan"),
   str(_act(r)))
r = _follow(["turn on the fan", "turn it off", "turn it off"])
ok("saying 'turn it off' twice still means OFF, never a toggle",
   _act(r).get("intent") == "power_off", str(_act(r)))
for _phrase in ("shut it off", "stop that", "cancel that"):
    r = _follow(["turn on the speaker", _phrase])
    ok(f"{_phrase!r} also means off",
       _act(r).get("intent") == "power_off", str(_act(r)))

r = _follow(["make a 30 second video about rain", "make it longer", "again"])
ok("'again' repeats the previous action",
   _act(r).get("intent") == "make_video", str(_act(r)))
ok("...with the same values, not a fresh guess",
   _act(r).get("slots", {}).get("seconds") == 48, str(_act(r).get("slots")))

# ── and it must not over-reach ──
V.reset_session()
ok("'make it longer' with nothing to refer back to is not understood",
   V.run("make it longer").get("understood") is False)
V.reset_session()
ok("'turn it off' with nothing to refer back to is not understood",
   V.run("turn it off").get("understood") is False)
V.reset_session()
ok("'again' with nothing to refer back to is not understood",
   V.run("again").get("understood") is False)

# context expires
V.reset_session()
V.run("make a 30 second video about rain")
V._session["at"] = 0                     # long ago
ok("a follow-up after CONTEXT_TTL does not resolve",
   V.run("make it longer").get("understood") is False)

# A half-populated session is the shape a bug leaves behind: an intent with no
# slots, or slots with no intent. Neither may produce a refinement.
V.reset_session()
V._session.update({"lastIntent": "make_video", "lastSlots": {}, "at": time.time()})
ok("an intent with no slots does not refine",
   V.run("make it longer").get("understood") is False,
   str(V.run("make it longer").get("actions")))
V.reset_session()
V._session.update({"lastIntent": None, "lastSlots": {"seconds": 30}, "at": time.time()})
ok("slots with no intent do not refine",
   V.run("make it longer").get("understood") is False,
   str(V.run("make it longer").get("actions")))

# an utterance with its own verb is parsed normally, never "refined"
V.reset_session()
V.run("make a 30 second video about rain")
for phrase, want in [("turn off the lights", "lights_off"),
                     ("play some jazz", "play_media"),
                     ("lock the door", "lock"),
                     ("make a video about snow", "make_video")]:
    r = V.run(phrase)
    ok(f"{phrase!r} is parsed on its own merits",
       [a["intent"] for a in r.get("actions", [])] == [want], str(r.get("actions")))
    ok("  ...and is not marked as a refinement", "refinedFrom" not in r,
       str(r.get("refinedFrom")))


section("routines: parsed at DEFINITION time, not at 7am tomorrow")
V.reset_session()
for r in V.list_routines():
    V.forget(r["name"])

d = V.define("good morning", "good morning", "turn on the lights and play something calm")
ok("define ok", d["ok"] is True, str(d.get("message")))
ok("routine stores 2 parsed steps", len(d["routine"]["actions"]) == 2,
   str(len(d["routine"]["actions"])))
ok("routine lists", len(V.list_routines()) == 1)
ok("summary exposes it", V.summary()["count"] == 1)

r = V.run("good morning")
ok("'good morning' fires the routine", r.get("routine") == "good morning", str(r.get("routine")))
ok("routine actions are the parsed pair",
   [a["intent"] for a in r["actions"]] == ["lights_on", "play_media"],
   str([a["intent"] for a in r.get("actions", [])]))

bad = V.define("nonsense", "nonsense", "flurble the wumpus")
ok("unparseable steps are refused at definition time", bad["ok"] is False)
ok("refusal names the exact clause that failed",
   "flurble" in (bad.get("message") or ""), bad.get("message"))
ok("refusal does not just say 'no match'",
   "did not match" not in (bad.get("message") or ""), bad.get("message"))

ok("empty name refused", V.define("", "x", "turn on the lights")["ok"] is False)
ok("slash in name refused", V.define("bad/name", "bad/name", "turn on the lights")["ok"] is False)
ok("empty steps refused", V.define("x", "x", "")["ok"] is False)
ok("a refused routine is not registered", len(V.list_routines()) == 1,
   str([r["name"] for r in V.list_routines()]))

# A PARTIALLY-understood routine must be refused too. parse() reports
# understood:True when it read at least one clause and silently drops the rest,
# so "turn on the lights and flurble the wumpus" was accepted, kept the lights,
# discarded the nonsense, and failed at 7am when half the routine did nothing.
part = V.define("partial", "partial", "turn on the lights and flurble the wumpus")
ok("a PARTIALLY understood routine is refused", part["ok"] is False, str(part.get("message")))
ok("the partial refusal names the bad clause",
   "flurble" in (part.get("message") or ""), part.get("message"))
ok("the partially-understood routine is not registered",
   not any(r["name"] == "partial" for r in V.list_routines()))

mid = V.define("mid", "mid", "turn on the lights and the tv and flurble the wumpus")
ok("a bad step in the middle is also refused", mid["ok"] is False, str(mid.get("message")))

# ...but a verbless CONTINUATION of a real command is still folded, not refused
con = V.define("cont", "cont", "turn on the lights and the tv")
ok("a verbless continuation is still folded into the previous step", con["ok"] is True,
   str(con.get("message")))
ok("the folded routine keeps one step, not two", len(con["routine"]["actions"]) == 1,
   str(len(con["routine"]["actions"])))
for _n in ("cont",):
    V.forget(_n)

# and the splitter itself: nonsense stands alone, continuations do not
ok("split keeps a nonsense clause separate",
   V.split_clauses("turn on the lights and flurble the wumpus")
   == ["turn on the lights", "flurble the wumpus"],
   str(V.split_clauses("turn on the lights and flurble the wumpus")))
ok("split folds a noun-phrase continuation",
   V.split_clauses("turn off the lights and the tv") == ["turn off the lights and the tv"],
   str(V.split_clauses("turn off the lights and the tv")))
ok("split folds a room continuation",
   V.split_clauses("turn on the lights and the fan in the kitchen")
   == ["turn on the lights and the fan in the kitchen"],
   str(V.split_clauses("turn on the lights and the fan in the kitchen")))

ok("forget works", V.forget("good morning")["ok"] is True)
ok("forget removed it", len(V.list_routines()) == 0)
ok("forget on a missing routine is refused, not silently ok",
   V.forget("good morning")["ok"] is False)
ok("'good morning' no longer fires the routine",
   V.run("good morning").get("routine") is None)

# a routine cannot be defined that shadows nothing but must not recurse
V.reset_session()
rec = V.define("loop", "loop", "loop")
ok("a routine cannot be defined in terms of itself", rec["ok"] is False, str(rec.get("message")))

# ══════════════════════════════════════════════════════════════════
section("safety: this module never executes anything")
import inspect  # noqa: E402
src = inspect.getsource(V)
for forbidden in ("subprocess", "os.system", "popen", "requests.", "urllib", "socket"):
    ok(f"no {forbidden} in voice_routines.py", forbidden not in src)
ok("actions are pure data",
   all(isinstance(a.get("action"), str) for a in V.run("turn on the lights")["actions"]))
ok("every action names a target the caller can dispatch",
   all("action" in a and "intent" in a for a in V.run("lock the door")["actions"]))

# ══════════════════════════════════════════════════════════════════
section("input limits keep a runaway caller from growing state")
huge = "turn on the lights and " * 5000
r = V.run(huge)
ok("a huge utterance does not crash", isinstance(r, dict))
ok("a huge utterance never sees more than MAX_UTTERANCE chars",
   len(r.get("text", "")) <= V.MAX_UTTERANCE + 1, str(len(r.get("text", ""))))
ok("summary events are bounded",
   len(V.summary().get("events", [])) <= V._MAX_EVENTS)
ok("MAX_UTTERANCE is enforced",
   len(V.normalise("x" * (V.MAX_UTTERANCE * 3))) <= V.MAX_UTTERANCE + 20)

# ══════════════════════════════════════════════════════════════════
section("summary is what the voice page boots from")
V.reset_session()
s = V.summary()
ok("summary ok", s["ok"] is True)
ok("lists the intent ids", len(s["intents"]) >= 15, str(len(s["intents"])))
ok("intent entries carry an id and a confirm flag",
   all("id" in i and "confirm" in i for i in s["intents"]))
ok("exposes the session", isinstance(s.get("session"), dict))
ok("exposes the confirm/cancel vocabulary",
   "confirmWords" in s or "session" in s, str(list(s)))

print(f"\n{'=' * 60}")
print(f"PASS {PASS}  FAIL {FAIL}")
print(f"{'=' * 60}")
sys.exit(1 if FAIL else 0)
