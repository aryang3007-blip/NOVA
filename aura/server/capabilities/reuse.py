"""Capabilities that reuse existing backends instead of rebuilding them.

All calls go through bridge.dispatch() (same jail, same gates, same
behaviour as the chat commands) or devices.send_action() for phones —
then reshape the result into capability markdown.
"""

FAIL = lambda code, message: {"ok": False, "code": code, "message": message}  # noqa: E731


def _dispatch(action, params=None):
    from server import bridge
    return bridge.dispatch(action, params or {})


def sysinfo(params):
    detail = str(params.get("detail", "full")).strip().lower()
    base = _dispatch("system_info")
    if not base.get("ok"):
        return FAIL("backend", base.get("message", "system_info failed."))
    mem = disk = None
    try:
        import psutil
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
    except Exception:
        pass
    lines = ["🖥️ **%s** (%s %s, %s)" % (
        base.get("hostname", "?"), base.get("os", "?"),
        base.get("release", ""), base.get("machine", "")),
        "• CPUs: %s · Python %s" % (base.get("cpus", "?"), base.get("python", "?"))]
    if mem is not None:
        lines.append("• RAM: %.1f / %.1f GB used (%d%%)" % (
            (mem.total - mem.available) / 1e9, mem.total / 1e9, mem.percent))
    elif detail != "brief":
        lines.append("• RAM: install `psutil` for live memory stats")
    if disk is not None:
        lines.append("• Disk /: %.1f / %.1f GB used (%d%%)" % (
            disk.used / 1e9, disk.total / 1e9, disk.percent))
    data = dict(base)
    if mem is not None:
        data["ram"] = {"total": mem.total, "available": mem.available,
                       "percent": mem.percent}
    if disk is not None:
        data["disk"] = {"total": disk.total, "used": disk.used,
                        "percent": disk.percent}
    return {"ok": True, "data": data, "markdown": "\n".join(lines)}


def screenshot(params):
    r = _dispatch("screenshot")
    if not r.get("ok"):
        return FAIL("backend", r.get("message", "Screenshot failed."))
    return {"ok": True, "data": {"path": r.get("path")},
            "markdown": "📸 Screenshot saved: `%s`" % r.get("path")}


def files_list(params):
    path = params.get("path") or "~"
    r = _dispatch("list_directory", {"target": path})
    if not r.get("ok"):
        return FAIL("backend", r.get("message", "Can't list that folder."))
    entries = r.get("entries") or r.get("items") or []
    if not entries:
        return {"ok": True, "data": {"path": path, "entries": []},
                "markdown": "📁 `%s` is empty." % path}
    lines = ["📁 `%s` (%d):" % (r.get("path", path), len(entries))]
    for e in entries[:40]:
        if isinstance(e, dict):
            name = e.get("name", "?")
            mark = "/" if e.get("isDir") or e.get("type") == "dir" else ""
        else:
            name, mark = str(e), ""
        lines.append("• %s%s" % (name, mark))
    if len(entries) > 40:
        lines.append("…and %d more." % (len(entries) - 40))
    return {"ok": True, "data": {"path": path, "entries": entries},
            "markdown": "\n".join(lines)}


def files_find(params):
    q = " ".join(str(params.get("name", "")).split()).lower()
    if not q:
        return FAIL("need_name", "Find what? “Find resume.pdf in Documents”.")
    root = params.get("path") or "~"
    seen, hits, queue = 0, [], [(root, 0)]
    while queue and len(hits) < 20 and seen < 2000:
        cur, depth = queue.pop(0)
        r = _dispatch("list_directory", {"target": cur})
        if not r.get("ok"):
            if cur == root:
                return FAIL("backend", r.get("message", "Can't search there."))
            continue
        for e in r.get("entries") or []:
            seen += 1
            name = e.get("name", "") if isinstance(e, dict) else str(e)
            is_dir = (e.get("isDir") or e.get("type") == "dir") if isinstance(e, dict) else False
            full = (e.get("path") or "/".join([cur.rstrip("/"), name])) if isinstance(e, dict) else name
            if q in name.lower():
                hits.append(full)
            if is_dir and depth < 5 and len(hits) < 20:
                queue.append((full, depth + 1))
    if not hits:
        return {"ok": True, "data": {"hits": []},
                "markdown": "🔍 No match for “%s” under `%s` (searched %d entries)." % (
                    params.get("name"), root, seen)}
    return {"ok": True, "data": {"hits": hits},
            "markdown": "🔍 Found %d:\n%s" % (
                len(hits), "\n".join("• `%s`" % h for h in hits))}


