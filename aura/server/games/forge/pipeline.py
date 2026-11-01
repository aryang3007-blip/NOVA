"""NOVA Game Forge — pipeline orchestration (Phases 1-7).

One job = one background thread so a five-minute build never blocks the HTTP
handler, the voice loop, or the UI. Every stage is appended to `steps`, which
is exactly what the Build Progress panel renders and what the spoken summary
reads from.

Hard rules encoded here:
  * a status never improves without evidence (`build.build_and_test`)
  * repairs are capped (MAX_REPAIRS) and each one is a *smallest correction*
  * provider fallback is automatic, in order, and reported honestly
  * nothing is written to disk before files.inspect() passes
"""

import threading
import time

from . import build as build_mod
from . import files as files_mod
from . import projects, prompts, spec as spec_mod
from .providers import chain as provider_chain

MAX_REPAIRS = 2
MAX_FILE_REPAIRS = 1

_JOBS = {}
_LOCK = threading.Lock()


# ── jobs ─────────────────────────────────────────────────────────────────
def _job(kind, project_id=""):
    jid = "j" + projects.new_id()
    job = {"id": jid, "kind": kind, "projectId": project_id,
           "status": "running", "stage": "starting", "steps": [],
           "started": int(time.time()), "finished": None, "error": "",
           "cancel": False, "provider": "", "model": ""}
    with _LOCK:
        _JOBS[jid] = job
        if len(_JOBS) > 40:                      # keep memory bounded
            for old in list(_JOBS)[:-40]:
                _JOBS.pop(old, None)
    return job


def _step(job, stage, text, kind="info", extra=None):
    job["stage"] = stage
    entry = {"t": int(time.time()), "stage": stage, "kind": kind,
             "text": str(text)[:400]}
    if extra:
        entry["extra"] = extra
    job["steps"].append(entry)
    if job.get("projectId"):
        projects.add_log(job["projectId"], text, kind)
    return entry


def get_job(jid):
    with _LOCK:
        job = _JOBS.get(jid)
        return dict(job) if job else None


def cancel_job(jid):
    with _LOCK:
        job = _JOBS.get(jid)
        if not job:
            return {"ok": False, "message": "No such job."}
        job["cancel"] = True
        return {"ok": True, "id": jid}


def _cancelled(job):
    return bool(job.get("cancel"))


def _finish(job, status, error=""):
    job["status"] = status
    job["error"] = error
    job["finished"] = int(time.time())


# ── shared generation step ───────────────────────────────────────────────
def _pick_providers(provider_id, model):
    """Ordered providers + a human-readable note about what was chosen."""
    chain = provider_chain(provider_id, model)
    note = ""
    if not chain:
        note = ("No generation provider is usable. Add an Arena key (Forge → "
                "Providers) or start local Ollama.")
    return chain, note


def _generate(job, providers, prompt, spec, kind="generate", files=None,
              errors=None, change=""):
    """Try providers in order; return (files, provider, model, error_note)."""
    attempts = []
    for prov in providers:
        if _cancelled(job):
            return {}, "", "", "cancelled"
        info = prov.check_availability()
        if not info.get("available"):
            attempts.append("%s: %s" % (prov.label, info.get("reason", "unavailable")))
            continue
        _step(job, "generating", "Asking %s…" % prov.label)
        if kind == "generate":
            res = prov.generate_project(spec, prompt)
        elif kind == "modify":
            res = prov.modify_project(spec, files or {}, change, prompt)
        else:
            res = prov.repair_project(spec, files or {}, errors or [], prompt)
        if res.get("ok"):
            parsed = files_mod.parse_files(res.get("text", ""))
            if not parsed:
                attempts.append("%s answered but returned no files" % prov.label)
                _step(job, "generating",
                      "%s answered but the reply held no files — trying next."
                      % prov.label, "warn")
                continue
            job["provider"], job["model"] = prov.id, res.get("model", "")
            return parsed, prov.id, res.get("model", ""), ""
        attempts.append("%s: %s" % (prov.label, res.get("error", "failed")))
        _step(job, "generating", "%s failed: %s" % (prov.label,
                                                   (res.get("error") or "")[:200]),
              "warn")
        if not res.get("retryable"):
            continue
    return {}, "", "", " | ".join(attempts) or "no provider answered"


