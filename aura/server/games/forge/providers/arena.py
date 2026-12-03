"""Arena AI provider adapter — the first Game Forge code-generation backend.

VERIFIED FROM OFFICIAL DOCS (platform.arena.ai, read 2026-11-01)
--------------------------------------------------------------
* Base URL, OpenAI-compatible:  https://api.arena.ai/v1
  (the docs' OpenCode section configures the provider as
   `@ai-sdk/openai-compatible` with `baseURL: https://api.arena.ai/v1`)
* Model id: `coding-router-preview` ("Arena Coding Router"), context 1,000,000,
  output 128,000, text+image in, tool calls on, no reasoning variants.
* Auth: standard bearer token — `Authorization: Bearer <arena-key>`
  (Claude Code uses `ANTHROPIC_AUTH_TOKEN` against the same host; Claude
  Desktop's gateway config explicitly requires the Bearer scheme).
* Keys are created at https://platform.arena.ai/dashboard/keys and are shown
  once. Free-router keys are restricted to the Claude Code app — Cowork,
  print mode and the Agent SDK answer 403 `organization_client_restricted`,
  so a plain HTTP integration needs a key whose workspace has API access.
* NOT VERIFIED anywhere public: per-token pricing, rate limits, and whether
  generated output may be redistributed. This adapter therefore never claims
  any of those; it surfaces the provider's own error text and lets the user
  confirm in their dashboard. See docs/GAME_FORGE.md § "Arena investigation".

Everything Arena-specific lives in this file: URL, headers, payload shape,
response parsing, model name. Swap the adapter and nothing above changes.
"""

import json
import os
import time
import urllib.error
import urllib.request

from .base import GameGenerationProvider, result

BASE_URL = "https://api.arena.ai/v1"
DEFAULT_MODEL = "coding-router-preview"
KEY_ENV = "ARENA_API_KEY"
VAULT_NAME = "arena"
TIMEOUT = 600          # long: a whole project comes back in one response


def load_key():
    """Vault first (DPAPI / OS-secure), env var for development only."""
    try:
        from persistence.vault import credential_vault
        key = credential_vault.get_key(VAULT_NAME)
        if key:
            return key, "vault"
    except Exception:
        pass
    key = (os.environ.get(KEY_ENV) or "").strip()
    if key:
        return key, "env"
    return "", ""


def save_key(key):
    """Store in the OS credential vault. Never in a file we write ourselves."""
    key = (key or "").strip()
    if not key:
        return {"ok": False, "message": "Empty key."}
    if len(key) < 12:
        return {"ok": False, "message": "That does not look like an Arena key."}
    try:
        from persistence.vault import credential_vault
        credential_vault.set_key(VAULT_NAME, key)
        return {"ok": True, "message": "Arena key saved to the secure vault."}
    except Exception as e:
        return {"ok": False, "message": "Vault unavailable: %s" % e}


