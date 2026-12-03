"""
AURA :: OSINT source registry loader.
=====================================
Reads server/osint/sources.json, validates every entry, and merges runtime
state: DB config overrides (osint.sources) < source-state table (kill switch).

Precedence (highest wins): osint_source_state.enabled (kill switch)
> DB config osint.sources.{id} > sources.json file.

Adding a source = appending one JSON entry. This module never imports
adapters — it is config only.
"""

import json
import os
import re

_ID_RE = re.compile(r"^[a-z0-9_]{1,32}$")
_KINDS = {"api", "direct_fetch", "technique", "local"}
_CONTACTS = {"none", "light", "active"}
_CLASSES = {"self_audit", "entity_infra", "claim_verify"}
_AUTHS = {"none", "api_key", "token"}

REQUIRED = ("id", "name", "classes", "kind", "contact", "auth",
            "rate_limit", "concurrency", "cost_per_call",
            "ttl_cache_days", "allowed_targets", "legal_notes")

_DEFAULTS = {
    "endpoint": None, "vault_key": None, "auth_style": "header",
    "auth_param": None, "method": "GET", "body_kind": "json",
    "body_template": None, "free_tier": "", "quota_per_day": None,
    "timeout_s": 12, "max_bytes": 1048576, "tos_gate": False,
    "enabled": True, "authoritative": False,
}

_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources.json")
_CACHE = None


class RegistryError(Exception):
    pass


def _validate(entry, idx):
    where = "entry #%d (%s)" % (idx, entry.get("id", "?"))
    for field in REQUIRED:
        if field not in entry:
            raise RegistryError("osint registry: %s missing required field '%s'"
                                % (where, field))
    if not _ID_RE.match(str(entry["id"])):
        raise RegistryError("osint registry: %s has a bad id" % where)
    if entry["kind"] not in _KINDS:
        raise RegistryError("osint registry: %s unknown kind '%s'" % (where, entry["kind"]))
    if entry["contact"] not in _CONTACTS:
        raise RegistryError("osint registry: %s unknown contact '%s'" % (where, entry["contact"]))
    if entry["auth"] not in _AUTHS:
        raise RegistryError("osint registry: %s unknown auth '%s'" % (where, entry["auth"]))
    if not entry["classes"] or any(c not in _CLASSES for c in entry["classes"]):
        raise RegistryError("osint registry: %s has bad classes %r" % (where, entry["classes"]))
    if not entry["allowed_targets"]:
        raise RegistryError("osint registry: %s has empty allowed_targets" % where)
    if entry["kind"] == "api" and not entry.get("endpoint"):
        raise RegistryError("osint registry: %s kind=api needs an endpoint" % where)
    if entry["auth"] != "none" and not entry.get("vault_key"):
        raise RegistryError("osint registry: %s auth!=none needs a vault_key" % where)
    try:
        float(entry["cost_per_call"])
        int(entry["concurrency"])
        int(entry["ttl_cache_days"])
    except (TypeError, ValueError):
        raise RegistryError("osint registry: %s has non-numeric cost/concurrency/ttl" % where)


def load(path=None):
    """Load + validate the registry file. Returns {id: entry}. Cached."""
    global _CACHE
    if _CACHE is not None and path is None:
        return _CACHE
    with open(path or _FILE, "r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, list) or not raw:
        raise RegistryError("osint registry: top level must be a non-empty list")
    out = {}
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise RegistryError("osint registry: entry #%d is not an object" % i)
        _validate(entry, i)
        merged = dict(_DEFAULTS)
        merged.update(entry)
        if merged["id"] in out:
            raise RegistryError("osint registry: duplicate id '%s'" % merged["id"])
        out[merged["id"]] = merged
    if path is None:
        _CACHE = out
    return out


def reload():
    """Drop the cache (tests + registry edits without restart)."""
    global _CACHE
    _CACHE = None
    return load()


def all():  # noqa: A001 — matches the D5 pseudocode name
    return load()


def get(source_id):
    return load().get(source_id)


def live_entries():
    """Registry entries merged with DB config overrides + source-state table.

    Returns a list of dicts with live keys: enabled, breaker, breaker_until,
    quota_used, quota_day, has_credential (bool — never the secret).
    Never raises: on DB trouble every source reports enabled=True (fail-open
    for reads; the kill switch only ever restricts, it can never brick runs
    into failing — a missing row means 'no one disabled it').
    """
    entries = load()
    overrides = {}
    try:
        from persistence.repositories import config_repo
        overrides = config_repo.get("osint.sources", {}) or {}
    except Exception:
        overrides = {}
    states = {}
    try:
        from persistence.repositories import osint_repo
        states = {s["source_id"]: s for s in osint_repo.list_source_states()}
    except Exception:
        states = {}
    live = []
    for sid, entry in entries.items():
        e = dict(entry)
        ov = overrides.get(sid) or {}
        if isinstance(ov, dict) and isinstance(ov.get("enabled"), bool):
            e["enabled"] = ov["enabled"]
        st = states.get(sid) or {}
        if "enabled" in st:
            e["enabled"] = bool(st["enabled"])
        e["breaker"] = st.get("breaker", "closed")
        e["breaker_until"] = st.get("breaker_until", 0)
        e["quota_used"] = st.get("quota_used", 0)
        e["quota_day"] = st.get("quota_day", "")
        e["has_credential"] = False
        if e["auth"] != "none" and e.get("vault_key"):
            try:
                from persistence import vault as _vault_mod
                key = _vault_mod.credential_vault.get_key(e["vault_key"])
                e["has_credential"] = bool(key)
            except Exception:
                e["has_credential"] = False
        live.append(e)
    return live