# ── create ───────────────────────────────────────────────────────────────
def start_create(idea, provider_id="auto", model="", title=""):
    job = _job("create")
    t = threading.Thread(target=_run_create, args=(job, idea, provider_id, model, title),
                         daemon=True, name="forge-create")
    t.start()
    return job


def _run_create(job, idea, provider_id, model, title):
    try:
        raw = " ".join(str(idea or "").split())[:1500]
        if not raw:
            _finish(job, "error", "Describe the game first.")
            return

        _step(job, "planning", "Reading the idea…")
        spec = spec_mod.from_idea(raw)
        if title:
            spec["title"] = " ".join(title.split())[:60]
        questions = spec_mod.completeness(spec)["essential"]

        meta = projects.create(spec, title=spec["title"])
        job["projectId"] = meta["id"]
        projects.add_log(meta["id"], "idea: " + raw)

        _step(job, "planning",
              "Spec ready: %s — %s (%s)" % (spec["title"], spec["genre"],
                                            spec["scope_class"]),
              "ok", {"spec": spec})
        if spec["slice_note"]:
            _step(job, "planning", spec["slice_note"], "note")
        if questions:
            _step(job, "planning",
                  "Assumption: " + questions[0] + " — using prototype defaults.",
                  "note")

        providers, note = _pick_providers(provider_id, model)
        if not providers:
            _step(job, "generating", note, "error")
            projects.save_meta(meta["id"], dict(projects.load_meta(meta["id"]),
                                                status="build_failed"))
            _finish(job, "error", note)
            return
        _step(job, "generating",
              "Providers: " + " → ".join(p.label for p in providers))

        prompt = prompts.build_prompt(spec)
        job["prompt"] = prompt
        generated, prov_id, model_used, err = _generate(job, providers, prompt, spec)
        if not generated:
            _step(job, "generating", "Generation failed: " + err, "error")
            projects.save_meta(meta["id"], dict(projects.load_meta(meta["id"]),
                                                status="build_failed"))
            _finish(job, "error", err)
            return
        _step(job, "validating", "Got %d file(s): %s"
              % (len(generated), ", ".join(sorted(generated))), "ok")

        result = _validate_with_repair(job, providers, spec, generated, prov_id,
                                       model_used)
        entry = projects.save_version(
            meta["id"], result["files"], label="first build",
            status=result["status"], report=result["report"],
            provider=result["provider"], model=result["model"],
            usage={"promptTokensEst": providers[0].estimate_usage(spec)["prompt_tokens_est"]})
        _step(job, "done", "%s — saved as v%d." % (build_mod.STATUS_LABEL[result["status"]],
                                                   entry["n"]),
              "ok" if result["status"] != "build_failed" else "error")
        _finish(job, "done" if result["status"] != "build_failed" else "error",
                "" if result["status"] != "build_failed"
                else "; ".join(result["report"]["inspect"]["errors"][:4]))
    except Exception as e:                                     # noqa: BLE001
        _finish(job, "error", "Forge crashed: %s" % e)
        if job.get("projectId"):
            meta = projects.load_meta(job["projectId"])
            if meta:
                projects.save_meta(job["projectId"], dict(meta, status="build_failed"))


def _validate_with_repair(job, providers, spec, files, prov_id, model, change=""):
    """inspect → build → (bounded) provider repair → build again."""
    result = build_mod.build_and_test(files)
    repairs = 0
    while (result["status"] == "build_failed" and repairs < MAX_REPAIRS
           and not _cancelled(job)):
        errors = build_mod.repair_errors(result)
        repairs += 1
        _step(job, "repairing",
              "Build failed (%d error(s)) — repair attempt %d/%d."
              % (len(result["report"]["inspect"]["errors"]) or 1, repairs,
                 MAX_REPAIRS), "warn")
        content = sorted(files.items())[:6]
        repair_prompt = prompts.repair_prompt(spec, content, errors[:12])
        fixed, new_prov, new_model, err = _generate(
            job, providers, repair_prompt, spec, kind="repair",
            files=files, errors=errors)
        if not fixed:
            _step(job, "repairing", "Repair failed: %s" % err, "error")
            break
        merged = dict(files)
        merged.update(fixed)
        files = merged
        prov_id, model = new_prov or prov_id, new_model or model
        result = build_mod.build_and_test(files)
        _step(job, "validating",
              "Re-checked after repair: %s" % build_mod.STATUS_LABEL[result["status"]],
              "ok" if result["status"] != "build_failed" else "error")
    result["files"] = files
    result["provider"] = prov_id
    result["model"] = model
    for approval in result["report"]["inspect"].get("approvals", []):
        _step(job, "validating",
              approval["detail"] + " — not installed automatically (MVP builds "
              "are static-only).", "warn")
    return result


