"""Provider registry + selection.

Selection order for `auto`:
  1. Arena (if a key is configured)   — best code output, costs tokens
  2. Local Ollama (if running)        — free, smaller builds
  3. nothing → honest error telling the user how to connect a provider

`demo` (bundled ECHO) is only used when explicitly requested, so normal runs
can never mistake a reference project for generated work.
"""

from .arena import ArenaProvider, load_key, save_key
from .demo import DemoProvider
from .ollama import OllamaProvider

_CLASSES = {
    ArenaProvider.id: ArenaProvider,
    OllamaProvider.id: OllamaProvider,
    DemoProvider.id: DemoProvider,
}

ORDER_AUTO = ("arena", "ollama")


def get(provider_id="", model=""):
    """Instantiate a provider. Unknown ids fall back to `auto` resolution."""
    pid = (provider_id or "auto").strip().lower()
    if pid in _CLASSES:
        return _CLASSES[pid](model) if pid == ArenaProvider.id else _CLASSES[pid]()
    return None


def status_all():
    """Everything the UI needs to render the provider panel (no secrets)."""
    out = []
    for pid in ("arena", "ollama", "demo"):
        inst = _CLASSES[pid]()
        info = inst.check_availability()
        out.append({
            "id": pid, "label": inst.label, "kind": inst.kind,
            "model": getattr(inst, "default_model", ""),
            "available": bool(info.get("available")),
            "needsKey": bool(info.get("needs_key")),
            "reason": info.get("reason", ""),
            "capabilities": inst.get_capabilities(),
        })
    return {"ok": True, "providers": out,
            "hasKey": bool(load_key()[0]),
            "default": (resolve_auto().id if resolve_auto() else "")}


def resolve_auto(model=""):
    """First *usable* provider for an automatic run. Raises nothing."""
    for pid in ORDER_AUTO:
        inst = _CLASSES[pid](model) if pid == ArenaProvider.id else _CLASSES[pid]()
        if inst.check_availability().get("available"):
            return inst
    return None


def chain(provider_id="auto", model=""):
    """Ordered attempt list. Explicit ids still get a fallback behind them."""
    pid = (provider_id or "auto").strip().lower()
    out = []
    if pid in _CLASSES and pid != "demo":
        out.append(_CLASSES[pid](model) if pid == "arena" else _CLASSES[pid]())
        rest = [p for p in ORDER_AUTO if p != pid]
    elif pid == "demo":
        out.append(_CLASSES["demo"]())
        rest = []
    else:
        first = resolve_auto(model)
        out = [first] if first else []
        rest = [p for p in ORDER_AUTO if first is None or p != first.id]
    for name in rest:
        inst = _CLASSES[name](model) if name == "arena" else _CLASSES[name]()
        if inst.check_availability().get("available"):
            out.append(inst)
    return out


__all__ = ["get", "status_all", "resolve_auto", "chain", "load_key", "save_key",
           "ArenaProvider", "OllamaProvider", "DemoProvider"]