def files_read(params):
    r = _dispatch("read_file", {"target": params.get("path"),
                                "maxBytes": params.get("maxBytes", 4000)})
    if not r.get("ok"):
        return FAIL("backend", r.get("message", "Can't read that file."))
    text = r.get("content", "") or ""
    if len(text) > 2000:
        text = text[:2000] + "\n…(truncated)"
    return {"ok": True, "data": {"path": params.get("path")},
            "markdown": "📄 `%s`:\n```\n%s\n```" % (params.get("path"), text)}


def files_organize(params):
    folder = params.get("folder") or params.get("path") or "Downloads"
    step = str(params.get("step", "plan")).strip().lower()
    if step == "undo":
        r = _dispatch("organize_undo", {"target": folder})
        if not r.get("ok"):
            return FAIL("backend", r.get("message", "Nothing to undo."))
        n = r.get("restored", r.get("moved", "?"))
        return {"ok": True, "data": r,
                "markdown": "↩️ Undone — %s file(s) put back in `%s`." % (n, folder)}
    if step == "apply":
        token = params.get("token")
        if not token:
            return FAIL("need_plan", "Say “organize %s” first to preview, then confirm." % folder)
        r = _dispatch("organize_apply", {"target": folder, "token": token})
        if not r.get("ok"):
            if r.get("needsPlan"):
                return FAIL("need_plan", "That preview expired — say “organize %s” again." % folder)
            return FAIL("backend", r.get("message", "Couldn't apply."))
        failed = r.get("failed") or []
        tail = "" if not failed else " (%d failed)" % len(failed)
        return {"ok": True, "data": r,
                "markdown": "🗂️ Organized **%s** file(s)%s. “Undo organize” puts them back." % (
                    r.get("moved", "?"), tail)}
    r = _dispatch("organize_plan", {"target": folder})
    if not r.get("ok"):
        return FAIL("backend", r.get("message", "Can't plan that folder."))
    moves = r.get("moves") or []
    if not moves:
        return {"ok": True, "data": r,
                "markdown": "🗂️ `%s` is already tidy — no loose files." % folder}
    counts = r.get("counts") or {}
    lines = ["🗂️ `%s` — **%d** file(s) would move:" % (folder, len(moves))]
    lines += ["• %s → %s/" % (m.get("name"), m.get("category")) for m in moves[:15]]
    if len(moves) > 15:
        lines.append("…and %d more." % (len(moves) - 15))
    lines.append("\nGroups: %s" % ", ".join("%s (%d)" % kv for kv in sorted(counts.items())))
    lines.append("Reply **“yes, organize it”** to apply, or “undo organize” afterwards to revert.")
    data = dict(r)
    data["cap_token"] = r.get("token")
    return {"ok": True, "data": data, "markdown": "\n".join(lines)}


def photo(params):
    from server import devices
    want = " ".join(str(params.get("device", "")).split()).lower()
    devs = devices.list_devices().get("devices", [])
    cams = [d for d in devs if "request_camera" in (d.get("capabilities") or [])]
    if not cams:
        return {"ok": True, "data": {"degraded": True}, "markdown":
                "📷 No paired phone with a camera right now. Pair one from the **Devices** page, then say “take a photo” again — "
                "I'll trigger its camera remotely. (This computer has no webcam capture; “screenshot” grabs the screen instead.)"}
    target = None
    if want:
        target = next((d for d in cams if want in d.get("name", "").lower()
                       or want in d.get("id", "").lower()), None)
        if target is None:
            return FAIL("no_device", "No camera phone matching “%s”. Paired: %s." % (
                params.get("device"), ", ".join(d.get("name", "?") for d in cams)))
    else:
        target = cams[0]
    r = devices.send_action(target.get("id"), "request_camera", {})
    if not r.get("ok"):
        return FAIL("device", r.get("message", "Couldn't reach the phone."))
    return {"ok": True, "data": {"device": target.get("name"), "actionId": r.get("actionId")},
            "markdown": "📷 Camera triggered on **%s** — the photo lands on the phone (watch for its confirmation)." % (
                target.get("name"))}


def app_list(params):
    r = _dispatch("list_apps")
    if not r.get("ok"):
        return FAIL("backend", r.get("message", "Can't list apps."))
    apps = r.get("apps") or []
    names = [a.get("name", "?") if isinstance(a, dict) else str(a) for a in apps]
    q = " ".join(str(params.get("query", "")).split()).lower()
    if q:
        names = [n for n in names if q in n.lower()]
    if not names:
        return {"ok": True, "data": {"apps": []},
                "markdown": "📱 No installed apps matching “%s”." % q if q else "📱 No apps detected."}
    lines = ["📱 %d app(s)%s:" % (len(names), " matching “%s”" % q if q else "")]
    lines += ["• %s" % n for n in names[:30]]
    if len(names) > 30:
        lines.append("…and %d more." % (len(names) - 30))
    return {"ok": True, "data": {"apps": names}, "markdown": "\n".join(lines)}