# ── demo (ECHO through the real pipeline) ────────────────────────────────
ECHO_IDEA = (
    "Create ECHO, a first-person puzzle game where pressing R resets the room "
    "and every previous attempt remains as a translucent echo that repeats my "
    "movements. Pressure plates, doors, one short level, no combat, no "
    "inventory, minimalist surreal science fiction."
)


def start_demo():
    job = _job("demo")
    threading.Thread(target=_run_demo, args=(job,), daemon=True,
                     name="forge-demo").start()
    return job


def _run_demo(job):
    try:
        spec = spec_mod.from_idea(ECHO_IDEA)
        spec["title"] = "ECHO"
        meta = projects.create(spec, provider="demo", model="bundled", title="ECHO")
        job["projectId"] = meta["id"]
        _step(job, "planning", "ECHO blueprint ready (bundled reference project).")
        files = files_mod.read_tree(_demo_root())
        if not files:
            _finish(job, "error", "Bundled ECHO project is missing from disk.")
            return
        _step(job, "validating", "Read %d bundled file(s)." % len(files))
        result = build_mod.build_and_test(files)
        result["files"] = files
        entry = projects.save_version(
            meta["id"], files, label="ECHO reference build", status=result["status"],
            report=result["report"], provider="demo", model="bundled",
            usage={"note": "bundled files — no provider tokens"})
        _step(job, "done", "%s — saved as v%d." % (build_mod.STATUS_LABEL[result["status"]],
                                                   entry["n"]),
              "ok" if result["status"] != "build_failed" else "error")
        _finish(job, "done" if result["status"] != "build_failed" else "error")
    except Exception as e:                                      # noqa: BLE001
        _finish(job, "error", "Demo failed: %s" % e)


def _demo_root():
    import os
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_echo")


# ── modify + restore ─────────────────────────────────────────────────────
def start_modify(pid, change):
    job = _job("modify", pid)
    threading.Thread(target=_run_modify, args=(job, pid, change), daemon=True,
                     name="forge-modify").start()
    return job


def _run_modify(job, pid, change):
    try:
        meta = projects.load_meta(pid)
        if not meta:
            _finish(job, "error", "No such project.")
            return
        change = " ".join(str(change or "").split())[:400]
        if not change:
            _finish(job, "error", "Say what to change.")
            return
        current = projects.list_files(pid)
        if not current:
            _finish(job, "error", "This project has no build to modify yet.")
            return
        spec = spec_mod.normalise(meta.get("spec") or {})
        providers, note = _pick_providers(meta.get("provider") or "auto",
                                         meta.get("model") or "")
        if not providers:
            _finish(job, "error", note)
            return

        _step(job, "checkpoint", "Checkpoint saved before the change.")
        projects.checkpoint(pid, label="before: " + change[:40])
        job["checkpointFrom"] = len(meta.get("versions") or []) + 1

        prompt = prompts.modify_prompt(spec, current, change)
        _step(job, "generating", "Requesting: " + change)
        fixed, prov_id, model_used, err = _generate(
            job, providers, prompt, spec, kind="modify", files=current, change=change)
        if not fixed:
            _step(job, "generating", "Change failed: " + err, "error")
            _finish(job, "error", err)
            return
        unknown = [p for p in fixed if p not in current]
        merged = dict(current)
        merged.update(fixed)
        _step(job, "validating",
              "Changed: " + ", ".join(sorted(fixed)) +
              (("; new: " + ", ".join(sorted(unknown))) if unknown else ""))
        result = _validate_with_repair(job, providers, spec, merged, prov_id, model_used)
        entry = projects.save_version(pid, result["files"], label=change[:60],
                                      status=result["status"], report=result["report"],
                                      provider=result["provider"], model=result["model"])
        _step(job, "done", "%s — v%d (%d file(s) changed)."
              % (build_mod.STATUS_LABEL[result["status"]], entry["n"], len(fixed)),
              "ok" if result["status"] != "build_failed" else "error")
        _finish(job, "done" if result["status"] != "build_failed" else "error")
    except Exception as e:                                      # noqa: BLE001
        _finish(job, "error", "Modify crashed: %s" % e)


def restore(pid, version=None):
    return projects.restore(pid, version)
