#!/usr/bin/env python3
"""
AURA :: conversation history ordering regression
================================================
`get_messages()` used to run `ORDER BY created_at ASC LIMIT ?`, i.e. it took
the OLDEST messages. Any conversation longer than the limit therefore showed
stale history and silently hid the latest turns.

This suite proves the ordering rule on a temporary database:
  * the newest `limit` messages are returned (not the oldest),
  * they come back in ascending order,
  * pinned / edited / deleted state survives a round-trip,
  * `get_conversation_window()` keeps the newest turns.

Run:  python3 tests/test-history-order.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["AURA_DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="aura_hist_"), "aura.db")
sys.path.insert(0, ROOT)

from persistence.db import DatabaseManager          # noqa: E402
from persistence.migrations.runner import MigrationRunner  # noqa: E402

PASS = 0
FAIL = 0
FAILURES = []


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  \u2713 {name}")
    else:
        FAIL += 1
        FAILURES.append(name)
        print(f"  \u2717 {name}  {detail}")


def main():
    mgr = DatabaseManager()
    MigrationRunner(mgr).run_pending()
    from persistence.repositories import memory_repo as mr

    print("\n\u25b8 ORDERING")
    for i in range(400):
        mr.add_message(role="user" if i % 2 == 0 else "assistant",
                       content="m%03d" % i, session_id="s1")
    got = mr.get_messages(session_id="s1", limit=160)
    contents = [m["content"] for m in got]
    check("returns exactly `limit` messages", len(got) == 160, f"got {len(got)}")
    check("returns the NEWEST window, not the oldest",
          contents[0] == "m240" and contents[-1] == "m399",
          f"first={contents[0]} last={contents[-1]}")
    check("the oldest message is excluded", "m000" not in contents)
    check("returns them in ascending order", contents == sorted(contents))

    got_all = mr.get_messages(limit=160)
    check("the no-session query has the same rule",
          [m["content"] for m in got_all][-1] == "m399",
          f"last={[m['content'] for m in got_all][-1] if got_all else 'none'}")

    print("\n\u25b8 OVERFLOW / LIMITS")
    few = mr.get_messages(session_id="s1", limit=5)
    check("a small limit returns the last 5 in order",
          [m["content"] for m in few] == ["m395", "m396", "m397", "m398", "m399"],
          str([m["content"] for m in few]))
    check("a limit larger than the table returns everything", len(mr.get_messages(session_id="s1", limit=9999)) == 400)

    print("\n\u25b8 WINDOW + MUTATIONS PERSIST")
    win = mr.get_conversation_window(max_turns=3)
    check("the window holds the newest turns", win and win[-1]["content"] == "m399", str(win[-3:])[:160])

    first_id = mr.get_messages(session_id="s1", limit=1)[0]["id"]
    check("pin persists", mr.set_pinned(first_id, True) is True)
    check("the pin is readable back",
          any(m["id"] == first_id and m["pinned"] for m in mr.get_messages(session_id="s1", limit=160)))
    check("edit persists", mr.edit_message(first_id, "EDITED-CONTENT") is True)
    check("the edit is readable back",
          any(m["content"] == "EDITED-CONTENT" for m in mr.get_messages(session_id="s1", limit=160)))
    check("delete persists", mr.delete_message(first_id) is True)
    check("the deleted row is gone",
          not any(m["id"] == first_id for m in mr.get_messages(session_id="s1", limit=160)))

    print("\n" + "-" * 52)
    print(f"  PASS {PASS}   FAIL {FAIL}")
    if FAILURES:
        for f in FAILURES:
            print(f"  FAILED: {f}")
        return 1
    print("  HISTORY ORDERING: PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
