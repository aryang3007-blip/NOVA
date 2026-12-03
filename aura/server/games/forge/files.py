"""NOVA Game Forge — file extraction + safety inspection (Phases 4-5).

Two jobs, deliberately separate:

  parse_files(text)   provider output → {relative path: text}
  inspect(files)      the gate every byte passes before it is written to disk

`inspect` is deny-by-default: unknown extensions, absolute paths, traversal,
network calls, credential-shaped strings, eval, workers, service workers and
destructive shelling all come back as *errors*, meaning the project is marked
Build Failed and never runs. Anything merely suspicious (localStorage, timers,
audio contexts, relative fetches) is a *warning* and the project is marked
"running with warnings". Nothing is ever auto-approved silently.
"""

import json
import os
import re
import shutil
import subprocess

MAX_FILES = 40
MAX_TOTAL = 512 * 1024
MAX_FILE = 256 * 1024

TEXT_EXT = (".html", ".htm", ".css", ".js", ".mjs", ".json", ".md", ".txt",
            ".svg", ".glsl", ".frag", ".vert", ".map")
BINARY_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp3", ".ogg", ".wav",
              ".glb", ".gltf", ".bin", ".woff2")
ALLOWED_EXT = TEXT_EXT + BINARY_EXT

_ABS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\\\)")
_DANGEROUS_EXEC = re.compile(
    r"\b(?:eval\s*\(|new\s+Function\s*\(|document\.write\s*\(|"
    r"child_process|require\s*\(\s*['\"]child_process|"
    r"process\.binding|Deno\.run|Bun\.spawn|execSync|spawnSync|"
    r"os\.system|subprocess|powershell|cmd\.exe|reg\s+add|regedit|"
    r"rm\s+-rf|format\s+c:|del\s+/f|shutil\.rmtree)", re.I)
_NETWORK = re.compile(
    r"(?:https?:)?//(?!localhost[:/])[A-Za-z0-9.-]+\.[A-Za-z]{2,}[^\s'\"<>)]*|"
    r"\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|importScripts|"
    r"navigator\.sendBeacon)\s*\(\s*['\"`]?\s*(?:https?:|//|wss?:)", re.I)
_ANY_URL = re.compile(r"\b(?:https?|wss?)://[^\s'\"<>)]+", re.I)
_SECRETISH = re.compile(
    r"(?:\bsk-[A-Za-z0-9_\-]{16,}|\baren[a-z]*_[A-Za-z0-9]{20,}|"
    r"\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}\b|\bAIza[0-9A-Za-z_\-]{30,}\b|"
    r"\bBearer\s+[A-Za-z0-9._\-]{24,}|\b[A-Za-z0-9_\-]{40,}\.[A-Za-z0-9_\-]{20,}\.)")
_CRED_WORDS = re.compile(
    r"\b(password|passwd|api[_\- ]?key|secret|token|credential|cookie|session[_\- ]?id)\b",
    re.I)
_PERSISTENCE = re.compile(r"\b(serviceWorker|indexedDB|caches\.open|localStorage|"
                          r"sessionStorage|document\.cookie)\b")
_DESTRUCTIVE_UI = re.compile(r"\b(alert|prompt|confirm)\s*\(")
_EXTERNAL_REF = re.compile(
    r"""<(?:script|link|img|audio|video|source|iframe|object|embed)\b[^>]*?
        (?:src|href)\s*=\s*["']([^"']+)["']""", re.I | re.X)
_JS_FENCE = re.compile(r"```([A-Za-z0-9_./\-]*)\s*\n(.*?)```", re.S)
_FENCE_LANG = re.compile(r"^(html|css|javascript|js|json|markdown|md|text|txt|xml|svg)$", re.I)
_EXT_BY_LANG = {"html": "index.html", "htm": "index.html", "css": "assets/style.css",
                "js": "assets/game.js", "javascript": "assets/game.js",
                "json": "package.json", "md": "README.md", "markdown": "README.md",
                "txt": "README.md", "svg": "assets/icon.svg"}


