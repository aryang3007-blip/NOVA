"""
AURA :: Persistence API Dispatcher
==================================
Handles all /api/db/* endpoints for GET, POST, and DELETE.
Zero raw SQL exposed over HTTP. Clean semantic domain operations.
"""

import json
import os
import time
from urllib.parse import urlparse, parse_qs
from typing import Tuple, Dict, Any, Optional

from .db import db_manager
from .vault import credential_vault
from .repositories import (
    config_repo, memory_repo, device_repo,
    wake_repo, app_repo, permission_repo, usage_repo, osint_repo
)
from .importer import import_client_storage
from . import feature_flags


_SETTINGS_KEY_RE = __import__("re").compile(r"^[A-Za-z0-9._\-]{1,128}$")


def _schema():
    """Read-only table introspection for the /db page — NEVER raw SQL from the
    browser; only table/column names and row counts are exposed."""
    conn = db_manager.get_connection()
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    out = []
    for t in tables:
        # names come from sqlite_master (our migrations) — quote defensively.
        q = '"' + str(t).replace('"', '""') + '"'
        cols = [{"name": c[1], "type": c[2]} for c in conn.execute(f"PRAGMA table_info({q})")]
        n = conn.execute(f"SELECT COUNT(*) FROM {q}").fetchone()[0]
        out.append({"name": t, "rowCount": n, "columns": cols})
    return out


# ── OSINT query/command handlers (reads + kill switch + retention + uploads) ──
_OSINT_ID_RE = __import__("re").compile(r"^[A-Za-z0-9_-]{1,64}$")
_OSINT_SRC_RE = __import__("re").compile(r"^[a-z0-9_]{1,32}$")


def _osint_get(sub, q):
    try:
        from server.osint import registry as _reg
    except Exception:
        _reg = None
    parts = sub.split("/")

    if sub == "osint/sources":
        sources = _reg.live_entries() if _reg else []
        for s in sources:
            quota = s.get("quota_per_day")
            s["quotaLeft"] = (osint_repo.quota_remaining(s["id"], int(quota))
                              if quota else None)
        return {"ok": True, "sources": sources,
                "retentionDays": osint_repo.get_retention_days()}, 200

    if sub == "osint/runs":
        try:
            limit = int(q.get("limit", 20) or 20)
        except Exception:
            limit = 20
        return {"ok": True, "runs": osint_repo.list_runs(limit)}, 200

    if sub == "osint/audit":
        try:
            limit = int(q.get("limit", 50) or 50)
        except Exception:
            limit = 50
        kind = (q.get("kind") or "").strip() or None
        ok, bad = osint_repo.verify_chain()
        return {"ok": True, "entries": osint_repo.audit_list(limit, kind),
                "chain": {"intact": ok, "badSeq": bad}}, 200

    if len(parts) == 4 and parts[0] == "osint" and parts[1] == "runs":
        rid, tail = parts[2], parts[3]
        if not _OSINT_ID_RE.match(rid):
            return {"ok": False, "code": "bad_target", "message": "Bad run id."}, 400
        try:
            if tail == "status":
                run = osint_repo.get_run(rid)
                return {"ok": True, "state": run.get("state"),
                        "progress": osint_repo.progress(rid),
                        "banner": run.get("banner"),
                        "degraded": run.get("degraded")}, 200
            if tail == "results":
                return {"ok": True, **osint_repo.results(rid)}, 200
            if tail == "findings":
                label = (q.get("label") or "").strip() or None
                if label and label not in ("unverified", "probable", "confirmed", "refuted"):
                    return {"ok": False, "message": "Bad label filter."}, 400
                return {"ok": True, "findings": osint_repo.list_findings(rid, label)}, 200
        except KeyError:
            return {"ok": False, "code": "run_not_found", "message": "No such run."}, 404
        except Exception as e:
            return {"ok": False, "message": "Database error: %s" % e}, 500

    if len(parts) == 5 and parts[0] == "osint" and parts[1] == "runs" \
            and parts[3] == "evidence":
        rid, eid = parts[2], parts[4]
        if not _OSINT_ID_RE.match(rid) or not _OSINT_ID_RE.match(eid):
            return {"ok": False, "code": "bad_target", "message": "Bad id."}, 400
        try:
            ev = osint_repo.get_evidence(eid)
            if ev.get("run_id") != rid:
                return {"ok": False, "message": "Evidence is not from that run."}, 404
            mine = [f["id"] for f in osint_repo.list_findings(rid)
                    if eid in (f.get("evidence_ids") or [])]
            return {"ok": True, "evidence": ev, "findingIds": mine}, 200
        except KeyError:
            return {"ok": False, "message": "No such evidence."}, 404
        except Exception as e:
            return {"ok": False, "message": "Database error: %s" % e}, 500

    return {"ok": False, "message": "Unknown GET route: /api/db/%s" % sub}, 404


