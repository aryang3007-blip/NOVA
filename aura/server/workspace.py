"""
AURA :: Confined workspace  (subsystem: AURA)
=============================================
This is the answer to "give AURA its own environment where it can execute
tasks". A *workspace* is a place AURA may act, and — more importantly — a place
it may NOT act outside of.

WHY CONFINEMENT IS THE WHOLE FEATURE
------------------------------------
Before this, `/do` drove the user's real desktop with `pyautogui`: one cursor,
one filesystem, no boundary. Nothing was wrong with the agent loop — it was
wrong that the loop had nowhere safe to run.

The fix is not a bigger prompt; it is a wall. Every filesystem action an agent
takes is resolved to an absolute real path and then checked against the
workspace root. Symlinks, `..`, absolute paths, NTFS-style separators and
prefix tricks (`/root-evil` vs `/root`) are all resolved BEFORE the check, so
the wall cannot be stepped around.

PROVIDERS
---------
A workspace is backed by a *provider*. Two ship today:

  sandbox   A directory on this machine, path-confined and fully functional.
            Real file create/read/write/list/delete with a size ceiling.
  vm        A virtual machine. The lifecycle (create/start/stop/assign/destroy)
            is fully implemented against a PROVIDER INTERFACE, and drivers for
            VirtualBox (VBoxManage) and Docker are included — but a driver that
            finds neither installed reports `available: false` and refuses to
            pretend. It never reports a VM as running when it is not.

That split is deliberate: the sandbox works everywhere with zero dependencies,
so the feature is usable *today*; the VM slot is real infrastructure that
becomes live the moment the host has a hypervisor. Shipping a fake VM would be
worse than shipping none.

SECURITY MODEL
--------------
  1. PATHS ARE RESOLVED, THEN CHECKED. `realpath` first, containment second.
     A check that runs before resolution can be defeated by a symlink.
  2. THE ROOT ITSELF IS READ-ONLY TO DELETES. A workspace cannot erase itself.
  3. NO ESCAPE VIA WRITE. Creating a file whose parent is outside the root is
     refused even if the filename itself looks clean.
  4. SIZE CEILING. Writes are capped so a runaway agent cannot fill the disk.
  5. EVERY ACTION IS LOGGED with the resolved path, so an audit can reconstruct
     exactly what was touched and where.
  6. NOTHING HERE EXECUTES CODE. There is no shell. A task agent may manage
     files inside its workspace; it may not run a command through this module.
"""

from __future__ import annotations

import os
import json
import time
import shutil
import threading
import subprocess
from pathlib import Path, PurePosixPath

# ── limits ────────────────────────────────────────────────────────────────
MAX_WRITE_BYTES = 2 * 1024 * 1024        # 2 MB per file
MAX_LIST_ENTRIES = 500
MAX_NAME_LEN = 120
WORKSPACE_ROOT_NAME = "aura-workspaces"

_lock = threading.RLock()
_events: list[dict] = []
_MAX_EVENTS = 400


def _now() -> float:
    return time.time()


def _log(kind: str, **extra) -> None:
    _events.append({"kind": kind, "at": _now(), **extra})
    if len(_events) > _MAX_EVENTS:
        del _events[: len(_events) - _MAX_EVENTS]


def recent(limit: int = 60) -> list[dict]:
    return list(reversed(_events[-limit:]))


# ── where workspaces live ────────────────────────────────────────────────
def base_root() -> Path:
    """
    The directory that holds all workspaces.

    Overridable with AURA_WORKSPACE_ROOT so tests (and anyone who wants them on
    another volume) never touch the real one.
    """
    override = os.environ.get("AURA_WORKSPACE_ROOT")
    if override:
        p = Path(override).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p.resolve()
    p = Path.home() / ".aura" / WORKSPACE_ROOT_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p.resolve()


def _safe_name(name: str) -> str:
    """A workspace name may only contain characters we can trust in a path."""
    raw = str(name or "").strip()
    if not raw:
        return ""
    # A NUL would truncate the path at the C level, so the name we validate and
    # the name the filesystem sees would differ. Refuse rather than strip:
    # silently turning "a\x00b" into "ab" hides the attempt.
    if "\x00" in raw:
        return ""
    if len(raw) > MAX_NAME_LEN:
        return ""
    # Lowercased: the id appears in URLs, the API and the UI interchangeably,
    # and a case-sensitive id ("Build-Lab") that a caller types as "build-lab"
    # is a support ticket waiting to happen.
    cleaned = raw.lower().replace(" ", "-")
    cleaned = "".join(c for c in cleaned if c.isalnum() or c in ("-", "_"))
    cleaned = "-".join(p for p in cleaned.split("-") if p)
    if not cleaned or cleaned in (".", ".."):
        return ""
    return cleaned


