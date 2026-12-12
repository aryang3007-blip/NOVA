#!/usr/bin/env python3
"""AURA :: write STATUS.json from a run-all battery + print the loud verdict.

Called by tests/run-all.sh at the end of EVERY battery (green or red):

    python3 tests/write-status.py --pass 1200 --fail 0 --failed none
    python3 tests/write-status.py --pass 1198 --fail 2 --failed test-x test-y

Writes aura/STATUS.json and prints the FEATURE_STATUS line + verdict.
Exit code mirrors the verdict (0 = GREEN, 1 = RED).
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
AURA_ROOT = HERE.parent.parent
STATUS_PATH = AURA_ROOT / "STATUS.json"
VERSION_PATH = AURA_ROOT / "VERSION.json"

# What this tree claims to be. Updated by hand when a feature lands or moves;
# the test battery underneath is what keeps the claims honest.
FEATURES = {
    "wake": "service-v2 + python/porcupine/browser routing",
    "proactive": "4-rule notify engine (toast + optional voice)",
    "bridge": "ask/strict only (open removed)",
    "docgen": "core-owned outline pin (L1, registry+doc-agent share)",
    "ppt": "maintained",
}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pass", dest="n_pass", type=int, required=True)
    ap.add_argument("--fail", dest="n_fail", type=int, required=True)
    ap.add_argument("--failed", dest="failed_list", nargs="*", default=["none"],
                    help="failed suite names, or the single word 'none'")
    args = ap.parse_args(argv)

    failed_suites = [] if args.failed_list == ["none"] else list(args.failed_list)
    verdict = "GREEN" if (args.n_fail == 0 and not failed_suites) else "RED"

    payload = {
        "generated": datetime.datetime.now(datetime.timezone.utc)
                     .isoformat(timespec="seconds"),
        "verdict": verdict,
        "asserts": {"pass": args.n_pass, "fail": args.n_fail},
        "failed_suites": failed_suites,
        "features": FEATURES,
    }
    STATUS_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    # ── keep VERSION.json's assert count honest ──────────────────────────
    # /dev renders VERSION.json.assertions in a card headed ASSERTIONS. That
    # number was hand-maintained and had already drifted (4839 published while
    # the battery actually ran 4857), so the page stated a fact nobody
    # re-derived. The battery is the authority on how many assertions pass;
    # let it write the number instead of asking a human to remember.
    #
    # Deliberately only touches `assertions`: the release notes, codename and
    # version are editorial and must not be overwritten by a test run.
    try:
        ver = json.loads(VERSION_PATH.read_text(encoding="utf-8"))
        if ver.get("assertions") != args.n_pass:
            ver["assertions"] = args.n_pass
            VERSION_PATH.write_text(json.dumps(ver, indent=2, ensure_ascii=False) + "\n",
                                    encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print(f"[write-status] could not update VERSION.json assertions: {e}")

    feats = " | ".join(f"{k}={v}" for k, v in FEATURES.items())
    print(f"FEATURE_STATUS: {feats}")
    print(f"VERDICT: {verdict}  (PASS {args.n_pass}  FAIL {args.n_fail}  "
          f"suites failed: {len(failed_suites)}) -> {STATUS_PATH.name}")
    return 0 if verdict == "GREEN" else 1


if __name__ == "__main__":
    sys.exit(main())