def _osint_post(sub, payload):
    parts = sub.split("/")

    if len(parts) == 3 and parts[0] == "osint" and parts[1] == "sources":
        sid = parts[2]
        if not _OSINT_SRC_RE.match(sid):
            return {"ok": False, "message": "Bad source id."}, 400
        enabled = payload.get("enabled")
        if isinstance(enabled, int) and enabled in (0, 1):
            enabled = bool(enabled)
        if not isinstance(enabled, bool):
            return {"ok": False, "message": "enabled must be true or false."}, 400
        osint_repo.set_enabled(sid, enabled)
        osint_repo.audit_append(kind="source", run_id=None,
                                summary="source %s %s" % (sid, "enabled" if enabled else "DISABLED"),
                                detail={"source": sid, "enabled": enabled})
        return {"ok": True, "id": sid, "enabled": enabled}, 200

    if sub == "osint/retention":
        if payload.get("purge") is True:
            return {"ok": True, **osint_repo.purge_expired(),
                    "retentionDays": osint_repo.get_retention_days()}, 200
        if "days" in payload:
            try:
                days = osint_repo.set_retention_days(int(payload["days"]))
            except Exception:
                return {"ok": False, "message": "days must be 1..3650."}, 400
            osint_repo.audit_append(kind="retention", run_id=None,
                                    summary="retention window set to %d days" % days,
                                    detail={"days": days})
            return {"ok": True, "retentionDays": days}, 200
        return {"ok": False, "message": "Send {days} or {purge:true}."}, 400

    if sub == "osint/uploads":
        import base64 as _b64
        import secrets as _secrets
        name = str(payload.get("name") or "upload")[:80]
        b64 = payload.get("b64") or ""
        if not isinstance(b64, str) or not b64 or len(b64) > 5_500_000:
            return {"ok": False,
                    "message": "Image required as base64 (≤ ~4 MB)."}, 400
        try:
            blob = _b64.b64decode(b64, validate=True)
        except Exception:
            return {"ok": False, "message": "Bad base64."}, 400
        if len(blob) > 4_000_000 or len(blob) < 32:
            return {"ok": False, "message": "Image must be 32 bytes..4 MB."}, 400
        # magic check: JPEG / PNG / WebP only — anything else is refused
        is_img = (blob[:3] == b"\xff\xd8\xff"
                  or blob[:8] == b"\x89PNG\r\n\x1a\n"
                  or (blob[:4] == b"RIFF" and blob[8:12] == b"WEBP"))
        if not is_img:
            return {"ok": False, "message": "Not a JPEG/PNG/WebP image."}, 400
        try:
            from server.osint import safefetch as _sf
            ref = "up_%s" % _secrets.token_hex(6)
            out = _sf.quarantine(ref, name, bytes(blob))
        except Exception as e:
            return {"ok": False, "message": "Quarantine failed: %s" % e}, 500
        return {"ok": True, "ref": ref, "sha256": out["sha256"],
                "av": out["av"].get("verdict")}, 200

    return {"ok": False, "message": "Unknown POST route: /api/db/%s" % sub}, 404