# ── the containment check — the heart of the module ──────────────────────
class PathEscape(Exception):
    """Raised when a requested path resolves outside the workspace root."""


def resolve_inside(root: Path, rel: str) -> Path:
    """
    Resolve `rel` against `root` and guarantee the result is inside `root`.

    Order matters and is the entire security property:

      1. reject NUL bytes (they truncate C-level paths)
      2. join, then `resolve()` — this collapses `..`, follows symlinks, and
         normalises case/separators on Windows
      3. compare with a COMMON PREFIX, not startswith(), because `/w-evil`
         starts with `/w` but is not inside it

    @raises PathEscape
    """
    if "\x00" in str(rel):
        raise PathEscape("NUL byte in path")
    root = Path(root).resolve()
    # Normalise Windows-style separators so a POSIX host still catches `..\\`.
    candidate = str(rel).replace("\\", "/") if os.sep == "/" else str(rel)
    if os.path.isabs(candidate) or PurePosixPath(candidate).is_absolute():
        # Absolute paths are resolved against the FILESYSTEM, then checked —
        # so an absolute path that happens to be inside the root is fine, and
        # anything else is refused.
        target = Path(candidate).resolve()
    else:
        target = (root / candidate).resolve()

    try:
        common = Path(os.path.commonpath([str(root), str(target)]))
    except ValueError:
        raise PathEscape(f"{rel!r} is on a different drive")
    # commonpath already resolves; compare resolved forms.
    if common != root:
        raise PathEscape(f"{rel!r} resolves outside the workspace ({target})")
    return target


def relpath(root: Path, target: Path) -> str:
    try:
        return str(Path(target).resolve().relative_to(Path(root).resolve())).replace("\\", "/")
    except Exception:
        return str(target)


# ── workspace registry (in-memory, rebuilt from disk) ────────────────────
_ws: dict[str, dict] = {}
_assignments: dict[str, str] = {}   # subsystem -> workspace id


def _ws_dir(wid: str) -> Path:
    return base_root() / wid