def _post(path, payload, key, timeout=TIMEOUT):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL + path, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + key,
                 "User-Agent": "NOVA-GameForge/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _get(path, key, timeout=20):
    req = urllib.request.Request(
        BASE_URL + path, method="GET",
        headers={"Authorization": "Bearer " + key,
                 "User-Agent": "NOVA-GameForge/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _http_error(e):
    """Turn an HTTPError into (message, retryable) without leaking the key."""
    code = getattr(e, "code", 0)
    detail = ""
    try:
        raw = e.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(raw)
            detail = (parsed.get("error") or {}).get("message") if isinstance(
                parsed.get("error"), dict) else parsed.get("error") or raw
        except Exception:
            detail = raw
    except Exception:
        pass
    detail = " ".join(str(detail or "").split())[:400]
    hint = ""
    if code == 401:
        hint = (" — the Arena key was rejected. Check the key on the Keys page; "
                "free-router keys only work inside Claude Code, so a plain HTTP "
                "integration needs a key with API access.")
    elif code == 403:
        hint = (" — this key is restricted (the docs mention "
                "`organization_client_restricted` for keys without API access).")
    elif code == 429:
        hint = " — rate limited. Wait and retry."
    elif code >= 500:
        hint = " — provider-side failure; retry usually works."
    return ("Arena %s%s%s" % (code, hint, (": " + detail) if detail else "")).strip(), \
        code in (408, 409, 425, 429, 500, 502, 503, 504)


class ArenaProvider(GameGenerationProvider):
    id = "arena"
    label = "Arena AI (coding router)"
    kind = "remote"
    default_model = DEFAULT_MODEL

    def __init__(self, model=""):
        self.model = (model or DEFAULT_MODEL).strip()
        self._last_usage = {}

    # ── availability ────────────────────────────────────────────────────
    def check_availability(self):
        key, source = load_key()
        if not key:
            return {"available": False, "needs_key": True,
                    "reason": "No Arena key yet. Add one in Forge → Providers "
                              "(stored in the OS credential vault) or set "
                              "ARENA_API_KEY for development."}
        return {"available": True, "needs_key": False,
                "reason": "Key present (%s). Not yet verified with a live call "
                          "— press Test." % source,
                "keySource": source, "model": self.model}

    def get_capabilities(self):
        return {"streaming": False, "max_bytes": 200 * 1024,
                "models": [self.model],
                "notes": "OpenAI-compatible chat completions. 1M context, "
                         "128k output. Images in, text out. Streaming is left "
                         "off until it is verified end-to-end.",
                "docs": "https://platform.arena.ai/docs/opencode"}

    def test_connection(self):
        key, _ = load_key()
        if not key:
            return {"ok": False, "code": "needs_key",
                    "message": "No Arena key configured."}
        t0 = time.time()
        try:
            data = _get("/models", key, timeout=25)
            ids = [m.get("id") for m in (data.get("data") or []) if m.get("id")]
            return {"ok": True, "provider": self.id, "ms": int((time.time() - t0) * 1000),
                    "models": ids[:40],
                    "message": "Arena reachable — %d model(s) listed." % len(ids)}
        except urllib.error.HTTPError as e:
            msg, retryable = _http_error(e)
            return {"ok": False, "provider": self.id, "message": msg,
                    "retryable": retryable, "ms": int((time.time() - t0) * 1000)}
        except Exception as e:
            return {"ok": False, "provider": self.id,
                    "message": "Arena unreachable: %s" % e,
                    "retryable": True, "ms": int((time.time() - t0) * 1000)}

    # ── generation ──────────────────────────────────────────────────────
    def _chat(self, system, prompt):
        key, _ = load_key()
        if not key:
            return result(False, provider=self.id, model=self.model,
                          error="No Arena key configured.", retryable=False)
        t0 = time.time()
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": prompt}],
            "temperature": 0.4,
            "stream": False,
        }
        try:
            data = _post("/chat/completions", payload, key)
        except urllib.error.HTTPError as e:
            msg, retryable = _http_error(e)
            return result(False, provider=self.id, model=self.model,
                          ms=int((time.time() - t0) * 1000), error=msg,
                          retryable=retryable)
        except Exception as e:
            return result(False, provider=self.id, model=self.model,
                          ms=int((time.time() - t0) * 1000),
                          error="Arena request failed: %s" % e, retryable=True)
        text, model_used, usage = self._extract(data)
        if not text:
            return result(False, provider=self.id, model=self.model,
                          ms=int((time.time() - t0) * 1000), usage=usage,
                          error="Arena returned an empty completion.",
                          retryable=True)
        return result(True, text=text, provider=self.id,
                      model=model_used or self.model,
                      ms=int((time.time() - t0) * 1000), usage=usage)

    @staticmethod
    def _extract(data):
        """OpenAI-compatible completion → (text, model, usage)."""
        if not isinstance(data, dict):
            return "", "", {}
        usage = data.get("usage") or {}
        model = data.get("model") or ""
        choices = data.get("choices") or []
        if not choices:
            return "", model, usage
        msg = (choices[0] or {}).get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):        # content-parts form
            content = "".join(p.get("text", "") for p in content
                              if isinstance(p, dict))
        return (content or "").strip(), model, usage

    def normalize_response(self, raw):
        return result(bool(raw), text=raw if isinstance(raw, str) else "",
                      provider=self.id, model=self.model)

    def generate_project(self, spec, prompt, cancel=None):
        from ..prompts import SYSTEM
        return self._chat(SYSTEM, prompt)

    def modify_project(self, spec, files, change_request, prompt, cancel=None):
        from ..prompts import SYSTEM
        return self._chat(SYSTEM, prompt)

    def repair_project(self, spec, files, errors, prompt, cancel=None):
        from ..prompts import SYSTEM
        return self._chat(SYSTEM, prompt)

    def estimate_usage(self, spec):
        base = super().estimate_usage(spec)
        base["note"] = ("Estimate only. Arena's public docs do not state "
                        "per-token pricing or rate limits; check the dashboard.")
        base["provider"] = self.id
        return base