class PersistenceAPIHandler:
    @staticmethod
    def handle_get(path: str, query_params: Dict[str, list]) -> Tuple[Dict[str, Any], int]:
        sub = path[len("/api/db/"):].rstrip("/")
        q = {k: v[0] if v else "" for k, v in query_params.items()}

        if sub == "status":
            init = db_manager.initialize()
            size = 0
            try:
                size = os.path.getsize(db_manager.db_path)
            except Exception:
                pass
            return {
                "ok": True,
                "db": {
                    "path": str(db_manager.db_path),
                    "version": init.get("version", 0),
                    "integrity": init.get("integrity", "unknown"),
                    "sizeBytes": size,
                    "isLocal": True,
                    "offlineMode": True
                },
                "vault": credential_vault.list_configured_providers()
            }, 200

        if sub == "config":
            return {"ok": True, "config": config_repo.get("aura.config.v1", {})}, 200

        if sub == "settings":
            return {"ok": True, "settings": config_repo.get_all()}, 200

        if sub == "schema":
            return {"ok": True, "tables": _schema()}, 200

        if sub == "flags":
            return {"ok": True, "flags": feature_flags.defs(),
                    "counts": feature_flags.counts()}, 200

        if sub == "memory/conversation":
            session_id = q.get("session") or None
            limit = int(q.get("limit", 160))
            return {"ok": True, "messages": memory_repo.get_messages(session_id=session_id, limit=limit)}, 200

        if sub == "memory/sessions":
            return {"ok": True, "index": config_repo.get("aura.chatsIndex")}, 200

        if sub == "memory/window":
            max_turns = int(q.get("maxTurns", 20))
            return {"ok": True, "messages": memory_repo.get_conversation_window(max_turns=max_turns)}, 200

        if sub == "memory/preferences":
            return {"ok": True, "preferences": memory_repo.get_all_preferences()}, 200

        if sub == "memory/knowledge":
            return {"ok": True, "documents": memory_repo.get_all_knowledge_docs()}, 200

        if sub == "memory/episodes":
            limit = int(q.get("limit", 100))
            return {"ok": True, "episodes": memory_repo.get_episodes(limit=limit)}, 200

        if sub == "memory/identities":
            return {"ok": True, "identities": memory_repo.get_identities()}, 200

        if sub == "permissions":
            return {"ok": True, "permissions": permission_repo.get_all_permissions()}, 200

        if sub == "apps":
            return {"ok": True, "apps": app_repo.get_all_apps()}, 200

        if sub == "devices":
            return {"ok": True, "devices": device_repo.get_all_devices()}, 200

        if sub == "wake":
            return {"ok": True, "phrases": wake_repo.get_all_phrases()}, 200

        if sub == "vault":
            return {"ok": True, "providers": credential_vault.list_configured_providers(),
                    "profiles": credential_vault.profile_names()}, 200

        if sub == "usage":
            limit = int(q.get("limit", 50) or 50)
            return {"ok": True, "log": usage_repo.recent(limit)}, 200

        if sub == "usage/summary":
            limit = int(q.get("limit", 25) or 25)
            return {"ok": True, "summary": usage_repo.summary(limit)}, 200

        if sub == "usage/budget":
            return {"ok": True, "budget": usage_repo.get_budget()}, 200

        if sub == "vault/profiles":
            # Metadata only — previews and lengths, never plaintext.
            return {"ok": True, "profiles": credential_vault.list_profiles()}, 200

        if sub == "vault/reveal":
            # Explicit owner action: return plaintext keys so a FRESH browser
            # session can import them. Deliberately separate from every
            # diagnostic route; only ever served same-origin by the local
            # server this database belongs to.
            prof = q.get("profile") or None
            keys = credential_vault.reveal_profile(prof)
            only = (q.get("provider") or "").strip().lower()
            if only:
                keys = {only: keys[only]} if only in keys else {}
            return {"ok": True, "profile": prof or credential_vault.DEFAULT_PROFILE,
                    "keys": keys}, 200

        if sub == "export":
            data = {
                "config": config_repo.get("aura.config.v1", {}),
                "preferences": memory_repo.get_all_preferences(),
                "knowledge": memory_repo.get_all_knowledge_docs(),
                "permissions": permission_repo.get_all_permissions(),
                "apps": app_repo.get_all_apps(),
                "wake": wake_repo.get_all_phrases(),
                "episodes": memory_repo.get_episodes(200),
                "exportedAt": time.time()
            }
            return {"ok": True, "export": data}, 200


        if sub == "osint" or sub.startswith("osint/"):
            return _osint_get(sub, q)
        return {"ok": False, "message": f"Unknown GET route: {path}"}, 404

    @staticmethod
    def handle_post(path: str, payload: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
        sub = path[len("/api/db/"):].rstrip("/")

        if sub == "settings":
            key = str(payload.get("key") or "").strip()
            if not _SETTINGS_KEY_RE.match(key):
                return {"ok": False,
                        "message": "Invalid settings key (letters, digits, dot, dash, underscore only)."}, 400
            value = payload.get("value")
            # strings that LOOK like JSON stay as the UI sent them; anything
            # else is stored as-is (config_repo json-encodes it safely).
            if isinstance(value, str):
                s = value.strip()
                if s[:1] in ("{", "[", '"') or s in ("true", "false", "null") \
                        or s.lstrip("-").isdigit():
                    try:
                        import json as _json
                        value = _json.loads(s)
                    except Exception:
                        pass
            config_repo.set(key, value)
            return {"ok": True, "key": key, "value": config_repo.get(key)}, 200

        if sub == "flags":
            fid = str(payload.get("id") or "").strip()
            enabled = payload.get("enabled")
            # bool-only (JSON true/false); accept 0/1 too, never strings.
            if isinstance(enabled, int) and enabled in (0, 1):
                enabled = bool(enabled)
            if not isinstance(enabled, bool):
                return {"ok": False,
                        "message": "enabled must be true or false."}, 400
            ok, msg = feature_flags.set_flag(fid, enabled)
            if not ok:
                return {"ok": False, "message": msg}, 400
            return {"ok": True, "message": msg,
                    "flags": feature_flags.defs(),
                    "counts": feature_flags.counts()}, 200

        if sub == "flags/reset":
            st = feature_flags.reset()
            return {"ok": True, "message": "All features reset to ON.",
                    "flags": feature_flags.defs(),
                    "counts": feature_flags.counts()}, 200

        if sub == "restore":
            src = str(payload.get("path") or "").strip()
            if not src:
                return {"ok": False, "message": "Backup path is required."}, 400
            try:
                from pathlib import Path as _P
                src_p = _P(src)
                if not src_p.is_file():
                    return {"ok": False, "message": f"No such backup file: {src}"}, 404
                # Safety: snapshot the CURRENT db before overwriting it.
                pre = db_manager.backup()
                ok = db_manager.restore(src_p)
                return {"ok": ok, "path": str(src_p),
                        "preRestoreBackup": str(pre)}, 200
            except Exception as e:
                return {"ok": False, "message": f"Restore failed: {e}"}, 500

        if sub == "import":
            # Machine migration: upload an aura.db FILE (base64). Validated as
            # a real AURA sqlite db; current db is snapshotted first. NOTE:
            # API keys are NOT in the database (OS-bound vault.bin) — they
            # must be re-entered in Settings after migrating machines.
            filename = str(payload.get("filename") or "upload.db")[:128]
            data = payload.get("data") or ""
            if not isinstance(data, str) or not data.strip():
                return {"ok": False, "message": "No file data received."}, 400
            try:
                import base64 as _b64
                raw = _b64.b64decode(data, validate=True)
            except Exception:
                return {"ok": False, "message": "Upload is not valid base64."}, 400
            try:
                res = db_manager.import_bytes(raw, filename)
                return {"ok": True, "filename": filename,
                        "preRestoreBackup": res["preRestoreBackup"],
                        "tables": res["tables"], "bytes": res["bytes"],
                        "message": f"Imported {filename} ({res['tables']} tables). "
                                   "Pre-import backup kept. Re-enter API keys in Settings — "
                                   "they live in the OS vault, not the database."}, 200
            except ValueError as e:
                return {"ok": False, "message": str(e)}, 400
            except Exception as e:
                return {"ok": False, "message": f"Import failed: {e}"}, 500

        if sub == "config":
            cfg = payload.get("config") if "config" in payload else payload
            # Protect API keys if passed — into the vault, NOT the config row.
            keys = cfg.get("apiKeys") if isinstance(cfg, dict) else None
            key_profile = cfg.get("keyProfile") if isinstance(cfg, dict) else None
            if isinstance(keys, dict):
                for prov, k in keys.items():
                    if k and isinstance(k, str) and not k.startswith("***"):
                        credential_vault.set_key(prov, k, profile=key_profile)
                clean_cfg = dict(cfg)
                clean_cfg.pop("apiKeys", None)
                config_repo.set("aura.config.v1", clean_cfg)
            else:
                config_repo.set("aura.config.v1", cfg)
            return {"ok": True, "message": "Config saved."}, 200

        if sub == "memory/conversation":
            res = memory_repo.add_message(
                role=payload.get("role", "user"),
                content=payload.get("content", ""),
                session_id=payload.get("sessionId", "default"),
                pinned=bool(payload.get("pinned", False)),
                msg_id=payload.get("id") or payload.get("msgId")
            )
            return {"ok": True, "message": res}, 200

        if sub == "memory/conversation/pin":
            ok = memory_repo.set_pinned(payload.get("id"), bool(payload.get("pinned", True)))
            return {"ok": ok}, 200 if ok else 404

        if sub == "memory/conversation/edit":
            ok = memory_repo.edit_message(payload.get("id"), payload.get("content", ""))
            return {"ok": ok}, 200 if ok else 404

        if sub == "memory/sessions":
            index = payload.get("index")
            if not isinstance(index, dict) or not isinstance(index.get("chats"), dict):
                return {"ok": False, "message": "index must be {activeId, chats: {...}}."}, 400
            config_repo.set("aura.chatsIndex", index)
            return {"ok": True}, 200

        if sub == "memory/preferences":
            ok = memory_repo.set_preference(
                key=payload.get("key"),
                value=payload.get("value"),
                source=payload.get("source", "user"),
                confidence=float(payload.get("confidence", 1.0))
            )
            return {"ok": ok}, 200

        if sub == "memory/knowledge":
            res = memory_repo.add_knowledge_doc(
                doc_id=payload.get("id") or f"k_{memory_repo._new_id()}",
                text=payload.get("text", ""),
                title=payload.get("title"),
                source=payload.get("source", "user"),
                tags=payload.get("tags"),
                embedding=payload.get("embedding"),
                embed_model=payload.get("model", "local")
            )
            return {"ok": True, "document": res}, 200

        if sub == "memory/recall":
            query = payload.get("query", "")
            qv = payload.get("queryVector") or payload.get("embedding")
            limit = int(payload.get("limit", 5))
            min_score = float(payload.get("minScore", 0.05))
            results = memory_repo.search_knowledge(query=query, query_vector=qv, limit=limit, min_score=min_score)
            return {"ok": True, "results": results}, 200

        if sub == "memory/episodes":
            res = memory_repo.record_episode(
                event=payload.get("event", ""),
                why=payload.get("why", ""),
                source=payload.get("source", "orchestrator"),
                ep_id=payload.get("id")
            )
            return {"ok": True, "episode": res}, 200

        if sub == "memory/identities":
            res = memory_repo.save_identity(
                name=payload.get("name", "Unknown"),
                signature=payload.get("signature", []),
                ident_id=payload.get("id")
            )
            return {"ok": True, "identity": res}, 200

        if sub == "permissions":
            ok = permission_repo.set_permission(
                perm_id=payload.get("id"),
                granted=bool(payload.get("granted")),
                source=payload.get("source", "user")
            )
            return {"ok": ok}, 200

        if sub == "permissions/revoke-all":
            ok = permission_repo.revoke_all(source=payload.get("source", "user"))
            return {"ok": ok}, 200

        if sub == "apps":
            if "apps" in payload and isinstance(payload["apps"], list):
                for a in payload["apps"]:
                    app_repo.save_app(
                        app_id=a.get("id"),
                        name=a.get("name", a.get("id")),
                        category=a.get("category", "system"),
                        icon=a.get("icon", "📦"),
                        aliases=a.get("aliases"),
                        launchers=a.get("launchers"),
                        executable_path=a.get("executablePath"),
                        web_fallback=a.get("webFallback"),
                        verified=bool(a.get("verified")),
                        source=a.get("source", "user"),
                        installed=a.get("installed", True)
                    )
                return {"ok": True, "count": len(payload["apps"])}, 200
            else:
                res = app_repo.save_app(
                    app_id=payload.get("id"),
                    name=payload.get("name", payload.get("id")),
                    category=payload.get("category", "system"),
                    icon=payload.get("icon", "📦"),
                    aliases=payload.get("aliases"),
                    launchers=payload.get("launchers"),
                    executable_path=payload.get("executablePath"),
                    web_fallback=payload.get("webFallback"),
                    verified=bool(payload.get("verified")),
                    source=payload.get("source", "user"),
                    installed=payload.get("installed", True)
                )
                return {"ok": True, "app": res}, 200

        if sub == "apps/launch":
            ok = app_repo.record_launch(payload.get("id"))
            return {"ok": ok}, 200 if ok else 404

        if sub == "wake":
            res = wake_repo.set_phrase(
                phrase_id=payload.get("id") or payload.get("phrase", "").replace(" ", "_"),
                name=payload.get("name", payload.get("phrase")),
                phrase=payload.get("phrase", ""),
                model=payload.get("model", "hey_jarvis"),
                threshold=float(payload.get("threshold", 0.55)),
                enabled=bool(payload.get("enabled", True))
            )
            return {"ok": True, "phrase": res}, 200

        if sub == "vault":
            prov = payload.get("provider")
            key = payload.get("key")
            prof = payload.get("profile")
            if not prov:
                return {"ok": False, "message": "Provider is required."}, 400
            credential_vault.set_key(prov, key, profile=prof)
            return {"ok": True, "message": f"Credential saved securely for {prov}."}, 200

        if sub == "usage/log":
            usage_repo.record(
                provider=payload.get("provider", "?"),
                model=payload.get("model", ""),
                kind=payload.get("kind", "chat"),
                status=payload.get("status", "ok"),
                detail=payload.get("detail", ""))
            return {"ok": True, "message": "Usage recorded."}, 200

        if sub == "usage/budget":
            budget = usage_repo.set_budget(payload.get("budget") or payload)
            return {"ok": True, "budget": budget}, 200

        if sub == "backup":
            dest = payload.get("destination")
            backup_path = db_manager.backup(dest)
            return {"ok": True, "path": str(backup_path)}, 200

        if sub == "migrate/import-client":
            storage = payload.get("storage") or payload
            stats = import_client_storage(storage)
            return {"ok": True, **stats}, 200


        if sub == "osint" or sub.startswith("osint/"):
            return _osint_post(sub, payload or {})
        return {"ok": False, "message": f"Unknown POST route: {path}"}, 404

    @staticmethod
    def handle_delete(path: str, query_params: Dict[str, list], payload: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], int]:
        sub = path[len("/api/db/"):].rstrip("/")
        q = {k: v[0] if v else "" for k, v in query_params.items()}
        p = payload or {}

        if sub == "settings":
            key = str(q.get("key") or p.get("key") or "").strip()
            if not key:
                return {"ok": False, "message": "Key is required."}, 400
            existed = config_repo.delete(key)
            return {"ok": True, "deleted": existed, "key": key}, 200

        if sub == "memory/conversation":
            mid = q.get("id") or p.get("id")
            if mid:
                ok = memory_repo.delete_message(mid)
                return {"ok": ok}, 200 if ok else 404
            session_id = q.get("session") or p.get("session")
            memory_repo.clear_conversation(session_id=session_id)
            return {"ok": True, "message": "Conversation cleared."}, 200

        if sub == "memory/sessions":
            config_repo.delete("aura.chatsIndex")
            return {"ok": True, "message": "Chat index cleared."}, 200

        if sub == "memory/preferences":
            key = q.get("key") or p.get("key")
            if key:
                ok = memory_repo.delete_preference(key)
                return {"ok": ok}, 200 if ok else 404
            memory_repo.clear_preferences()
            return {"ok": True, "message": "Preferences cleared."}, 200

        if sub == "memory/knowledge":
            doc_id = q.get("id") or p.get("id")
            if doc_id:
                ok = memory_repo.delete_knowledge_doc(doc_id)
                return {"ok": ok}, 200 if ok else 404
            memory_repo.clear_knowledge()
            return {"ok": True, "message": "Knowledge base cleared."}, 200

        if sub == "memory/episodes":
            memory_repo.clear_episodes()
            return {"ok": True, "message": "Episodes cleared."}, 200

        if sub == "memory/identities":
            ident_id = q.get("id") or p.get("id")
            if ident_id:
                ok = memory_repo.delete_identity(ident_id)
                return {"ok": ok}, 200 if ok else 404
            return {"ok": False, "message": "Identity id required."}, 400

        if sub == "apps":
            app_id = q.get("id") or p.get("id")
            if app_id:
                ok = app_repo.delete_app(app_id)
                return {"ok": ok}, 200 if ok else 404
            return {"ok": False, "message": "App id required."}, 400

        if sub == "wake":
            phrase_id = q.get("id") or p.get("id")
            if phrase_id:
                ok = wake_repo.delete_phrase(phrase_id)
                return {"ok": ok}, 200 if ok else 404
            return {"ok": False, "message": "Phrase id required."}, 400

        if sub == "vault":
            prov = q.get("provider") or p.get("provider")
            prof = q.get("profile") or p.get("profile")
            if prov:
                credential_vault.delete_key(prov, profile=prof)
                return {"ok": True, "message": f"Credential deleted for {prov}."}, 200
            return {"ok": False, "message": "Provider is required."}, 400

        if sub == "usage":
            n = usage_repo.clear()
            return {"ok": True, "message": f"Usage log cleared ({n} entries)."}, 200

        return {"ok": False, "message": f"Unknown DELETE route: {path}"}, 404