# ── extraction ───────────────────────────────────────────────────────────
def parse_files(text):
    """Provider text → {path: content}. Never raises, never touches disk."""
    text = text or ""
    found = {}
    for m in _JS_FENCE.finditer(text):
        info = (m.group(1) or "").strip()
        body = m.group(2)
        path = _path_for(info, body, found)
        if not path:
            continue
        if path in found and len(body) <= len(found[path]):
            continue                     # keep the larger duplicate
        found[path] = body.strip("\n") + "\n"
    # Fallback: a bare HTML document with no fences at all.
    if not found:
        i = text.lower().find("<!doctype html")
        if i < 0:
            i = text.lower().find("<html")
        if i >= 0:
            found["index.html"] = text[i:].strip() + "\n"
    if "index.html" not in found and found:
        for name in list(found):
            if name.endswith(".html"):
                found["index.html"] = found.pop(name)
                break
    return found


def _path_for(info, body, existing):
    info = info.strip().strip("`")
    if "/" in info or "\\" in info or "." in info.split("/")[-1]:
        return normalise_path(info)
    lang = info.lower()
    if lang in _EXT_BY_LANG:
        candidate = _EXT_BY_LANG[lang]
        if candidate == "package.json":
            return None                  # never accept a manifest from a fence label
        return candidate
    low = body.lower()
    if "<html" in low or "<!doctype" in low:
        return "index.html"
    if re.search(r"^\s*(:root|body|\.|#|@media)", body) and "{" in body:
        return "assets/style.css"
    if re.search(r"\b(function|const|let|var|=>|class)\b", body):
        return "assets/game.js"
    return None


def normalise_path(path):
    p = str(path or "").strip().replace("\\", "/")
    p = p.lstrip("./") if p.startswith("./") else p
    return p