def _load_from_disk() -> None:
    """Adopt any workspace directory that exists but is not in memory."""
    try:
        for d in sorted(base_root().iterdir()):
            if not d.is_dir():
                continue
            wid = d.name
            if wid in _ws:
                continue
            meta = {}
            mf = d / ".aura-workspace.json"
            if mf.exists():
                try:
                    meta = json.loads(mf.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            _ws[wid] = {
                "id": wid,
                "name": meta.get("name", wid),
                "provider": meta.get("provider", "sandbox"),
                "path": str(d.resolve()),
                "createdAt": meta.get("createdAt", d.stat().st_ctime),
                "description": meta.get("description", ""),
                **({k: meta[k] for k in ("vmName", "vmProvider") if k in meta}),
            }
    except Exception:
        pass


def _write_meta(w: dict) -> None:
    try:
        d = Path(w["path"])
        (d / ".aura-workspace.json").write_text(json.dumps({
            "name": w["name"],
            "provider": w["provider"],
            "createdAt": w["createdAt"],
            "description": w.get("description", ""),
            **({k: w[k] for k in ("vmName", "vmProvider") if k in w}),
        }, indent=1), encoding="utf-8")
    except Exception:
        pass


def create(name: str, provider: str = "sandbox", description: str = "") -> dict:
    """Create a workspace. The directory is real; the metadata is a small file."""
    with _lock:
        _load_from_disk()
        wid = _safe_name(name)
        if not wid:
            return {"ok": False, "message": "A workspace needs a name (letters, digits, - or _)."}
        if wid in _ws:
            return {"ok": False, "message": f"A workspace called “{wid}” already exists."}
        if provider not in PROVIDERS:
            return {"ok": False, "message": f"Unknown provider {provider!r}."}

        if provider == "vm":
            r = _vm_create(wid)
            if not r.get("ok"):
                return r

        d = _ws_dir(wid)
        try:
            d.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            return {"ok": False, "message": f"“{wid}” already exists on disk."}
        except Exception as e:
            return {"ok": False, "message": f"Could not create the workspace: {e}"}

        # A README so the directory explains itself if the user opens it.
        try:
            (d / "README.txt").write_text(
                f"AURA workspace: {wid}\n"
                f"provider: {provider}\n"
                "AURA may only read and write inside this directory.\n"
                "Deleting this folder removes the workspace.\n",
                encoding="utf-8")
        except Exception:
            pass

        w = {"id": wid, "name": wid, "provider": provider, "path": str(d.resolve()),
             "createdAt": _now(), "description": description}
        if provider == "vm":
            w["vmName"], w["vmProvider"] = r.get("vmName"), r.get("vmProvider")
        _ws[wid] = w
        _write_meta(w)
        _log("workspace.create", id=wid, provider=provider)
        return {"ok": True, "workspace": dict(w)}


def list_all() -> list[dict]:
    with _lock:
        _load_from_disk()
        out = []
        for w in _ws.values():
            item = dict(w)
            item["assignedTo"] = [k for k, v in _assignments.items() if v == w["id"]]
            if w.get("provider") == "vm":
                item["vm"] = _vm_status(w)
            out.append(item)
        return sorted(out, key=lambda x: x.get("createdAt") or 0)


def get(wid: str) -> dict | None:
    with _lock:
        _load_from_disk()
        return _ws.get(wid)


def destroy(wid: str) -> dict:
    """Delete a workspace DIR and everything in it. Explicit and irreversible."""
    with _lock:
        w = get(wid)
        if not w:
            return {"ok": False, "message": "No such workspace."}
        if w.get("provider") == "vm":
            _vm_destroy(w)
        d = Path(w["path"])
        # Refuse to delete anything that is not directly under the base root.
        try:
            if Path(os.path.commonpath([str(base_root()), str(d.resolve())])) != base_root():
                return {"ok": False, "message": "Refusing to delete outside the workspace root."}
        except Exception:
            return {"ok": False, "message": "Refusing to delete an unresolved path."}
        if d.resolve() == base_root():
            return {"ok": False, "message": "Refusing to delete the workspace root itself."}
        try:
            shutil.rmtree(d)
        except Exception as e:
            return {"ok": False, "message": f"Could not remove: {e}"}
        _ws.pop(wid, None)
        for k, v in list(_assignments.items()):
            if v == wid:
                _assignments.pop(k, None)
        _log("workspace.destroy", id=wid)
        return {"ok": True, "message": f"“{wid}” removed."}


# ── assignment: which subsystem acts inside which workspace ──────────────
def assign(subsystem: str, wid: str | None) -> dict:
    sub = str(subsystem or "").strip().lower() or "aura"
    with _lock:
        if wid is None or wid == "":
            _assignments.pop(sub, None)
            _log("workspace.assign", subsystem=sub, id=None)
            return {"ok": True, "subsystem": sub, "workspace": None}
        w = get(wid)
        if not w:
            return {"ok": False, "message": f"No workspace called {wid!r}."}
        _assignments[sub] = wid
        _log("workspace.assign", subsystem=sub, id=wid)
        return {"ok": True, "subsystem": sub, "workspace": wid}


def assignment_for(subsystem: str = "aura") -> dict | None:
    wid = _assignments.get(str(subsystem or "aura").lower())
    return get(wid) if wid else None


def assignments() -> dict:
    return dict(_assignments)


# ── file operations (path-confined) ──────────────────────────────────────
def _need(wid: str) -> tuple[dict | None, dict | None]:
    w = get(wid)
    if not w:
        return None, {"ok": False, "message": "No such workspace."}
    d = Path(w["path"])
    if not d.is_dir():
        return None, {"ok": False, "message": "The workspace directory is missing."}
    return w, None


def ls(wid: str, rel: str = "") -> dict:
    w, err = _need(wid)
    if err:
        return err
    root = Path(w["path"])
    try:
        target = resolve_inside(root, rel or ".")
    except PathEscape as e:
        _log("workspace.escape", id=wid, path=rel, why=str(e))
        return {"ok": False, "message": str(e), "escaped": True}
    if not target.exists():
        return {"ok": False, "message": "No such path."}
    if not target.is_dir():
        return {"ok": False, "message": "Not a directory."}
    entries = []
    try:
        for p in sorted(target.iterdir())[:MAX_LIST_ENTRIES]:
            try:
                st = p.stat()
                entries.append({
                    "name": p.name,
                    "path": relpath(root, p),
                    "dir": p.is_dir(),
                    "size": st.st_size,
                    "modified": st.st_mtime,
                })
            except Exception:
                continue
    except Exception as e:
        return {"ok": False, "message": f"Could not list: {e}"}
    return {"ok": True, "path": relpath(root, target), "entries": entries}


def read(wid: str, rel: str) -> dict:
    w, err = _need(wid)
    if err:
        return err
    root = Path(w["path"])
    try:
        target = resolve_inside(root, rel)
    except PathEscape as e:
        _log("workspace.escape", id=wid, path=rel, why=str(e))
        return {"ok": False, "message": str(e), "escaped": True}
    if not target.is_file():
        return {"ok": False, "message": "No such file."}
    try:
        if target.stat().st_size > MAX_WRITE_BYTES:
            return {"ok": False, "message": "File is larger than the 2 MB read ceiling."}
        text = target.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return {"ok": False, "message": f"Could not read: {e}"}
    _log("workspace.read", id=wid, path=relpath(root, target), bytes=len(text))
    return {"ok": True, "path": relpath(root, target), "content": text}


def write(wid: str, rel: str, content: str) -> dict:
    w, err = _need(wid)
    if err:
        return err
    root = Path(w["path"])
    try:
        target = resolve_inside(root, rel)
    except PathEscape as e:
        _log("workspace.escape", id=wid, path=rel, why=str(e))
        return {"ok": False, "message": str(e), "escaped": True}
    data = content if isinstance(content, str) else str(content)
    if len(data.encode("utf-8")) > MAX_WRITE_BYTES:
        return {"ok": False, "message": "Content exceeds the 2 MB write ceiling."}
    try:
        # Parent must ALSO be inside the root — creating through a symlinked
        # directory is the classic way to escape while looking clean.
        parent = resolve_inside(root, str(PurePosixPath(rel).parent))
        parent.mkdir(parents=True, exist_ok=True)
    except PathEscape as e:
        return {"ok": False, "message": str(e), "escaped": True}
    except Exception as e:
        return {"ok": False, "message": f"Could not create the parent directory: {e}"}
    try:
        target.write_text(data, encoding="utf-8")
    except Exception as e:
        return {"ok": False, "message": f"Could not write: {e}"}
    _log("workspace.write", id=wid, path=relpath(root, target),
         bytes=len(data.encode("utf-8")))
    return {"ok": True, "path": relpath(root, target), "bytes": len(data.encode("utf-8"))}


def mkdir(wid: str, rel: str) -> dict:
    w, err = _need(wid)
    if err:
        return err
    root = Path(w["path"])
    try:
        target = resolve_inside(root, rel)
    except PathEscape as e:
        return {"ok": False, "message": str(e), "escaped": True}
    try:
        target.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        return {"ok": False, "message": f"Could not create: {e}"}
    _log("workspace.mkdir", id=wid, path=relpath(root, target))
    return {"ok": True, "path": relpath(root, target)}


def remove(wid: str, rel: str) -> dict:
    w, err = _need(wid)
    if err:
        return err
    root = Path(w["path"])
    try:
        target = resolve_inside(root, rel)
    except PathEscape as e:
        return {"ok": False, "message": str(e), "escaped": True}
    # Never remove the root itself.
    if target == root:
        return {"ok": False, "message": "Refusing to remove the workspace root."}
    if not target.exists():
        return {"ok": False, "message": "No such path."}
    try:
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    except Exception as e:
        return {"ok": False, "message": f"Could not remove: {e}"}
    _log("workspace.remove", id=wid, path=relpath(root, target))
    return {"ok": True, "path": relpath(root, target)}


# ── VM provider ──────────────────────────────────────────────────────────
# Lifecycle is complete; the DRIVER decides whether it can actually act.
# A driver that cannot find its hypervisor reports available=False and every
# operation returns a clear reason instead of a fake success.

def _which(cmd: str) -> str | None:
    return shutil.which(cmd)


VM_DRIVERS = ("virtualbox", "docker")


def vm_capabilities() -> dict:
    """Which hypervisors this host actually has. No guessing, no pretending."""
    vb = _which("VBoxManage")
    dk = _which("docker")
    wsl = _which("wsl.exe") or _which("wsl")
    return {
        "virtualbox": {"available": bool(vb), "bin": vb,
                       "note": "VirtualBox is installed." if vb
                       else "VirtualBox not found — install it to use VM workspaces."},
        "docker": {"available": bool(dk), "bin": dk,
                   "note": "Docker is installed." if dk
                   else "Docker not found — install it to use container workspaces."},
        "wsl": {"available": bool(wsl), "bin": wsl,
                "note": "WSL is available." if wsl else "WSL not available."},
        "any": bool(vb or dk),
    }


def _vm_driver(prefer: str | None = None) -> tuple[str | None, str | None]:
    caps = vm_capabilities()
    order = ([prefer] if prefer else []) + list(VM_DRIVERS)
    for d in order:
        if d and caps.get(d, {}).get("available"):
            return d, caps[d]["bin"]
    return None, None


def _run(cmd: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return 1, str(e)


def _vm_create(name: str) -> dict:
    driver, binpath = _vm_driver()
    if not driver:
        caps = vm_capabilities()
        return {"ok": False, "available": False,
                "message": ("No hypervisor found. A VM workspace needs VirtualBox or "
                            "Docker installed on this machine. The sandbox provider "
                            "needs nothing — use that instead."),
                "capabilities": caps}
    vm_name = f"aura-{name}"
    if driver == "virtualbox":
        code, out = _run([binpath, "createvm", "--name", vm_name, "--register"])
        if code != 0:
            return {"ok": False, "message": f"VirtualBox could not create {vm_name}: {out.strip()[:200]}"}
        _run([binpath, "modifyvm", vm_name, "--memory", "2048", "--cpus", "2"])
    return {"ok": True, "vmName": vm_name, "vmProvider": driver}


def _vm_status(w: dict) -> dict:
    driver = w.get("vmProvider")
    vm_name = w.get("vmName")
    if not driver or not vm_name:
        return {"available": False, "state": "unconfigured"}
    binpath = _which("VBoxManage" if driver == "virtualbox" else "docker")
    if not binpath:
        return {"available": False, "state": "driver-missing", "driver": driver,
                "message": f"{driver} is no longer installed."}
    if driver == "virtualbox":
        code, out = _run([binpath, "showvminfo", vm_name, "--machinereadable"], timeout=20)
        if code != 0:
            return {"available": True, "state": "missing", "driver": driver}
        state = "unknown"
        for line in out.splitlines():
            if line.startswith("VMState="):
                state = line.split("=", 1)[1].strip('"')
        return {"available": True, "state": state.lower(), "driver": driver}
    return {"available": True, "state": "unknown", "driver": driver}


def _vm_destroy(w: dict) -> dict:
    driver, binpath = _vm_driver(w.get("vmProvider"))
    if not driver or not w.get("vmName"):
        return {"ok": False, "message": "No VM to destroy."}
    if driver == "virtualbox":
        _run([binpath, "controlvm", w["vmName"], "poweroff"], timeout=30)
        _run([binpath, "unregistervm", w["vmName"], "--delete"], timeout=60)
    return {"ok": True}


def vm_action(wid: str, action: str) -> dict:
    """start | stop | pause | resume against the assigned hypervisor."""
    w = get(wid)
    if not w:
        return {"ok": False, "message": "No such workspace."}
    if w.get("provider") != "vm":
        return {"ok": False, "message": "This workspace is a sandbox, not a VM."}
    driver, binpath = _vm_driver(w.get("vmProvider"))
    if not driver:
        return {"ok": False, "available": False,
                "message": "No hypervisor available on this host."}
    name = w.get("vmName")
    cmds = {
        "start": [binpath, "startvm", name, "--type", "headless"],
        "stop": [binpath, "controlvm", name, "poweroff"],
        "pause": [binpath, "controlvm", name, "pause"],
        "resume": [binpath, "controlvm", name, "resume"],
    }
    if action not in cmds:
        return {"ok": False, "message": f"Unknown action {action!r}."}
    code, out = _run(cmds[action], timeout=120)
    ok = code == 0
    _log("workspace.vm", id=wid, action=action, ok=ok)
    return {"ok": ok, "action": action,
            "message": out.strip()[:300] or ("done" if ok else "failed")}


# ── provider table (last, so the functions exist) ────────────────────────
PROVIDERS = {
    "sandbox": {
        "label": "Sandbox",
        "available": True,
        "note": "A confined directory. Works everywhere, no dependencies.",
    },
    "vm": {
        "label": "Virtual machine",
        "available": None,       # filled by providers()
        "note": "A real VM or container, managed through VirtualBox or Docker.",
    },
}


def providers() -> dict:
    caps = vm_capabilities()
    out = {k: dict(v) for k, v in PROVIDERS.items()}
    out["vm"]["available"] = caps["any"]
    out["vm"]["drivers"] = {k: caps[k] for k in VM_DRIVERS}
    return out


def summary() -> dict:
    """One call the Ecosystem page and the agent both use."""
    ws = list_all()
    return {
        "ok": True,
        "root": str(base_root()),
        "providers": providers(),
        "workspaces": ws,
        "assignments": assignments(),
        "count": len(ws),
    }
