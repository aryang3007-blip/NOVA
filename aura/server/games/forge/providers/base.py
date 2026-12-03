"""NOVA Game Forge — provider interface (provider-neutral).

Nothing above this layer knows what Arena calls its URL, its model, or its
request format. A provider answers six questions and one generate call; the
pipeline owns specs, validation, versions and exports.
"""


class ProviderResult(dict):
    """Normalized provider answer.

    Convention: {"ok": bool, "text": str, "provider": str, "model": str,
                 "ms": int, "usage": {...}, "error": str|None,
                 "retryable": bool}
    """


def result(ok, text="", provider="", model="", ms=0, usage=None, error=None,
           retryable=False):
    return ProviderResult(ok=bool(ok), text=text or "", provider=provider,
                          model=model, ms=int(ms or 0), usage=usage or {},
                          error=error, retryable=bool(retryable))


class GameGenerationProvider:
    """Base class. Subclasses implement everything below."""

    id = "base"
    label = "Base"
    kind = "remote"          # remote | local | bundled
    default_model = ""

    # ── capability questions ────────────────────────────────────────────
    def check_availability(self):
        """{available, needs_key, reason} — never raises, never leaks a key."""
        raise NotImplementedError

    def get_capabilities(self):
        """{streaming, max_bytes, models, notes} — what this provider can do."""
        return {"streaming": False, "max_bytes": 200 * 1024,
                "models": [self.default_model] if self.default_model else [],
                "notes": ""}

    # ── work ────────────────────────────────────────────────────────────
    def generate_project(self, spec, prompt, cancel=None):
        raise NotImplementedError

    def modify_project(self, spec, files, change_request, prompt, cancel=None):
        raise NotImplementedError

    def repair_project(self, spec, files, errors, prompt, cancel=None):
        raise NotImplementedError

    def test_connection(self):
        """Cheap authenticated call that proves the key works."""
        return self.check_availability()

    # ── bookkeeping ─────────────────────────────────────────────────────
    def cancel_generation(self, job_id=None):
        return {"ok": True, "note": "cancellation is best-effort between calls"}

    def estimate_usage(self, spec):
        """Rough token estimate so the UI can say what a build may cost."""
        words = len((spec.get("hook", "") + " " + spec.get("core_loop", "")).split())
        return {"prompt_tokens_est": 900 + words * 2,
                "output_tokens_est": 6000,
                "note": "estimate only — real usage comes back from the provider"}

    def normalize_response(self, raw):
        return result(bool(raw), text=raw if isinstance(raw, str) else "")
