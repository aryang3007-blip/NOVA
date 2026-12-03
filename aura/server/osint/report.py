"""
AURA :: OSINT reports — JSON bundle + stdlib PDF writer.
=========================================================
Re-runnable offline from stored rows (never re-fetches). The PDF writer is
hand-rolled against the PDF 1.4 spec subset (catalog/pages/font/contents +
xref) so the module stays dependency-free. Standard-14 fonts only; text is
WinAnsi (latin-1) — non-latin scripts degrade to '?' and the report says so.
"""

import time


def _iso(ts):
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(ts)))
    except Exception:
        return "?"


def json_bundle(run_id):
    """Full evidence bundle as a JSON-serialisable dict."""
    from persistence.repositories import osint_repo
    run = osint_repo.get_run(run_id)
    findings = osint_repo.list_findings(run_id)
    ev_rows = osint_repo.list_evidence(run_id)
    by_id = {e["id"]: e for e in ev_rows}
    for f in findings:
        f["evidence"] = [by_id[i] for i in (f.get("evidence_ids") or []) if i in by_id]
    return {
        "kind": "aura-osint-bundle", "version": 1,
        "runId": run_id, "banner": run.get("banner"),
        "state": run.get("state"), "stats": run.get("stats"),
        "degraded": run.get("degraded"),
        "attestations": [
            {"kind": a["kind"], "sha256": a["sha256"],
             "capturedAt": _iso(a["captured_at"])}
            for a in osint_repo.list_attestations(run_id)],
        "findings": findings,
        "entities": osint_repo.list_entities(run_id),
        "links": osint_repo.list_links(run_id),
        "timeline": osint_repo.list_timeline(run_id),
        "audit": [a for a in osint_repo.audit_list(200) if a.get("run_id") == run_id],
        "exportedAt": _iso(time.time()),
        "method": ("Passive-first OSINT. Labels: single-source=unverified, "
                   "2+ independent=probable, authoritative registry=confirmed. "
                   "Inference is labelled inference; masked values were never stored."),
    }


def json_bytes(run_id):
    import json as _json
    return _json.dumps(json_bundle(run_id), indent=2, ensure_ascii=True).encode("utf-8")


# ── minimal PDF writer ─────────────────────────────────────────────────────
def _esc(text):
    return str(text or "").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap(text, width=95):
    words, lines, cur = str(text or "").split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines or [""]


def build_pdf(title_lines, sections):
    """title_lines: [str]; sections: [(heading, [body lines])] → PDF bytes."""
    W, H, M, LEAD = 595, 842, 50, 14
    pages = [[]]
    def _nl(kind, text):
        if len(pages[-1]) * LEAD > (H - 2 * M - 20):
            pages.append([])
        pages[-1].append((kind, text))
    for t in title_lines:
        _nl("title", t)
    _nl("gap", "")
    for heading, lines in sections:
        _nl("h", heading)
        for ln in lines:
            for w in _wrap(ln):
                _nl("body", w)
        _nl("gap", "")

    objects = []
    objects.append("<< /Type /Catalog /Pages 2 0 R >>")          # 1
    kid_refs = " ".join("%d 0 R" % (5 + i * 2) for i in range(len(pages)))
    objects.append("<< /Type /Pages /Kids [%s] /Count %d >>" % (kid_refs, len(pages)))  # 2
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")            # 3
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")       # 4
    for i, lines in enumerate(pages):
        pageno = 5 + i * 2
        stream = ["BT"]
        y = H - M
        for kind, text in lines:
            if kind == "gap":
                y -= LEAD * 0.6
                continue
            if kind == "title":
                fname, size, step = "/F2", 16, LEAD + 4
            elif kind == "h":
                fname, size, step = "/F2", 12, LEAD + 2
                y -= 4
            else:
                fname, size, step = "/F1", 10, LEAD
            stream.append("%s %d Tf 1 0 0 1 %d %d Tm (%s) Tj" % (
                fname, size, M, int(y), _esc(text)[:400]))
            y -= step
        footer = "AURA OSINT report - page %d/%d" % (i + 1, len(pages))
        stream.append("/F1 9 Tf 1 0 0 1 %d 30 Tm (%s) Tj ET" % (M, _esc(footer)))
        content = "\n".join(stream).encode("latin-1", "replace")
        objects.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
                       "/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                       "/Contents %d 0 R >>" % (W, H, pageno + 1))
        objects.append("<< /Length %d >>\nstream\n%s\nendstream"
                       % (len(content), content.decode("latin-1")))

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objects, 1):
        # object 1..4 are catalog/pages/fonts; page contents handled inline
        offsets.append(len(out))
        out += ("%d 0 obj\n" % n).encode("latin-1")
        out += body.encode("latin-1", "replace") if isinstance(body, str) else body
        out += b"\nendobj\n"
    # NOTE: objects list above interleaves page-dict/content correctly because
    # page dicts reference pageno+1; recount: ids are positional (1-based).
    xref_at = len(out)
    out += ("xref\n0 %d\n" % (len(objects) + 1)).encode("latin-1")
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += ("%010d 00000 n \n" % off).encode("latin-1")
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF"
            % (len(objects) + 1, xref_at)).encode("latin-1")
    return bytes(out)


def pdf_bytes(run_id):
    from persistence.repositories import osint_repo
    run = osint_repo.get_run(run_id)
    banner = run.get("banner") or {}
    stats = run.get("stats") or {}
    findings = osint_repo.list_findings(run_id)
    ev_rows = {e["id"]: e for e in osint_repo.list_evidence(run_id)}
    title = ["AURA OSINT report",
             "%s · %s · %s" % (banner.get("targetClass"), banner.get("target"),
                               banner.get("depth", "scan")),
             "run %s · %s · state %s" % (run_id, _iso(run.get("created_at")),
                                         run.get("state"))]
    sections = []
    sections.append(("Verdict", [
        "%s (score %s/100)" % (stats.get("verdict", "?"), stats.get("score", "?")),
        "Factors: %s" % "; ".join(stats.get("factors") or ["none"]),
        "Sources: %s planned, %s succeeded, %s failed, %s skipped, %s cached." % (
            stats.get("sourcesPlanned"), stats.get("sourcesSucceeded"),
            stats.get("sourcesFailed"), stats.get("sourcesSkipped"),
            stats.get("fetchesCached")),
        "Redactions this run: %s. Active scanning authorized: %s." % (
            stats.get("redactionCount"), banner.get("activeAuthorized")),
    ]))
    if run.get("degraded"):
        sections.append(("Degraded / skipped (honest accounting)",
                         ["- %s" % d for d in run["degraded"]][:20]))
    for f in findings:
        lines = ["[%s] %s" % (f.get("label"), f.get("detail", ""))]
        for eid in (f.get("evidence_ids") or [])[:6]:
            e = ev_rows.get(eid) or {}
            lines.append("  · %s @ %s — %s" % (
                e.get("source"), _iso(e.get("observed_at")), e.get("value", "")[:160]))
            lines.append("    ref: %s" % str(e.get("raw_ref", ""))[:160])
        sections.append(("Finding: %s" % f.get("title"), lines))
    sections.append(("Method & limits", [
        "Passive-first. single-source=unverified; 2+ independent=probable; "
        "authoritative registry=confirmed; authoritative contradiction=refuted.",
        "Masked values (…••••) were never stored. Non-latin scripts may render "
        "as '?' (WinAnsi report font).",
        "Full evidence bundle: export the JSON format for machine-readable detail.",
    ]))
    return build_pdf(title, sections)
