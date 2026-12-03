#!/usr/bin/env python3
"""
AURA :: Game Studio AI-generation tests.
========================================
Ollama output extraction (fenced/raw), self-containment enforcement
(no external URLs), size caps, and honest failures — all with the
OLLAMA_FN stub so no model is needed.

    python3 tests/test-games-generate.py
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="aura-games-gen-")
os.environ["AURA_DATA_DIR"] = _TMP
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from server.games import store, studio  # noqa: E402

P = F = 0


def ok(name, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print("  \x1b[32m✓\x1b[0m " + name)
    else:
        F += 1
        print("  \x1b[31m✗\x1b[0m " + name + ("  \x1b[90m%s\x1b[0m" % detail if detail else ""))


def sec(t):
    print("\n\x1b[36m▸ %s\x1b[0m" % t)


GOOD = """Here is your game:
```html
<!DOCTYPE html>
<html><head><title>Bounce</title></head>
<body><h1>Bounce</h1><script>var x = 1;</script></body></html>
```
Enjoy!"""

sec("HAPPY PATH (stubbed model)")
studio.OLLAMA_FN = lambda prompt: GOOD
r = studio.generate("a bouncing ball game")
ok("ok + template custom-ai",
   r.get("ok") and r["game"]["template"] == "custom-ai", str(r)[:120])
ok("title from <title>",
   r["game"]["title"] == "Bounce", r["game"]["title"])
ok("urls attached",
   r["game"]["playUrl"].endswith(r["game"]["id"])
   and r["game"]["previewUrl"].endswith(r["game"]["id"]))
ok("actually saved",
   store.load_html(r["game"]["id"]) is not None
   and "<h1>Bounce</h1>" in store.load_html(r["game"]["id"]))
ok("prompt kept in meta (first 300)",
   studio.list_games()["games"][0]["params"]["prompt"] == "a bouncing ball game")
seen = {}
studio.OLLAMA_FN = lambda prompt: seen.setdefault("p", prompt) or GOOD
studio.generate("snake but fast")
ok("prompt carries rules + idea",
   "NO external URLs" in seen["p"] and "snake but fast" in seen["p"],
   seen["p"][:80])

sec("EXTRACTION VARIANTS")
studio.OLLAMA_FN = lambda p: "<!DOCTYPE html><html><head><title>R</title></head><body><script>1</script></body></html>"
ok("raw html (no fence) accepted",
   studio.generate("raw")["ok"] is True)
studio.OLLAMA_FN = lambda p: "```\n<!DOCTYPE html><html><script>2</script></body></html>\n```"
ok("bare fence accepted",
   studio.generate("bare")["ok"] is True)
studio.OLLAMA_FN = lambda p: "```\njust a poem\n```"
ok("non-html fence rejected",
   studio.generate("poem")["code"] == "bad_output")

sec("SELF-CONTAINMENT")
studio.OLLAMA_FN = lambda p: GOOD.replace("</script>", "</script><script src=\"https://evil/x.js\"></script>")
ok("external script rejected",
   studio.generate("evil")["code"] == "external_urls")
studio.OLLAMA_FN = lambda p: GOOD.replace("<h1>", "<link href='http://x/y.css'><h1>")
ok("external css rejected",
   studio.generate("evil")["code"] == "external_urls")

sec("HONEST FAILURES")
studio.OLLAMA_FN = lambda p: "I am a teapot, not a game."
ok("garbage → bad_output",
   studio.generate("x")["code"] == "bad_output")
studio.OLLAMA_FN = lambda p: "<!DOCTYPE html><html>" + "z" * (300 * 1024)
ok("oversize → too_big",
   studio.generate("x")["code"] == "too_big")
ok("empty prompt → empty_prompt",
   studio.generate("   ")["code"] == "empty_prompt")


def _boom(prompt):
    raise RuntimeError("ollama down")


studio.OLLAMA_FN = _boom
ok("stub exception → ollama_failed",
   studio.generate("x")["code"] == "ollama_failed")
studio.OLLAMA_FN = None

print("\n\x1b[36mPASS %d\x1b[0m \x1b[31mFAIL %d\x1b[0m" % (P, F))
sys.exit(1 if F else 0)
