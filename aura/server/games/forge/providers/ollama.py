"""Local Ollama adapter — the offline fallback provider.

Reuses `server.ollama_proxy` (the same plumbing `/gamegen` and the chat ladder
already use) so the Forge works on a machine with no cloud key, at lower
quality. It is honest about that: capabilities and availability both report
which local model answered, and the pipeline still validates everything.
"""

import time

from .base import GameGenerationProvider, result


class OllamaProvider(GameGenerationProvider):
    id = "ollama"
    label = "Local Ollama"
    kind = "local"
    default_model = ""

    def _status(self):
        try:
            from server import ollama_proxy
            return ollama_proxy.status(timeout=4, with_capabilities=False)
        except Exception as e:
            return {"running": False, "message": str(e)}

    def _pick_model(self, model=""):
        if model:
            return model
        try:
            from server import ollama_proxy
            return ollama_proxy.resolve_model("") or ""
        except Exception:
            return ""

    def check_availability(self):
        st = self._status()
        if not st.get("running"):
            return {"available": False, "needs_key": False,
                    "reason": "Local Ollama is not running. Start it, or add an "
                              "Arena key for stronger builds."}
        models = st.get("names") or []
        if not models:
            return {"available": False, "needs_key": False,
                    "reason": "Ollama is running but has no models pulled."}
        return {"available": True, "needs_key": False, "model": models[0],
                "reason": "Local models: " + ", ".join(models[:4])}

    def get_capabilities(self):
        st = self._status()
        return {"streaming": False, "max_bytes": 200 * 1024,
                "models": list(st.get("names") or [])[:8],
                "notes": "Offline builds are smaller and simpler than cloud "
                         "ones; Forge reports the real quality, never a guess."}

    def test_connection(self):
        st = self._status()
        return {"ok": bool(st.get("running")), "provider": self.id,
                "models": list(st.get("names") or [])[:8],
                "message": ("Ollama reachable." if st.get("running")
                            else st.get("message") or "Ollama not running.")}

    def _generate(self, prompt, model=""):
        t0 = time.time()
        try:
            from server import ollama_proxy
            r = ollama_proxy.generate(model=self._pick_model(model), prompt=prompt)
        except Exception as e:
            return result(False, provider=self.id, error="Ollama request failed: %s" % e,
                          ms=int((time.time() - t0) * 1000), retryable=True)
        if not r.get("ok"):
            return result(False, provider=self.id,
                          error=r.get("message", "Ollama request failed."),
                          ms=int((time.time() - t0) * 1000), retryable=True)
        return result(True, text=r.get("text", ""), provider=self.id,
                      model=r.get("model", ""), ms=int((time.time() - t0) * 1000))

    def generate_project(self, spec, prompt, cancel=None):
        return self._generate(prompt, spec.get("model", ""))

    def modify_project(self, spec, files, change_request, prompt, cancel=None):
        return self._generate(prompt)

    def repair_project(self, spec, files, errors, prompt, cancel=None):
        return self._generate(prompt)
