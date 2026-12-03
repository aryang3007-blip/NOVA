"""NOVA Game Forge — action surface for the UI, the voice router and tests.

Every handler returns a JSON-able dict with `ok`. Long work returns a job id
immediately (see pipeline); the UI polls `forge_job`.

Nothing here returns a credential. `forge_providers` says whether a key exists
and where it came from, never the key itself.
"""

import os

from . import build as build_mod
from . import files as files_mod
from . import pipeline, projects, prompts, spec as spec_mod
from . import providers as registry
from .providers import arena


def _ok(**kw):
    out = {"ok": True}
    out.update(kw)
    return out


def _fail(message, code=""):
    out = {"ok": False, "message": message}
    if code:
        out["code"] = code
    return out


def dispatch(action, params=None):
    p = params if isinstance(params, dict) else {}
    fn = _HANDLERS.get(action)
    if not fn:
        return _fail("Unknown forge action '%s'." % action)
    try:
        return fn(p)
    except Exception as e:                                      # noqa: BLE001
        return _fail("Forge error: %s" % e)


# ── discovery / providers ────────────────────────────────────────────────
def _capabilities(p):
    providers = registry.status_all()
    return _ok(
        providers=providers["providers"], default=providers["default"],
        hasKey=providers["hasKey"],
        statuses=[{"id": s, "label": build_mod.STATUS_LABEL[s]}
                  for s in build_mod.STATUS],
        scopeClasses=list(spec_mod.SCOPE_ORDER),
        maxFiles=files_mod.MAX_FILES, maxBytes=files_mod.MAX_TOTAL,
        projects=[projects.public_meta({"id": m["id"], "title": m["title"],
                                        "status": m["status"],
                                        "provider": m["provider"],
                                        "updated": m["updated"],
                                        "versions": m["versions"],
                                        "currentVersion": m["currentVersion"],
                                        "spec": m["spec"],
                                        "model": m["model"], "created": m["created"],
                                        "log": m.get("log") or [],
                                        "usage": m.get("usage") or {},
                                        "exports": m.get("exports") or []})
                  for m in projects.list_all()[:30]],
        docs="/docs/GAME_FORGE.md",
    )


def _set_key(p):
    res = registry.__dict__  # noqa: F841  (keep import shape explicit)
    out = arena.save_key(p.get("key"))
    if not out.get("ok"):
        return out
    return _ok(message=out.get("message"), provider="arena",
               status=registry.status_all()["providers"])


def _clear_key(p):
    try:
        from persistence.vault import credential_vault
        credential_vault.delete_key(arena.VAULT_NAME)
        return _ok(message="Arena key removed from the vault.")
    except Exception as e:                                      # noqa: BLE001
        return _fail("Vault unavailable: %s" % e)


def _test_provider(p):
    pid = (p.get("provider") or "arena").strip().lower()
    inst = registry.get(pid)
    if inst is None:
        return _fail("Unknown provider '%s'." % pid)
    return inst.test_connection()


# ── spec ─────────────────────────────────────────────────────────────────
def _spec(p):
    raw = " ".join(str(p.get("idea") or "").split())[:1500]
    if not raw:
        return _fail("Describe the game first.")
    spec = spec_mod.from_idea(raw)
    q = spec_mod.completeness(spec)
    return _ok(spec=spec, blueprint=spec_mod.blueprint_markdown(spec),
               essential=q["essential"], scopeClass=spec["scope_class"],
               sliceNote=spec["slice_note"],
               estimate=(registry.resolve_auto().estimate_usage(spec)
                         if registry.resolve_auto() else
                         {"note": "no provider connected — connect Arena or "
                                  "start Ollama to build"}))


# ── build ────────────────────────────────────────────────────────────────
def _create(p):
    idea = " ".join(str(p.get("idea") or "").split())[:1500]
    if not idea:
        return _fail("Describe the game first.")
    job = pipeline.start_create(idea, p.get("provider") or "auto",
                                p.get("model") or "", p.get("title") or "")
    return _ok(jobId=job["id"], projectId=job["projectId"] or None,
               message="Build started.")


def _demo(p):
    job = pipeline.start_demo()
    return _ok(jobId=job["id"], message="ECHO reference build started.")


