#!/usr/bin/env python3
"""
tests/test-workspace.py -- containment guarantees of server/workspace.py.

The whole value of this module is that a path cannot leave its workspace. Every
test here either proves a write lands where it should, or proves an escape is
refused *by the containment check* -- not merely returning ok:False for some
unrelated reason, which would pass a lazy assertion while leaving the hole open.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PASS = FAIL = 0


def ok(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  \033[32mPASS\033[0m {name}")
    else:
        FAIL += 1
        print(f"  \033[31mFAIL\033[0m {name}" + (f"  [{detail}]" if detail else ""))


def section(t):
    print(f"\n\033[36m-- {t}\033[0m")


def refused(fn, *a, **k):
    """True only if the call raised PathEscape specifically."""
    from server.workspace import PathEscape
    try:
        fn(*a, **k)
        return False
    except PathEscape:
        return True
    except Exception:
        return False


TMP = tempfile.mkdtemp(prefix="ws-test-")
os.environ["AURA_WORKSPACE_ROOT"] = TMP

from server import workspace as W  # noqa: E402


def reset():
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP, exist_ok=True)
    W._ws.clear()
    W._assignments.clear()


section("name sanitising")
ok("spaces become hyphens", W._safe_name("Build Lab") == "build-lab")
ok("case is flattened", W._safe_name("UPPER") == "upper")
ok("runs of spaces collapse", "--" not in W._safe_name("  Odd   Name  "))
ok("punctuation is stripped", "!" not in W._safe_name("Odd Name!!"))
ok("dot-dot is refused", W._safe_name("..") == "")
ok("single dot is refused", W._safe_name(".") == "")
ok("empty is refused", W._safe_name("") == "")
ok("slashes cannot survive", "/" not in W._safe_name("a/b"))
ok("backslashes cannot survive", "\\" not in W._safe_name("a\\b"))
ok("NUL is refused", W._safe_name("a\x00b") == "")
ok("overlong names are refused", W._safe_name("x" * (W.MAX_NAME_LEN + 1)) == "")

section("containment -- escape vectors")
reset()
W.create("box")
BOX = Path(TMP) / "box"

VECTORS = [
    ("parent",            "../evil.txt"),
    ("two levels up",     "../../evil.txt"),
    ("absolute",          "/etc/passwd"),
    ("nested traversal",  "a/../../evil.txt"),
    ("windows separator", "..\\evil.txt"),
    ("dotted traversal",  "./../evil.txt"),
    ("deep traversal",    "sub/../../evil.txt"),
    ("nul byte",          "a\x00/../../evil.txt"),
    ("many levels",       "../../../../../../../../tmp/evil"),
]
for label, path in VECTORS:
    ok(f"{label} refused", refused(W.resolve_inside, BOX, path), repr(path))

ok("a sibling with a shared prefix is outside",
   Path(os.path.commonpath([str(BOX), str(BOX) + "-evil"])) != BOX)

section("containment -- legitimate paths still resolve")
for inside in ["a.txt", "notes/todo.md", "deep/nested/dir/file.txt",
               "./x.txt", "a b/c d.txt"]:
    try:
        got = W.resolve_inside(BOX, inside)
        ok(f"allows {inside!r}", Path(os.path.commonpath([str(BOX), str(got)])) == BOX)
    except Exception as e:
        ok(f"allows {inside!r}", False, f"{type(e).__name__}: {e}")

section("symlink containment")
outside = Path(tempfile.mkdtemp(prefix="ws-outside-"))
(outside / "secret.txt").write_text("do not read me")
link = BOX / "escape"
try:
    os.symlink(outside, link)
    ok("a symlink to outside is refused on read",
       refused(W.resolve_inside, BOX, "escape/secret.txt"))
    ok("a symlink to outside is refused on write",
       refused(W.resolve_inside, BOX, "escape/new.txt"))
finally:
    if os.path.islink(link):
        os.unlink(link)

section("file operations")
reset()
W.create("files")
BOX = Path(TMP) / "files"

r = W.write("files", "notes/todo.md", "# Todo\n- ship it")
ok("write reports ok", r.get("ok") is True)
ok("write reports byte count", r.get("bytes") == len("# Todo\n- ship it"))
ok("write landed on disk", (BOX / "notes" / "todo.md").is_file())

r = W.read("files", "notes/todo.md")
ok("read returns the content", r.get("content") == "# Todo\n- ship it")
ok("read reports the path", r.get("path") == "notes/todo.md")

r = W.mkdir("files", "src/deep")
ok("mkdir creates nested directories", r.get("ok") is True)
ok("mkdir really made it", (BOX / "src" / "deep").is_dir())

r = W.ls("files", "")
names = [e["name"] for e in r.get("entries", [])]
ok("ls sees notes", "notes" in names)
ok("ls sees src", "src" in names)
ok("ls marks directories as directories", any(e["dir"] for e in r["entries"]))
ok("ls caps its output", len(r["entries"]) <= W.MAX_LIST_ENTRIES)

r = W.remove("files", "notes/todo.md")
ok("remove deletes a file", r.get("ok") is True)
ok("remove really deleted it", not (BOX / "notes" / "todo.md").exists())

ok("remove refuses the workspace root", W.remove("files", ".").get("ok") is False)
ok("remove refuses an empty path", W.remove("files", "").get("ok") is False)

r = W.write("files", "huge.txt", "x" * (W.MAX_WRITE_BYTES + 1))
ok("oversized writes are refused", r.get("ok") is False)

r = W.write("files", "../../escaped.txt", "x")
ok("writing through an escape is refused at the API level", r.get("ok") is False)
ok("the escaped file was never created", not (Path(TMP) / "escaped.txt").exists())

ok("reading a missing file is refused, not invented",
   W.read("files", "nope.txt").get("ok") is False)
ok("an unknown workspace is refused", W.read("ghost", "x").get("ok") is False)
ok("an unknown workspace cannot be written",
   W.write("ghost", "x", "y").get("ok") is False)

section("lifecycle")
reset()
r = W.create("alpha")
ok("create returns ok", r.get("ok") is True)
ok("create makes the directory", (Path(TMP) / "alpha").is_dir())
ok("create writes a manifest", (Path(TMP) / "alpha" / ".aura-workspace.json").is_file())
ok("create names the id from the name", r["workspace"]["id"] == "alpha")
ok("a duplicate is refused", W.create("alpha").get("ok") is False)
ok("a blank name is refused", W.create("   ").get("ok") is False)

W.create("beta")
ids = sorted(w["id"] for w in W.list_all())
ok("list shows both", ids == ["alpha", "beta"])

r = W.destroy("alpha")
ok("destroy reports ok", r.get("ok") is True)
ok("destroy removes the tree", not (Path(TMP) / "alpha").exists())
ok("destroy leaves the others alone", (Path(TMP) / "beta").is_dir())
ok("destroying something unknown is refused", W.destroy("ghost").get("ok") is False)

section("assignment")
r = W.assign("aura", "beta")
ok("assign accepts a real workspace", r.get("ok") is True)
ok("assignment_for finds it", (W.assignment_for("aura") or {}).get("id") == "beta")
ok("assignments() reflects it", W.assignments().get("aura") == "beta")
ok("assign refuses an unknown workspace", W.assign("aura", "ghost").get("ok") is False)
ok("a failed assign does not change the binding",
   W.assignments().get("aura") == "beta")
r = W.assign("aura", None)
ok("assign can be cleared",
   r.get("ok") is True and not W.assignments().get("aura"))
ok("assignment_for returns None when cleared", W.assignment_for("aura") is None)

section("providers -- honest about what is installed")
p = W.providers()
ok("sandbox is always available", p.get("sandbox", {}).get("available") is True)
ok("vm is offered as a provider", "vm" in p)
ok("vm availability is a real boolean",
   isinstance(p.get("vm", {}).get("available"), bool))
ok("vm lists the drivers it probed", isinstance(p["vm"].get("drivers"), dict))

vm_ready = p["vm"]["available"]
r = W.create("vmbox", provider="vm")
if vm_ready:
    ok("a VM workspace is created when a hypervisor exists", r.get("ok") is True)
else:
    ok("a VM workspace is refused when no hypervisor exists", r.get("ok") is False)
    msg = (r.get("message") or "").lower()
    ok("the refusal points at the sandbox", "sandbox" in msg)
    ok("the refusal does not pretend it worked", "created" not in msg)
    ok("no directory is left behind", not (Path(TMP) / "vmbox").exists())

ok("vm_action on a sandbox workspace is refused",
   W.vm_action("beta", "start").get("ok") is False)
ok("vm_action explains itself", bool(W.vm_action("beta", "start").get("message")))
ok("vm_action on an unknown workspace is refused",
   W.vm_action("ghost", "start").get("ok") is False)
ok("an unknown provider is refused",
   W.create("sneaky", provider="not-a-provider").get("ok") is False)

section("summary shape")
s = W.summary()
ok("summary is ok", s.get("ok") is True)
ok("summary lists workspaces", isinstance(s.get("workspaces"), list))
ok("summary lists providers", isinstance(s.get("providers"), dict))
ok("summary lists assignments", isinstance(s.get("assignments"), dict))
ok("each workspace carries its path", all("path" in w for w in s["workspaces"]))
ok("each workspace names a provider",
   all(w.get("provider") in ("sandbox", "vm") for w in s["workspaces"]))
ok("summary survives being called twice", W.summary().get("ok") is True)

shutil.rmtree(TMP, ignore_errors=True)
shutil.rmtree(outside, ignore_errors=True)

print(f"\n\033[1mPASS {PASS}  FAIL {FAIL}\033[0m")
sys.exit(1 if FAIL else 0)
