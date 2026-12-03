#!/usr/bin/env python3
"""
AURA :: chat session persistence tests
======================================
The chat index and per-session messages must round-trip through SQLite:
deleting a chat deletes its rows, sessions never leak into each other,
and message upserts are idempotent by id.

    python3 tests/test-memory-sessions.py

Runs against its OWN temp SQLite DB (AURA_DB_PATH set before imports).
"""
import os
import sys
import tempfile
from pathlib import Path

_TMP = tempfile.mkdtemp(prefix="aura-sessions-test-")
os.environ["AURA_DB_PATH"] = os.path.join(_TMP, "sessions.db")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from persistence import db_manager                  # noqa: E402
db_manager.initialize()
from persistence import api as persistence_api      # noqa: E402
from persistence.repositories import memory_repo    # noqa: E402

H = persistence_api.PersistenceAPIHandler

P, F = [], []


def ok(name, cond, detail=""):
    (P if cond else F).append(name)
    if not cond:
        print(f"FAIL: {name} {detail}")


IDX = {"activeId": "s1", "chats": {
    "s1": {"id": "s1", "title": "hello", "count": 2},
    "s2": {"id": "s2", "title": "other", "count": 1},
}}

# 1. index round-trip
r, code = H.handle_get("/api/db/memory/sessions", {})
ok("index starts absent", r["ok"] and r["index"] is None and code == 200, r)
r, code = H.handle_post("/api/db/memory/sessions", {"index": IDX})
ok("index saves", r["ok"] and code == 200, r)
r, code = H.handle_get("/api/db/memory/sessions", {})
ok("index round-trips", r["index"] == IDX, r.get("index"))

# 2. invalid shapes rejected, stored index untouched
r, code = H.handle_post("/api/db/memory/sessions", {"index": [1, 2]})
ok("list index rejected", not r["ok"] and code == 400, r)
r, code = H.handle_post("/api/db/memory/sessions", {"index": {"activeId": "x"}})
ok("missing chats rejected", not r["ok"] and code == 400, r)
r, _ = H.handle_get("/api/db/memory/sessions", {})
ok("rejected writes change nothing", r["index"] == IDX)

# 3. sessions are isolated
H.handle_post("/api/db/memory/conversation",
              {"role": "user", "content": "one", "sessionId": "s1", "id": "m1"})
H.handle_post("/api/db/memory/conversation",
              {"role": "user", "content": "two", "sessionId": "s2", "id": "m2"})
r, _ = H.handle_get("/api/db/memory/conversation", {"session": ["s1"]})
ok("s1 holds its own message",
   len(r["messages"]) == 1 and r["messages"][0]["content"] == "one", r["messages"])
r, _ = H.handle_get("/api/db/memory/conversation", {"session": ["s2"]})
ok("s2 holds its own message",
   len(r["messages"]) == 1 and r["messages"][0]["content"] == "two", r["messages"])

# 4. deleting one session leaves the other alone
r, code = H.handle_delete("/api/db/memory/conversation", {"session": ["s1"]}, {})
ok("delete s1 ok", r["ok"] and code == 200, r)
r, _ = H.handle_get("/api/db/memory/conversation", {"session": ["s1"]})
ok("s1 rows gone", r["messages"] == [], r["messages"])
r, _ = H.handle_get("/api/db/memory/conversation", {"session": ["s2"]})
ok("s2 rows survive", len(r["messages"]) == 1, r["messages"])

# 5. upsert by id: re-saving the same id updates, never duplicates
H.handle_post("/api/db/memory/conversation",
              {"role": "user", "content": "two EDITED", "sessionId": "s2", "id": "m2"})
r, _ = H.handle_get("/api/db/memory/conversation", {"session": ["s2"]})
ok("same id updates in place",
   len(r["messages"]) == 1 and r["messages"][0]["content"] == "two EDITED",
   r["messages"])

# 6. repo-level clear of one session
memory_repo.add_message("user", "x", session_id="s3", msg_id="m3")
ok("clear s3 only", memory_repo.clear_conversation(session_id="s3") is True)
ok("s3 empty", memory_repo.get_messages(session_id="s3") == [])
ok("s2 still there", len(memory_repo.get_messages(session_id="s2")) == 1)

# 7. index delete
r, code = H.handle_delete("/api/db/memory/sessions", {}, {})
ok("index delete ok", r["ok"] and code == 200, r)
r, _ = H.handle_get("/api/db/memory/sessions", {})
ok("index gone", r["index"] is None, r)

print(f"test-memory-sessions: {len(P)} passed, {len(F)} failed")
sys.exit(1 if F else 0)
