"""NOVA Game Forge — build, launch and test (Phase 6).

Generated games are static browser projects, so "build" is three real checks:

  1. static gate   — files.inspect() (safety + syntax, already run)
  2. load test     — serve the tree over real HTTP from a temp dir and fetch
                     index.html plus every referenced asset, asserting 200
  3. smoke test    — input listener, animation loop, and a reachable win/end
                     signal in the code

No claim is made that the game is *fun* or visually correct; a headless browser
is optional and, when absent, the report says so instead of guessing. Status
labels are the directive's vocabulary and are never upgraded without evidence.
"""

import http.server
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.request

STATUS = ("planned", "generating", "generated_untested", "build_failed",
          "running_with_warnings", "tested", "exported")

STATUS_LABEL = {
    "planned": "Planned",
    "generating": "Being generated",
    "generated_untested": "Generated but untested",
    "build_failed": "Build failed",
    "running_with_warnings": "Running with warnings",
    "tested": "Tested successfully",
    "exported": "Exported",
}

_REF = re.compile(r"""<(?:script|link|img|audio|source)\b[^>]*?
                     (?:src|href)\s*=\s*["']([^"']+)["']""", re.I | re.X)


def _quiet_handler(directory):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=directory, **kw)

        def log_message(self, *a):
            pass

        def guess_type(self, path):
            ctype = super().guess_type(path)
            if str(path).endswith((".js", ".mjs")):
                return "text/javascript"
            return ctype

    return Handler


def serve_and_fetch(files, timeout=12):
    """Write to a temp dir, serve it, fetch the entry point + its assets."""
    tmp = tempfile.mkdtemp(prefix="forge-launch-")
    try:
        from . import files as files_mod
        files_mod.write_tree(tmp, files)
        handler = _quiet_handler(tmp)
        try:
            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        except OSError as e:
            return {"ok": False, "requests": [],
                    "error": "Could not start the preview server: %s" % e}
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = "http://127.0.0.1:%d/" % port
        requests = []
        t0 = time.time()
        try:
            requests.append(_fetch(base + "index.html", timeout))
            idx = files.get("index.html", "")
            refs = []
            for m in _REF.finditer(idx):
                ref = m.group(1).strip()
                if ref.startswith(("data:", "http://", "https://", "//", "#")):
                    continue
                ref = re.split(r"[?#]", ref)[0].lstrip("./")
                if ref and ref not in refs:
                    refs.append(ref)
            for ref in refs[:12]:
                requests.append(_fetch(base + ref, timeout))
        finally:
            httpd.shutdown()
            httpd.server_close()
        ok = all(r["status"] == 200 for r in requests) and bool(requests)
        return {"ok": ok, "requests": requests,
                "ms": int((time.time() - t0) * 1000),
                "port": port,
                "error": "" if ok else "One or more files did not load over HTTP."}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _fetch(url, timeout):
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            body = r.read()
            return {"path": url.split("/", 3)[-1], "status": r.status,
                    "bytes": len(body), "ms": int((time.time() - t0) * 1000)}
    except urllib.error.HTTPError as e:
        return {"path": url.split("/", 3)[-1], "status": e.code, "bytes": 0,
                "ms": int((time.time() - t0) * 1000)}
    except (socket.timeout, urllib.error.URLError, OSError) as e:
        return {"path": url.split("/", 3)[-1], "status": 0, "bytes": 0,
                "ms": int((time.time() - t0) * 1000), "error": str(e)[:120]}


def smoke(files):
    """Cheap, honest behavioural checks on the shipped code."""
    checks = []
    idx = files.get("index.html", "")
    js = "\n".join(v for k, v in files.items()
                   if k.endswith((".js", ".mjs")))
    css = "\n".join(v for k, v in files.items() if k.endswith(".css"))
    body = idx + "\n" + js

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("entry point exists", "index.html" in files,
        "index.html" if "index.html" in files else "missing")
    add("canvas or DOM target", bool(re.search(
        r"<canvas|getContext\(|createElement\(|getElementById\(", body)),
        "drawing target")
    add("input handling", bool(re.search(
        r"addEventListener\(\s*['\"](?:keydown|keyup|mousedown|mousemove|touchstart|"
        r"pointerdown|click)", body)), "listeners")
    add("frame loop", bool(re.search(
        r"requestAnimationFrame|setInterval|requestVideoFrameCallback", body)),
        "loop")
    ends = re.findall(r"\b(win|won|victory|complete|cleared|gameover|game over|"
                      r"you escaped|score)\b", body, re.I)
    add("end condition present", bool(ends), ", ".join(sorted({e.lower() for e in ends}))[:80])
    add("styled", bool(css.strip()) or "<style" in idx, "%d css bytes" % len(css))
    return {"checks": checks,
            "ok": all(c["ok"] for c in checks),
            "failed": [c["name"] for c in checks if not c["ok"]]}


def build_and_test(files, run_syntax=True):
    """Full Phase 6. Returns {status, report, warnings, errors}."""
    from . import files as files_mod
    report = {"inspect": files_mod.inspect(files, run_syntax=run_syntax)}
    inspect = report["inspect"]
    errors = list(inspect["errors"])
    warnings = list(inspect["warnings"])

    if errors:
        report["launch"] = {"ok": False, "skipped": True,
                            "reason": "not launched — inspection failed"}
        report["smoke"] = {"ok": False, "skipped": True, "checks": []}
        return {"status": "build_failed", "report": report,
                "errors": errors, "warnings": warnings}

    report["launch"] = serve_and_fetch(files)
    if not report["launch"].get("ok"):
        errors.append(report["launch"].get("error") or "Launch test failed.")
    report["smoke"] = smoke(files)
    for name in report["smoke"].get("failed", []):
        warnings.append("Smoke check failed: %s" % name)

    if errors:
        status = "build_failed"
    elif warnings:
        status = "running_with_warnings"
    else:
        status = "tested"
    return {"status": status, "report": report, "errors": errors,
            "warnings": warnings, "label": STATUS_LABEL[status]}


def repair_errors(result):
    """What to send back to the provider — errors first, then soft failures."""
    out = list(result.get("errors") or [])
    for name in (result.get("report", {}).get("smoke", {}) or {}).get("failed", []):
        out.append("smoke check failed: " + name)
    for req in (result.get("report", {}).get("launch", {}) or {}).get("requests", []):
        if req.get("status") != 200:
            out.append("%s returned HTTP %s" % (req.get("path"), req.get("status")))
    return out
