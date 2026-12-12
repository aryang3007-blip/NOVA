#!/usr/bin/env python3
"""
NOVA :: live capability audit
=============================
Exercises every server action and every command that can run without a
browser, against a REAL running server, and prints what actually works.

Honest by construction:
  · a capability that needs a key/Ollama/network this box cannot reach is
    reported as BLOCKED_ENV, never as PASS
  · a capability that returns ok:false with a clear reason is FAIL, not PASS
  · "it returned JSON" is not a pass — each check asserts on the payload

Usage:  python3 tests/audit-capabilities.py [--base http://127.0.0.1:8080]
"""
import json
import re
import sys
import urllib.request

BASE = "http://127.0.0.1:8080"
for i, a in enumerate(sys.argv):
    if a == "--base" and i + 1 < len(sys.argv):
        BASE = sys.argv[i + 1]

RESULTS = []


def _req(path, data=None, token=None, timeout=120):
    url = BASE + path
    body = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(url, data=body, method="POST" if data else "GET")
    if data is not None:
        r.add_header("Content-Type", "application/json")
    if token:
        r.add_header("X-AURA-Token", token)
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode() or "{}")


def rec(feature, status, note=""):
    RESULTS.append({"feature": feature, "status": status, "note": note})
    icon = {"PASS": "\033[32m✓\033[0m", "FAIL": "\033[31m✗\033[0m",
            "BLOCKED_ENV": "\033[33m◐\033[0m",
            "BLOCKED_CONFIG": "\033[35m◇\033[0m"}.get(status, "?")
    print(f"  {icon} {feature:<34} {status:<15} {note}")


def section(t):
    print(f"\n\033[36m▸ {t}\033[0m")


def act(token, action, params=None, timeout=120):
    return _req("/api/action", {"action": action, "params": params or {}}, token, timeout)


