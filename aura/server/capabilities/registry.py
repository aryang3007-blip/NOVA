"""The capability registry: every tool behind one dispatcher.

cap_list()  -> metadata for UIs and tests (name, description, online?, params)
cap_run(name, params) -> {ok, cap, markdown, data?} | {ok: False, code, message}

Capabilities are markdown-first: the tool owns its reply formatting so
chat, voice and future surfaces share one path. Online capabilities fail
honestly (code "offline") instead of inventing data.
"""

from . import fun, games, media, offline, online, reuse

_CAPABILITIES = {
    # ── offline deterministic ──
    "random_number": {"fn": offline.rnumber, "online": False,
                      "desc": "Random integers in a range",
                      "params": {"min": "int", "max": "int", "count": "int"}},
    "random_pick": {"fn": offline.rpick, "online": False,
                    "desc": "Pick randomly from a list",
                    "params": {"items": "list|csv", "count": "int"}},
    "random_password": {"fn": offline.rpassword, "online": False,
                        "desc": "Secure random password",
                        "params": {"length": "int", "symbols": "yes|no"}},
    "base_convert": {"fn": offline.base_convert, "online": False,
                     "desc": "Convert between binary/octal/decimal/hex",
                     "params": {"value": "str", "to": "bin|oct|dec|hex", "from": "str?"}},
    "bmi": {"fn": offline.bmi, "online": False,
            "desc": "Body-mass index from kg + cm (informational)",
            "params": {"weight_kg": "num", "height_cm": "num"}},
    "bmr": {"fn": offline.bmr, "online": False,
            "desc": "Basal metabolic rate, Mifflin-St Jeor (informational)",
            "params": {"weight_kg": "num", "height_cm": "num", "age": "int", "sex": "male|female"}},
    "factor": {"fn": offline.factor, "online": False,
               "desc": "Prime factorization",
               "params": {"n": "int"}},
    "quadratic": {"fn": offline.quadratic, "online": False,
                  "desc": "Solve ax²+bx+c=0 (real or complex roots)",
                  "params": {"a": "num", "b": "num", "c": "num"}},
    "matrix": {"fn": offline.matrix, "online": False,
               "desc": "Matrix add / multiply / determinant (≤5×5)",
               "params": {"op": "add|mul|det", "a": "rows", "b": "rows?"}},
    # ── fun: offline datasets, fresh-online optional ──
    "joke": {"fn": fun.joke, "online": False,
             "desc": "A joke (kinds: general, dad, programming)",
             "params": {"kind": "str?", "fresh": "bool?"}},
    "fact": {"fn": fun.fact, "online": False,
             "desc": "A fun fact (kinds: general, cat, science)",
             "params": {"kind": "str?", "fresh": "bool?"}},
    "cocktail": {"fn": fun.cocktail, "online": False,
                 "desc": "Drink recipes, by name or by your ingredients",
                 "params": {"query": "str?", "ingredients": "str?"}},
    "entertain": {"fn": fun.entertain, "online": False,
                  "desc": "Boredom killers: activity, watch, listen, draw, bored",
                  "params": {"kind": "str?"}},
    "workout": {"fn": fun.workout, "online": False,
                "desc": "Guided routines: beginner, intermediate, desk",
                "params": {"level": "str?"}},
    "recipe": {"fn": fun.recipe, "online": False,
               "desc": "Simple recipes incl. high-protein",
               "params": {"query": "str?"}},
    "nutrition": {"fn": fun.nutrition, "online": False,
                  "desc": "Approximate calories/macros for common foods",
                  "params": {"food": "str"}},
    # ── chat games (stateful sessions) ──
    "rps": {"fn": games.rps, "online": False,
            "desc": "Rock-paper-scissors round",
            "params": {"move": "rock|paper|scissors"}},
    "guess": {"fn": games.guess, "online": False,
              "desc": "Guess-the-number session",
              "params": {"guess": "int?", "max": "int?", "session": "str?"}},
    "hangman": {"fn": games.hangman, "online": False,
                "desc": "Hangman session",
                "params": {"letter": "str?", "session": "str?"}},
    "wordle": {"fn": games.wordle, "online": False,
               "desc": "Wordle session (5 letters, 6 tries)",
               "params": {"word": "str?", "session": "str?"}},
    "trivia": {"fn": games.trivia, "online": False,
               "desc": "True/false trivia quiz",
               "params": {"answer": "str?", "session": "str?"}},
    # ── online (honest offline failures) ──
    "weather": {"fn": online.weather, "online": True,
                "desc": "Current weather for a place (Open-Meteo)",
                "params": {"place": "str"}},
    "forecast": {"fn": online.forecast, "online": True,
                 "desc": "Multi-day forecast (Open-Meteo)",
                 "params": {"place": "str", "days": "int?"}},
    "news": {"fn": online.news, "online": True,
             "desc": "Latest world headlines, optional topic filter",
             "params": {"topic": "str?", "count": "int?"}},
    "stocks": {"fn": online.stocks, "online": True,
               "desc": "Stock quote (Stooq; NSE via .BO suffix)",
               "params": {"symbol": "str"}},
    "crypto": {"fn": online.crypto, "online": True,
               "desc": "Crypto price + 24h change (CoinGecko)",
               "params": {"coin": "str?", "currency": "str?"}},
    "forex": {"fn": online.forex, "online": True,
              "desc": "ECB reference exchange rate",
              "params": {"currency": "str", "base": "str?"}},
    "sports": {"fn": online.sports, "online": True,
               "desc": "Football league tables (needs FOOTBALL_DATA_KEY)",
               "params": {"competition": "str?"}},
    "translate": {"fn": online.translate, "online": True,
                  "desc": "Translate text (MyMemory free tier)",
                  "params": {"text": "str", "target": "str", "source": "str?"}},
    # ── media (optional deps) ──
    "qr": {"fn": media.qr, "online": False,
           "desc": "Generate a QR code image",
           "params": {"text": "str"}},
    "image_info": {"fn": media.image_info, "online": False,
                   "desc": "Image dimensions/format/size",
                   "params": {"path": "str"}},
    "image_compress": {"fn": media.image_compress, "online": False,
                       "desc": "Shrink an image to a smaller JPEG",
                       "params": {"path": "str", "quality": "int?"}},
    "image_convert": {"fn": media.image_convert, "online": False,
                      "desc": "Convert an image to png/jpg/webp",
                      "params": {"path": "str", "format": "str"}},
    "images_to_pdf": {"fn": media.images_to_pdf, "online": False,
                      "desc": "Bundle images into one PDF",
                      "params": {"paths": "list"}},
    # ── reused backends ──
    "sysinfo": {"fn": reuse.sysinfo, "online": False,
                "desc": "This computer: OS, CPU, RAM, disk",
                "params": {"detail": "brief|full?"}},
    "screenshot": {"fn": reuse.screenshot, "online": False,
                   "desc": "Capture the screen to a file",
                   "params": {}},
    "files_list": {"fn": reuse.files_list, "online": False,
                   "desc": "List a folder",
                   "params": {"path": "str?"}},
    "files_find": {"fn": reuse.files_find, "online": False,
                   "desc": "Find files by name under a folder",
                   "params": {"name": "str", "path": "str?"}},
    "files_read": {"fn": reuse.files_read, "online": False,
                   "desc": "Read a text file (truncated for chat)",
                   "params": {"path": "str"}},
    "files_organize": {"fn": reuse.files_organize, "online": False,
                       "desc": "Tidy a folder: plan -> apply -> undo",
                       "params": {"folder": "str?", "step": "plan|apply|undo?", "token": "str?"}},
    "photo": {"fn": reuse.photo, "online": False,
              "desc": "Trigger a paired phone's camera",
              "params": {"device": "str?"}},
    "app_list": {"fn": reuse.app_list, "online": False,
                 "desc": "Installed apps, optional name filter",
                 "params": {"query": "str?"}},
}


def cap_list():
    return {"ok": True, "count": len(_CAPABILITIES),
            "capabilities": {name: {"description": c["desc"], "online": c["online"],
                                    "params": c["params"]}
                             for name, c in sorted(_CAPABILITIES.items())}}


def cap_run(name, params=None):
    c = _CAPABILITIES.get(str(name or "").strip().lower())
    if c is None:
        return {"ok": False, "code": "unknown_cap",
                "message": "Unknown capability “%s”. Say “what can you do” for the list." % name}
    try:
        r = c["fn"](dict(params or {}))
    except Exception as e:
        return {"ok": False, "code": "crashed", "cap": c,
                "message": "%s failed: %s: %s" % (name, type(e).__name__, e)}
    if not isinstance(r, dict) or "ok" not in r:
        return {"ok": False, "code": "crashed", "cap": name,
                "message": "%s returned garbage." % name}
    r = dict(r)
    r.setdefault("cap", name)
    if not r.get("ok") and "message" not in r:
        r["message"] = "Capability failed."
    if r.get("ok") and "markdown" not in r:
        r["markdown"] = str(r.get("data", "Done."))
    return r
