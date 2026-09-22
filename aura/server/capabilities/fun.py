"""Jokes, facts, cocktails, entertainment, workouts, recipes, nutrition.

Online providers are tried first (fresh content) with instant fallback to
the local datasets — these capabilities work fully offline."""

import secrets

from . import data as D
from .net import NetError, jget

FAIL = lambda code, message: {"ok": False, "code": code, "message": message}  # noqa: E731


def _pick(seq):
    return seq[secrets.randbelow(len(seq))]


# ── jokes ─────────────────────────────────────────────────────────────

def joke(params):
    kind = str(params.get("kind", "general")).strip().lower()
    if kind not in D.JOKES:
        kind = "general"
    if str(params.get("fresh", "")).lower() in ("yes", "true", "1"):
        try:
            _s, d = jget("https://official-joke-api.appspot.com/jokes/random", 8)
            if d.get("setup"):
                return {"ok": True, "data": {"kind": kind, "fresh": True},
                        "markdown": "😄 %s\n\n_%s_" % (d["setup"], d.get("punchline", ""))}
        except NetError:
            pass
    return {"ok": True, "data": {"kind": kind, "fresh": False},
            "markdown": "😄 %s" % _pick(D.JOKES[kind])}


def fact(params):
    kind = str(params.get("kind", "general")).strip().lower()
    if kind not in D.FACTS:
        kind = "general"
    if str(params.get("fresh", "")).lower() in ("yes", "true", "1"):
        try:
            if kind == "cat":
                _s, d = jget("https://catfact.ninja/fact", 8)
                if d.get("fact"):
                    return {"ok": True, "data": {"kind": kind, "fresh": True},
                            "markdown": "🐱 %s" % d["fact"]}
            else:
                _s, d = jget("https://uselessfacts.jsph.pl/api/v2/facts/random", 8)
                if d.get("text"):
                    return {"ok": True, "data": {"kind": kind, "fresh": True},
                            "markdown": "💡 %s" % d["text"]}
        except NetError:
            pass
    icon = {"general": "💡", "cat": "🐱", "science": "🔬"}.get(kind, "💡")
    return {"ok": True, "data": {"kind": kind, "fresh": False},
            "markdown": "%s %s" % (icon, _pick(D.FACTS[kind]))}


# ── cocktails ─────────────────────────────────────────────────────────

def cocktail(params):
    q = " ".join(str(params.get("query", "")).split()).lower()
    if q and any(w in q for w in ("egg", "curry", "oat", "protein", "paneer", "pancake", "dal ", "rice")) \
            and not any(n in q for n in D.COCKTAILS):
        return recipe({"query": q})  # food query, wrong door — serve it anyway
    have = str(params.get("ingredients", "")).lower()
    if have:
        words = {w.strip() for w in have.replace(",", " ").split() if w.strip()}
        scored = []
        for name, c in D.COCKTAILS.items():
            blob = " ".join(c["ingredients"]).lower()
            hits = sum(1 for w in words if len(w) > 2 and w in blob)
            if hits:
                scored.append((hits, name))
        if not scored:
            return {"ok": True, "data": {"matches": []},
                    "markdown": "🍹 Nothing in my list matches those ingredients. I know: %s." % (
                        ", ".join(sorted(D.COCKTAILS)))}
        scored.sort(reverse=True)
        names = [n for _, n in scored[:3]]
        lines = ["🍹 With that, you can make:"] + [
            "• **%s**%s" % (n.title(), "" if D.COCKTAILS[n]["alcoholic"] else " (no alcohol)") for n in names]
        lines.append("\nAsk “how do I make a %s” for the recipe." % names[0])
        return {"ok": True, "data": {"matches": names}, "markdown": "\n".join(lines)}
    if not q:
        return {"ok": True, "data": {"known": sorted(D.COCKTAILS)},
                "markdown": "🍹 I know %d drinks: %s.\n\nAsk for one by name, or tell me your ingredients." % (
                    len(D.COCKTAILS), ", ".join(sorted(D.COCKTAILS)))}
    hit = next((n for n in D.COCKTAILS if q in n or n in q), None)
    if hit is None:
        return {"ok": True, "data": {"matches": []},
                "markdown": "🍹 I don't know “%s”. I know: %s." % (
                    params.get("query"), ", ".join(sorted(D.COCKTAILS)))}
    c = D.COCKTAILS[hit]
    md = ["🍹 **%s** (%s%s)" % (hit.title(), c["glass"],
                                "" if c["alcoholic"] else ", no alcohol"),
          "", "**Ingredients:**"] + ["• " + i for i in c["ingredients"]] + [
        "", "**Method:** " + c["steps"]]
    return {"ok": True, "data": {"name": hit, **c}, "markdown": "\n".join(md)}


