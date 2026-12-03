"""AURA capabilities — deterministic tools behind the NL router.

Every capability returns {ok, markdown, data?} or {ok: False, code,
message}. Formatting lives with the tool (markdown), so chat, voice
and future UIs share one execution path. See registry.py.
"""