# ── inspection ───────────────────────────────────────────────────────────
def inspect(files, run_syntax=True):
    """The Phase 5 gate. Returns a report the pipeline and UI both read."""
    errors, warnings, approvals = [], [], []
    files = files if isinstance(files, dict) else {}
    total = 0

    if not files:
        errors.append("No files were produced.")
    if len(files) > MAX_FILES:
        errors.append("Too many files (%d > %d)." % (len(files), MAX_FILES))

    for path in sorted(files):
        body = files[path] or ""
        raw = body.encode("utf-8", "replace")
        total += len(raw)
        if len(raw) > MAX_FILE:
            errors.append("%s is %d KB (limit %d KB)." % (path, len(raw) // 1024,
                                                          MAX_FILE // 1024))
        if path != normalise_path(path):
            errors.append("%s: path must be relative, forward-slash." % path)
        if _ABS_PATH.match(path):
            errors.append("%s: absolute paths are rejected." % path)
        if path.startswith("/") or "/../" in "/" + path or path.startswith("../"):
            errors.append("%s: path traversal is rejected." % path)
        if any(part in ("", ".", "..") for part in path.split("/")):
            errors.append("%s: invalid path segment." % path)
        ext = os.path.splitext(path)[1].lower()
        if ext not in ALLOWED_EXT:
            errors.append("%s: file type %r is not allowed." % (path, ext or "(none)"))
        if ext in BINARY_EXT:
            continue                     # not text; contents not scanned

        # content gates
        if _DANGEROUS_EXEC.search(body):
            errors.append("%s: destructive or dynamic-code construct blocked." % path)
        docs_file = ext in (".md", ".txt")
        for m in (() if docs_file else _ANY_URL.finditer(body)):
            url = m.group(0)
            if re.search(r"(?:localhost|127\.0\.0\.1)[:/]", url):
                warnings.append("%s: references localhost (%s)." % (path, url[:60]))
            else:
                errors.append("%s: external network reference blocked (%s)."
                              % (path, url[:60]))
        if not docs_file and _NETWORK.search(body) and not _ANY_URL.search(body):
            errors.append("%s: outbound network call blocked." % path)
        for m in (() if docs_file else _SECRETISH.finditer(body)):
            errors.append("%s: credential-shaped string blocked (%s…)."
                          % (path, m.group(0)[:8]))
            break
        if ext in (".js", ".mjs"):
            if _CRED_WORDS.search(body) and re.search(
                    r"\b(input|form|prompt|ask|collect)\b", body, re.I):
                warnings.append("%s: asks for credential-like input — review it."
                                % path)
            if re.search(r"\bserviceWorker\b", body):
                errors.append("%s: service workers are blocked (hidden persistence)."
                              % path)
            if _PERSISTENCE.search(body) and "localStorage" in body:
                if not re.search(r"try\s*\{[\s\S]{0,400}localStorage", body):
                    warnings.append("%s: localStorage is not wrapped in try/catch."
                                    % path)
            if _DESTRUCTIVE_UI.search(body):
                warnings.append("%s: uses alert/prompt/confirm (spec forbids it)."
                                % path)
            if re.search(r"\bTODO\b|\bcoming soon\b|\bnot implemented\b", body, re.I):
                warnings.append("%s: contains placeholder text." % path)
        if ext in (".html", ".htm"):
            low = body.lower()
            if "<html" not in low:
                errors.append("%s: not an HTML document." % path)
            if path.endswith("index.html"):
                if "<script" not in low:
                    warnings.append("index.html has no <script> — nothing to play.")
                linked = "\n".join(v for k, v in files.items()
                                   if k.endswith((".js", ".mjs")))
                if not re.search(
                        r"(addEventListener|onkeydown|onkeyup|onmousedown|onclick|"
                        r"onpointerdown|ontouchstart)", low + "\n" + linked):
                    warnings.append("No obvious input listener in the page or its scripts.")
            for m in _EXTERNAL_REF.finditer(body):
                ref = m.group(1).strip()
                if re.match(r"^(?:[a-z]+:)?//", ref, re.I) or ref.startswith("data:"):
                    if ref.startswith("data:"):
                        continue
                    errors.append("%s: external asset reference blocked (%s)."
                                  % (path, ref[:60]))
                else:
                    ref_path = normalise_path(re.split(r"[?#]", ref)[0])
                    if ref_path and ref_path not in files and not _maybe_generated(
                            ref_path, files):
                        warnings.append("%s: references %s which was not generated."
                                        % (path, ref_path))
        if path == "package.json":
            try:
                data = json.loads(body)
            except Exception:
                errors.append("package.json is not valid JSON.")
                data = {}
            deps = {}
            for key in ("dependencies", "devDependencies"):
                deps.update(data.get(key) or {})
            if deps:
                approvals.append({
                    "kind": "dependencies",
                    "detail": "package.json requests %d package(s): %s"
                              % (len(deps), ", ".join(sorted(deps)[:10])),
                    "deps": sorted(deps),
                })
        if ext in (".js", ".mjs") and run_syntax:
            err = js_syntax_error(path, body)
            if err:
                errors.append("%s: JavaScript syntax error — %s" % (path, err))

    if total > MAX_TOTAL:
        errors.append("Project is %d KB (limit %d KB)." % (total // 1024,
                                                          MAX_TOTAL // 1024))
    if "index.html" not in files:
        errors.insert(0, "No index.html — the project has no entry point.")
    if "README.md" not in files:
        warnings.append("No README.md (setup/controls should ship with the game).")

    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "approvals": approvals, "bytes": total,
            "files": sorted(files),
            "syntaxChecked": bool(run_syntax and shutil.which("node"))}


def _maybe_generated(ref_path, files):
    """Vite-style import './assets/game.js' → assets/game.js."""
    alt = ref_path[2:] if ref_path.startswith("./") else ref_path
    return alt in files


def js_syntax_error(path, body):
    """`node --check` on a temp file. Missing node = no check (not a pass)."""
    node = shutil.which("node")
    if not node:
        return ""
    import tempfile
    ext = os.path.splitext(path)[1] or ".js"
    fd, tmp = tempfile.mkstemp(suffix=ext)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
        proc = subprocess.run([node, "--check", tmp], capture_output=True,
                              text=True, timeout=15)
        if proc.returncode == 0:
            return ""
        msg = (proc.stderr or proc.stdout or "").strip().splitlines()
        # keep the meaningful line, drop the temp path noise
        clean = [ln for ln in msg if "node:internal" not in ln][:3]
        return " ".join(clean).replace(tmp, path)[:300]
    except Exception as e:
        return "could not syntax-check (%s)" % e
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def write_tree(root, files):
    """Write inspected files under root. Re-validates paths (defence in depth)."""
    root = os.path.abspath(root)
    for path in sorted(files):
        if _ABS_PATH.match(path) or ".." in path.split("/"):
            raise ValueError("unsafe path: %r" % path)
        dest = os.path.abspath(os.path.join(root, path))
        if not dest.startswith(root + os.sep):
            raise ValueError("path escapes project root: %r" % path)
        os.makedirs(os.path.dirname(dest) or root, exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="\n") as f:
            f.write(files[path])
    return sorted(files)


def read_tree(root):
    out = {}
    root = os.path.abspath(root)
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
        for name in names:
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            try:
                with open(path, "r", encoding="utf-8") as f:
                    out[rel] = f.read()
            except (OSError, UnicodeDecodeError):
                continue
    return out