def _modify(p):
    pid = p.get("id")
    if not projects.valid_id(pid or ""):
        return _fail("Not a project id.")
    change = " ".join(str(p.get("request") or "").split())[:400]
    if not change:
        return _fail("Say what to change.")
    job = pipeline.start_modify(pid, change)
    return _ok(jobId=job["id"], projectId=pid)


def _job(p):
    job = pipeline.get_job(p.get("jobId"))
    if not job:
        return _fail("No such job.")
    if job.get("projectId"):
        meta = projects.load_meta(job["projectId"])
        if meta:
            job["project"] = projects.public_meta(meta)
    return _ok(job=job)


def _cancel(p):
    return pipeline.cancel_job(p.get("jobId"))


# ── read ─────────────────────────────────────────────────────────────────
def _list(p):
    return _ok(projects=projects.list_all())


def _get(p):
    meta = projects.load_meta(p.get("id"))
    if not meta:
        return _fail("No such project.")
    pub = projects.public_meta(meta)
    version = p.get("version") or meta.get("currentVersion")
    pub["files"] = sorted(projects.list_files(p.get("id"), version))
    pub["blueprint"] = spec_mod.blueprint_markdown(meta.get("spec") or {})
    pub["prompt"] = prompts.build_prompt(spec_mod.normalise(meta.get("spec") or {}))
    latest = (meta.get("versions") or [{}])[-1]
    pub["report"] = latest.get("report") or {}
    return _ok(project=pub)


def _file(p):
    pid, path = p.get("id"), p.get("path")
    text = projects.read_file(pid, path, p.get("version"))
    if text is None:
        return _fail("No such file.")
    return _ok(path=path, text=text,
               bytes=len(text.encode("utf-8")),
               version=p.get("version") or "current")


def _checkpoint(p):
    pid = p.get("id")
    if not projects.valid_id(pid or ""):
        return _fail("Not a project id.")
    out = projects.checkpoint(pid, p.get("label") or "")
    if out.get("ok"):
        out["project"] = projects.public_meta(projects.load_meta(pid))
    return out


def _undo(p):
    pid = p.get("id")
    if not projects.valid_id(pid or ""):
        return _fail("Not a project id.")
    meta = projects.load_meta(pid)
    if not meta:
        return _fail("No such project.")
    versions = meta.get("versions") or []
    target = p.get("version")
    if not target:
        if len(versions) < 2:
            return _fail("Only one version exists — nothing to undo.")
        target = versions[-2]["n"]
    out = projects.restore(pid, int(target))
    if out.get("ok"):
        out["project"] = projects.public_meta(projects.load_meta(pid))
    return out


def _export(p):
    pid = p.get("id")
    if not projects.valid_id(pid or ""):
        return _fail("Not a project id.")
    out = projects.export_zip(pid, p.get("version"))
    if not out.get("ok"):
        return out
    out["download"] = "/forge/export/%s.zip?version=%d" % (pid, out["version"])
    out["project"] = projects.public_meta(projects.load_meta(pid))
    out["message"] = "Exported %s (%d KB)." % (out["name"], out["bytes"] // 1024)
    return out


def _delete(p):
    return projects.delete(p.get("id"))


def _validate(p):
    """Inspect an arbitrary file map without building a project (tests/UI)."""
    files = p.get("files") if isinstance(p.get("files"), dict) else {}
    return _ok(report=files_mod.inspect(files),
               build=build_mod.build_and_test(files))


_HANDLERS = {
    "forge_capabilities": _capabilities,
    "forge_set_key": _set_key,
    "forge_clear_key": _clear_key,
    "forge_test_provider": _test_provider,
    "forge_spec": _spec,
    "forge_create": _create,
    "forge_demo": _demo,
    "forge_modify": _modify,
    "forge_job": _job,
    "forge_cancel": _cancel,
    "forge_list": _list,
    "forge_get": _get,
    "forge_file": _file,
    "forge_checkpoint": _checkpoint,
    "forge_undo": _undo,
    "forge_export": _export,
    "forge_delete": _delete,
    "forge_validate": _validate,
}

ACTIONS = tuple(_HANDLERS)


def export_zip_path(pid, version=None):
    """Used by the download route — returns (path, filename) or (None, '')."""
    if not projects.valid_id(pid or ""):
        return None, ""
    out = projects.export_zip(pid, version)
    if not out.get("ok"):
        return None, ""
    return out["path"], os.path.basename(out["path"])