# ── entertainment ─────────────────────────────────────────────────────

def entertain(params):
    kind = str(params.get("kind", "bored")).strip().lower()
    if kind not in D.ENTERTAIN:
        kind = "bored"
    pool = list(D.ENTERTAIN[kind])
    picks = []
    for _ in range(min(3, len(pool))):
        picks.append(pool.pop(secrets.randbelow(len(pool))))
    titles = {"activity": "🎯 Try one of these", "watch": "📺 Worth watching",
              "listen": "🎧 Worth hearing", "draw": "✏️ Draw this",
              "bored": "😄 Boredom killers"}
    md = [titles[kind] + ":"] + ["• %s" % p for p in picks]
    md.append("\n_I don't know your taste yet — tell me what you like and I'll narrow it down._")
    return {"ok": True, "data": {"kind": kind, "picks": picks},
            "markdown": "\n".join(md)}


# ── health info (datasets; calculations live in offline.py) ───────────

_HEALTH_NOTE = "\n\n_General information, not medical advice. If something hurts or worries you, see a professional._"


def workout(params):
    level = str(params.get("level", "beginner")).strip().lower()
    if level not in D.WORKOUTS:
        level = "beginner"
    w = D.WORKOUTS[level]
    md = ["💪 **%s**" % w["title"], ""] + ["%d. %s" % (i + 1, x) for i, x in enumerate(w["items"])]
    md += ["", "_" + w["note"] + "_", _HEALTH_NOTE]
    return {"ok": True, "data": {"level": level}, "markdown": "\n".join(md)}


def recipe(params):
    q = " ".join(str(params.get("query", "protein")).split()).lower()
    if q and any(n in q or q in n for n in D.COCKTAILS):
        return cocktail({"query": q})  # drink query, wrong door — serve it anyway
    key = next((k for k in D.RECIPES if k in q), None)
    if "egg" in q or "masala" in q:
        key = "eggs"
    if "oat" in q:
        key = "oats"
    if key is None:
        if q and q != "protein":
            return {"ok": True, "data": {"known": sorted(D.RECIPES)},
                    "markdown": "🍳 I only know a few: **high-protein bowl**, **masala egg curry**, **overnight oats**. Which one?"}
        key = "protein"
    r = D.RECIPES[key]
    md = ["🍳 **%s**" % r["title"], "", "**You need:**"] + ["• " + i for i in r["items"]]
    md += ["", "**Method:** " + r["steps"]]
    return {"ok": True, "data": {"recipe": key}, "markdown": "\n".join(md)}


def nutrition(params):
    q = " ".join(str(params.get("food", "")).split()).lower()
    if not q:
        return FAIL("need_food", "Which food? “Calories in an apple”.")
    hit = next((f for f in D.NUTRITION if f in q or q in f), None)
    if hit is None:
        return {"ok": True, "data": {"known": sorted(D.NUTRITION)},
                "markdown": "🍎 I don't have “%s” in my table. I know %d common foods — try apple, rice, paneer, egg…" % (
                    params.get("food"), len(D.NUTRITION))}
    kcal, p, c, f = D.NUTRITION[hit]
    return {"ok": True, "data": {"food": hit, "kcal": kcal, "protein": p, "carbs": c, "fat": f},
            "markdown": "🍎 **%s** (per 100 g, approximate): **%g kcal** · protein %gg · carbs %gg · fat %gg.%s" % (
                hit, kcal, p, c, f, _HEALTH_NOTE)}
