"""Bundled reference provider — the ECHO demonstration project.

This exists so the *whole* pipeline (spec → prompt → provider → files →
safety → build → test → version → export) can be exercised with no API key and
no network. It is not a generator: it returns one hand-written project whose
bytes live in `../demo_echo/`. Forge labels it `bundled`, never as AI output.
"""

import os
import time

from .base import GameGenerationProvider, result

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO_DIR = os.path.join(HERE, "demo_echo")


def read_tree(root=None):
    root = root or DEMO_DIR
    out = {}
    for base, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            with open(path, "r", encoding="utf-8") as f:
                out[rel] = f.read()
    return out


class DemoProvider(GameGenerationProvider):
    id = "demo"
    label = "ECHO reference project (bundled)"
    kind = "bundled"
    default_model = "bundled"

    def check_availability(self):
        ok = os.path.isdir(DEMO_DIR)
        return {"available": ok, "needs_key": False,
                "reason": ("Bundled ECHO project available — proves the "
                           "pipeline offline." if ok else "demo_echo missing.")}

    def get_capabilities(self):
        return {"streaming": False, "max_bytes": 512 * 1024, "models": ["bundled"],
                "notes": "Reference project only. Use it to test Forge end to "
                         "end without spending provider tokens."}

    def generate_project(self, spec, prompt, cancel=None):
        t0 = time.time()
        try:
            files = read_tree()
        except Exception as e:
            return result(False, provider=self.id, model=self.default_model,
                          error="Demo project unreadable: %s" % e)
        text = "\n\n".join("```%s\n%s\n```" % (name, body)
                           for name, body in sorted(files.items()))
        return result(True, text="# ECHO\n\n" + text, provider=self.id,
                      model=self.default_model, ms=int((time.time() - t0) * 1000),
                      usage={"note": "bundled files, no tokens"})

    def modify_project(self, spec, files, change_request, prompt, cancel=None):
        return result(False, provider=self.id, model=self.default_model,
                      error="The bundled reference project is read-only — "
                            "connect a generation provider to modify it.")

    def repair_project(self, spec, files, errors, prompt, cancel=None):
        return self.generate_project(spec, prompt, cancel)
