"""
AURA :: OSINT endpoint protection — platform AV orchestration.
===============================================================
We do NOT ship a signature engine. We orchestrate the platform's REAL
scanner (Windows Defender / ClamAV) over the quarantine directory and add
a passive hash-reputation lookup (bytes never uploaded). Absence of a
scanner is reported honestly and the file stays quarantined.
"""

import json
import os
import shutil
import subprocess
import sys

from server.osint import safefetch


def _defender_exe():
    if not sys.platform.startswith("win"):
        return None
    cands = []
    for env in ("ProgramFiles", "ProgramW6432"):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, "Windows Defender", "MpCmdRun.exe"))
    pf86 = os.environ.get("ProgramFiles(x86)")
    if pf86:
        cands.append(os.path.join(pf86, "Windows Defender", "MpCmdRun.exe"))
    for c in cands:
        if os.path.isfile(c):
            return c
    found = shutil.which("MpCmdRun.exe")
    return found


def platform_scanner():
    """('defender', exe) | ('clamscan', exe) | (None, None). Never raises."""
    try:
        exe = _defender_exe()
        if exe:
            return "defender", exe
    except Exception:
        pass
    try:
        exe = shutil.which("clamscan")
        if exe:
            return "clamscan", exe
    except Exception:
        pass
    return None, None


def scan_file(path):
    """Scan one quarantined file. Returns {engine, verdict, detail}.

    verdict: clean | threat | unknown | missing | error.
    """
    engine, exe = platform_scanner()
    if not engine:
        return {"engine": "none", "verdict": "missing",
                "detail": "no platform scanner found — file remains quarantined"}
    try:
        if engine == "defender":
            proc = subprocess.run(
                [exe, "-Scan", "-ScanType", "3", "-File", str(path)],
                capture_output=True, text=True, timeout=180)
            out = (proc.stdout or "") + (proc.stderr or "")
            low = out.lower()
            if "threat" in low and ("found" in low or "detected" in low):
                return {"engine": engine, "verdict": "threat",
                        "detail": out.strip()[:500]}
            if proc.returncode == 0:
                return {"engine": engine, "verdict": "clean",
                        "detail": (out.strip()[:300] or "Defender scan completed")}
            return {"engine": engine, "verdict": "unknown",
                    "detail": "exit %s: %s" % (proc.returncode, out.strip()[:300])}
        proc = subprocess.run([exe, "--no-summary", "-i", str(path)],
                              capture_output=True, text=True, timeout=180)
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()[:500]
        if proc.returncode == 0:
            return {"engine": engine, "verdict": "clean", "detail": out or "OK"}
        if proc.returncode == 1:
            return {"engine": engine, "verdict": "threat", "detail": out}
        return {"engine": engine, "verdict": "unknown",
                "detail": "exit %s: %s" % (proc.returncode, out)}
    except subprocess.TimeoutExpired:
        return {"engine": engine, "verdict": "unknown", "detail": "scan timed out"}
    except Exception as e:
        return {"engine": engine, "verdict": "error",
                "detail": "%s: %s" % (type(e).__name__, e)}


def hash_reputation(sha256):
    """Passive MalwareBazaar hash lookup. The artifact bytes NEVER leave.

    Returns {verdict: malicious|unknown, detail}. Any failure → unknown.
    """
    h = (sha256 or "").strip().lower()
    if len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
        return {"verdict": "unknown", "detail": "not a sha256"}
    try:
        resp = safefetch.post(
            "https://mb-api.abuse.ch/api/v1/",
            json.dumps({"query": "get_info", "hash": h}),
            content_type="application/json", max_bytes=65536, timeout_s=12)
        data = json.loads(resp["body"].decode("utf-8", "replace"))
    except Exception as e:
        return {"verdict": "unknown", "detail": "reputation lookup failed: %s" % e}
    if data.get("query_status") == "ok":
        sig = ""
        try:
            sig = (data.get("data") or [{}])[0].get("signature") or "malware sample"
        except Exception:
            sig = "malware sample"
        return {"verdict": "malicious",
                "detail": "listed by MalwareBazaar: %s" % sig}
    return {"verdict": "unknown", "detail": "hash not listed (not proof of clean)"}


def release(run_id, sha256, confirm=False):
    """Release a quarantined file to the exports folder — clean verdict +
    explicit per-file confirmation required. Returns a result dict."""
    h = (sha256 or "").strip().lower()
    if len(h) != 64:
        return {"ok": False, "code": "bad_hash", "message": "Not a SHA-256."}
    qdir = safefetch.quarantine_dir()
    cands = [f for f in os.listdir(qdir)
             if f.startswith("%s_%s_" % (run_id, h[:16]))] if os.path.isdir(qdir) else []
    if not cands:
        return {"ok": False, "code": "not_found",
                "message": "No quarantined file matches that run + hash."}
    src = os.path.join(qdir, sorted(cands)[0])
    verdict = scan_file(src)
    if verdict.get("verdict") == "threat":
        _audit(run_id, "release BLOCKED (AV threat): %s" % os.path.basename(src),
               {"sha256": h, "engine": verdict.get("engine")})
        return {"ok": False, "code": "av_blocked",
                "message": "Release blocked: scanner reports a threat. File stays quarantined."}
    rep = hash_reputation(h)
    if rep.get("verdict") == "malicious":
        _audit(run_id, "release BLOCKED (reputation): %s" % os.path.basename(src),
               {"sha256": h})
        return {"ok": False, "code": "av_blocked",
                "message": "Release blocked: hash is listed as malware. File stays quarantined."}
    if not confirm:
        return {"ok": False, "code": "confirm_required",
                "message": "Releasing %s (AV: %s). Re-run with confirm=true to release."
                           % (os.path.basename(src), verdict.get("verdict"))}
    dest_dir = os.path.join(os.path.expanduser("~"), "Documents", "AURA", "osint-exports")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, "released-%s-%s" % (h[:8], os.path.basename(src).split("_", 2)[-1]))
    try:
        shutil.copyfile(src, dest)
    except Exception as e:
        return {"ok": False, "code": "io_error", "message": "Copy failed: %s" % e}
    _audit(run_id, "released from quarantine: %s" % os.path.basename(dest), {"sha256": h})
    return {"ok": True, "path": dest, "sha256": h, "av": verdict.get("verdict")}


def _audit(run_id, summary, detail):
    try:
        from persistence.repositories import osint_repo
        osint_repo.audit_append(kind="quarantine", run_id=run_id,
                                summary=summary, detail=detail or {})
    except Exception:
        pass