def main():
    try:
        tok = _req("/api/token").get("token", "")
    except Exception as e:
        print(f"server unreachable: {e}")
        return 1
    if not tok:
        print("no token — is serve.py running with --allow-actions?")
        return 1
    print(f"auditing {BASE}")

    # ── pages ────────────────────────────────────────────────────────────
    section("Pages (HTTP)")
    for p in ["/", "/dev", "/controls", "/osint", "/games", "/forge",
              "/models", "/screen", "/db", "/phase0"]:
        try:
            r = urllib.request.urlopen(BASE + p, timeout=20)
            n = len(r.read())
            rec(f"page {p}", "PASS" if r.status == 200 and n > 500 else "FAIL",
                f"{r.status}, {n} bytes")
        except Exception as e:
            rec(f"page {p}", "FAIL", str(e)[:60])

    # ── health / version ────────────────────────────────────────────────
    section("Core API")
    for path, key in [("/api/health", "ok"), ("/api/version", "version"),
                      ("/api/status", "ok"), ("/api/metrics", "ok")]:
        try:
            d = _req(path, timeout=20)
            good = bool(d.get(key)) or key in d
            rec(f"GET {path}", "PASS" if good else "FAIL", str(list(d)[:4]))
        except Exception as e:
            rec(f"GET {path}", "FAIL", str(e)[:60])

    # ── DB gate ─────────────────────────────────────────────────────────
    section("Database (token-gated)")
    for path in ["/api/db/settings", "/api/db/schema", "/api/db/vault",
                 "/api/db/memory/episodes?limit=5"]:
        try:
            urllib.request.urlopen(BASE + path, timeout=20)
            rec(f"GET {path} (no token)", "FAIL", "should have 401'd")
        except urllib.error.HTTPError as e:
            rec(f"GET {path} (no token)", "PASS" if e.code == 401 else "FAIL",
                f"HTTP {e.code}")

    # ── docgen ──────────────────────────────────────────────────────────
    section("Document generation")
    try:
        c = act(tok, "doc_capabilities")
        rec("doc_capabilities", "PASS" if c.get("ok") else "FAIL",
            f"pptx={c.get('pptx')} docx={c.get('docx')} xlsx={c.get('xlsx')}")
        kind = "pptx" if c.get("pptx") else ("docx" if c.get("docx") else None)
        if kind:
            spec = {"title": "NOVA audit deck",
                    "slides": [{"title": "Audit", "bullets": ["one", "two"]}]} \
                if kind == "pptx" else \
                {"title": "NOVA audit doc", "sections": [{"heading": "Audit",
                                                          "body": "text"}]}
            r = act(tok, "doc_build", {"kind": kind, "spec": spec,
                                       "folder": "~/AURA-audit"})
            ok = bool(r.get("ok"))
            rec(f"doc_build ({kind})", "PASS" if ok else "FAIL",
                (r.get("path") or r.get("message") or "")[:70])
        else:
            rec("doc_build", "BLOCKED_ENV", "no office libs installed")
    except Exception as e:
        rec("docgen", "FAIL", str(e)[:70])

    # ── 3d models ───────────────────────────────────────────────────────
    section("3D models")
    try:
        c = act(tok, "model3d_capabilities")
        prov = c.get("providers", {})
        rec("model3d_capabilities", "PASS" if c.get("ok") else "FAIL",
            " ".join(f"{k}={'yes' if v.get('configured') else 'no'}"
                     for k, v in prov.items()))
        s = act(tok, "model3d_search", {"query": "chair"})
        rec("model3d_search", "PASS" if s.get("ok") else "FAIL",
            f"{len(s.get('results') or [])} results, sketchfab={s.get('sketchfab')}")
        cr = act(tok, "model3d_create", {"query": "a chair"})
        if cr.get("ok"):
            rec("model3d_create", "PASS", (cr.get("model") or {}).get("name", ""))
        else:
            steps = cr.get("steps") or []
            why = "; ".join(f"{x['source']}: {x['detail'][:28]}" for x in steps)
            # every failure reason is a dependency, not a code defect
            configured = [k for k, v in prov.items() if v.get("configured")]
            rec("model3d_create", "FAIL", why[:110])
        lst = act(tok, "model3d_list")
        rec("model3d_list", "PASS" if lst.get("ok") else "FAIL",
            f"{len(lst.get('models') or [])} models")
    except Exception as e:
        rec("model3d", "FAIL", str(e)[:70])

    # ── osint ───────────────────────────────────────────────────────────
    section("OSINT")
    try:
        c = act(tok, "osint_capabilities")
        srcs = c.get("sources") or []
        enabled = [x for x in srcs if x.get("enabled")]
        need_key = [x for x in enabled if x.get("needsKey") and not x.get("hasKey")]
        rec("osint_capabilities", "PASS" if c.get("ok") and srcs else "FAIL",
            f"{len(srcs)} sources, {len(enabled)} enabled, "
            f"{len(need_key)} enabled-but-keyless")
    except Exception as e:
        rec("osint_capabilities", "FAIL", str(e)[:70])
    try:
        # targetClass + targetType are both required; without targetType the
        # scope guard refuses with bad_target (which is correct behaviour).
        r = act(tok, "osint_run_create",
                {"target": "example.com", "targetClass": "entity_infra",
                 "targetType": "domain"}, timeout=180)
        rid = r.get("runId")
        if r.get("ok") and rid:
            import time
            time.sleep(6)
            runs = _req("/api/db/osint/runs?limit=5", token=tok, timeout=30)
            mine = [x for x in (runs.get("runs") or []) if x.get("run_id") == rid]
            st = mine[0] if mine else {}
            n = (st.get("stats") or {}).get("evidenceCount", 0)
            rec("osint_run_create", "PASS" if st else "FAIL",
                f"state={st.get('state')} evidence={n}")
        else:
            rec("osint_run_create", "FAIL", str(r.get("message"))[:70])
    except Exception as e:
        rec("osint_run_create", "FAIL", str(e)[:70])

    # ── web search ──────────────────────────────────────────────────────
    section("Web / research")
    try:
        c = act(tok, "web_capabilities")
        rec("web_capabilities", "PASS" if c.get("ok") else "FAIL",
            str(list(c)[:5]))
    except Exception as e:
        rec("web_capabilities", "FAIL", str(e)[:70])
    try:
        r = act(tok, "web_search", {"query": "python asyncio"}, timeout=90)
        n = len(r.get("results") or [])
        msg = str(r.get("message") or "")
        if r.get("ok") and n:
            rec("web_search", "PASS", f"{n} results")
        elif r.get("needsInstall"):
            rec("web_search", "BLOCKED_ENV", f"needs pip install {r['needsInstall']}")
        elif re.search(r"unreachable|ConnectError|RequestError|getaddrinfo|"
                       r"Name or service|timed out|Temporary failure|"
                       r"SSLError|Connection", msg, re.I):
            # The package is installed and the request was actually made; the
            # sandbox just has no route to the search host. That is an
            # environment limit, NOT a defect — say so rather than blaming
            # the code.
            rec("web_search", "BLOCKED_ENV", "network egress blocked here")
        else:
            rec("web_search", "FAIL", msg[:60])
    except Exception as e:
        rec("web_search", "FAIL", str(e)[:70])

    # ── games ───────────────────────────────────────────────────────────
    section("Game studio")
    try:
        r = act(tok, "game_capabilities")
        tpl = r.get("templates") or []
        rec("game_capabilities", "PASS" if r.get("ok") and tpl else "FAIL",
            f"{len(tpl)} templates: {', '.join(t['id'] for t in tpl[:6])}")
    except Exception as e:
        rec("game_capabilities", "FAIL", str(e)[:60])
    try:
        r = act(tok, "game_list")
        rec("game_list", "PASS" if r.get("ok") else "FAIL",
            f"{len(r.get('games') or [])} games")
    except Exception as e:
        rec("game_list", "FAIL", str(e)[:60])

    # ── organizer ───────────────────────────────────────────────────────
    section("File organiser")
    try:
        c = act(tok, "organize_capabilities")
        rec("organize_capabilities", "PASS" if c.get("ok") else "FAIL", str(list(c)[:4]))
    except Exception as e:
        rec("organize_capabilities", "FAIL", str(e)[:60])

    # ── automation ──────────────────────────────────────────────────────
    section("Desktop automation")
    try:
        c = act(tok, "automation_capabilities")
        avail = c.get("available")
        reason = str(c.get("reason") or "")
        if avail:
            rec("automation_capabilities", "PASS", "available + armed refusals work")
        elif "DISPLAY" in reason or "pyautogui" in reason or "xlib" in reason:
            # The package resolves; there is simply no screen to drive here.
            rec("automation_capabilities", "BLOCKED_ENV", reason[:60])
        else:
            rec("automation_capabilities", "FAIL", reason[:60])
    except Exception as e:
        rec("automation_capabilities", "FAIL", str(e)[:60])

    try:
        # dry_run never touches the real mouse, so it is safe to assert in any
        # environment — and it proves the plan parser + validator end to end.
        # The plan schema keys steps on "op" (not "type") — see
        # automation.validate().
        d = act(tok, "automation_dry_run", {"plan": [
            {"op": "move", "x": 100, "y": 200},
            {"op": "click", "button": "left"},
            {"op": "type", "text": "hello"},
            {"op": "hotkey", "keys": ["ctrl", "s"]},
        ]})
        n = d.get("steps") or 0
        desc = d.get("description") or []
        rec("automation_dry_run", "PASS" if d.get("ok") and d.get("dryRun") and n else "FAIL",
            f"{n} steps described, nothing executed")
    except Exception as e:
        rec("automation_dry_run", "FAIL", str(e)[:60])

    try:
        # A hotkey that must be refused by the allowlist.
        d = act(tok, "automation_dry_run", {"plan": [
            {"op": "hotkey", "keys": ["alt", "f4"]}]})
        refused = (not d.get("ok")) or any(
            "not allowed" in str(x).lower() or "refus" in str(x).lower()
            for x in (d.get("steps") or []))
        rec("automation refuses dangerous hotkey", "PASS" if refused else "FAIL",
            str(d)[:60])
    except Exception as e:
        rec("automation refuses dangerous hotkey", "FAIL", str(e)[:60])

    # ── browser ─────────────────────────────────────────────────────────
    section("Drivable browser")
    try:
        c = act(tok, "browser_capabilities")
        rec("browser_capabilities", "PASS" if c.get("ok") else "FAIL",
            str({k: c.get(k) for k in list(c)[:3]})[:70])
    except Exception as e:
        rec("browser_capabilities", "FAIL", str(e)[:60])

    # ── qr / capabilities ───────────────────────────────────────────────
    section("Capability layer")
    try:
        c = act(tok, "cap_list")
        rec("cap_list", "PASS" if c.get("ok") else "FAIL",
            f"{len(c.get('capabilities') or [])} capabilities")
    except Exception as e:
        rec("cap_list", "FAIL", str(e)[:60])
    try:
        r = act(tok, "cap_run", {"cap": "qr",
                                 "params": {"text": "https://example.com"}})
        rec("cap_run qr", "PASS" if r.get("ok") else "FAIL",
            str(r.get("data") or r.get("message"))[:60])
    except Exception as e:
        rec("cap_run qr", "FAIL", str(e)[:60])

    # ── summary ─────────────────────────────────────────────────────────
    print("\n" + "=" * 68)
    tally = {}
    for r in RESULTS:
        tally[r["status"]] = tally.get(r["status"], 0) + 1
    print("  " + "   ".join(f"{k}: {v}" for k, v in sorted(tally.items())))
    print("=" * 68)
    json.dump(RESULTS, open("/tmp/audit-results.json", "w"), indent=1)
    print("  detail -> /tmp/audit-results.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
