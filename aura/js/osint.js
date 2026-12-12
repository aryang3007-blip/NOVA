/**
 * AURA OSINT workspace — the /osint page.
 * =======================================
 * Self-audit, entity/infra recon, claim verification. Commands go through the
 * action bridge (token-gated); queries hit /api/db/osint/* (same-origin).
 * The scope banner is rendered from the RUN ROW — never from UI state.
 *
 * @module osint
 */

import { localActions } from './actions/local-actions.js';
import { dbFetch } from './core/db-token.js';

const $ = (id) => /** @type {any} */ (document.getElementById(id));
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtT = (ts) => { try { return new Date(Number(ts) * 1000).toLocaleString(); } catch { return '?'; } };

const TYPES = {
  self_audit: [['email', 'email'], ['handle', 'handle (@user)'], ['domain', 'domain I own'],
               ['secret', 'password (k-anonymity check)']],
  entity_infra: [['domain', 'domain'], ['ip', 'IP'], ['cidr', 'CIDR range'], ['asn', 'ASN'],
                 ['url', 'URL'], ['handle', 'official handle']],
  claim_verify: [['claim_text', 'claim text'], ['url', 'URL'], ['image_ref', 'image (upload)']],
};
const LABELS = ['confirmed', 'probable', 'unverified', 'refuted'];
const CLASS_LABEL = { self_audit: 'SELF-AUDIT', entity_infra: 'ENTITY / INFRA', claim_verify: 'CLAIM VERIFY' };

const state = {
  caps: null, sources: [], runs: [], current: null, pollTimer: null,
  depth: 'scan', pendingPw: null, graphT: { x: 0, y: 0, k: 1 },
};

/* ── boot ───────────────────────────────────────────────────────────── */
init().catch((err) => {
  console.error('[osint] boot failed', err);
  toast(`Boot failed: ${err.message}`);
});

async function init() {
  wireViews();
  wireCommand();
  wireResults();
  wireSourcesAudit();
  const ok = await localActions.init();
  setPill('pill-bridge', ok, ok ? `BRIDGE ${localActions.os || ''}` : 'BRIDGE OFF');
  if (!ok) {
    $('setup-card').hidden = false;
    toast('Bridge offline — past runs still readable.');
  } else {
    await loadCaps();
  }
  await refreshRuns();
  await loadSourcesView();
  await loadAudit();
}

/* ── generic helpers ────────────────────────────────────────────────── */
// /api/db/osint/* is token-gated like every other /api/db/* route.
async function q(path) {
  const r = await dbFetch(path, { cache: 'no-store' });
  return r.json();
}
async function postQ(path, body) {
  const r = await dbFetch(path, { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  return r.json();
}
function toast(msg) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove('show'), 3200);
}
function setPill(id, on, text) {
  const p = $(id);
  p.classList.toggle('on', !!on);
  p.innerHTML = `<i class="dot"></i>${esc(text)}`;
}
function showBanner(b) {
  if (!b) { $('scope-banner').hidden = true; return; }
  $('scope-banner').hidden = false;
  $('banner-class').textContent = CLASS_LABEL[b.targetClass] || b.targetClass;
  $('banner-target').textContent = b.target || '—';
  $('banner-depth').textContent = `· ${(b.depth || 'scan').toUpperCase()}`;
  $('banner-active').textContent = b.activeAuthorized ? '· ACTIVE AUTHORIZED' : '· passive only';
  $('banner-run').textContent = b.runId ? `run ${b.runId.slice(0, 12)}…` : '';
}

/* ── views ──────────────────────────────────────────────────────────── */
function wireViews() {
  $$('.rail-btn[data-view]').forEach((b) => b.addEventListener('click', () => {
    $$('.rail-btn[data-view]').forEach((x) => x.classList.toggle('active', x === b));
    const v = b.getAttribute('data-view');
    $$('section.view').forEach((s) => s.classList.toggle('active', s.dataset.view === v));
    if (v === 'sources') loadSourcesView();
    if (v === 'audit') loadAudit();
  }));
}

/* ── command bar ────────────────────────────────────────────────────── */
function wireCommand() {
  $('t-class').addEventListener('change', syncTypes);
  $('t-type').addEventListener('change', syncTargetUI);
  $('depth-scan').addEventListener('click', () => setDepth('scan'));
  $('depth-deep').addEventListener('click', () => setDepth('deep'));
  $('btn-run').addEventListener('click', onRun);
  $('btn-cancel').addEventListener('click', onCancel);
  $('file-img').addEventListener('change', onUpload);
  syncTypes();
}
function setDepth(d) {
  state.depth = d;
  $('depth-scan').classList.toggle('active', d === 'scan');
  $('depth-deep').classList.toggle('active', d === 'deep');
}
function syncTypes() {
  const c = $('t-class').value;
  $('t-type').innerHTML = (TYPES[c] || []).map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join('');
  syncTargetUI();
  syncPicker();
}
function syncTargetUI() {
  const c = $('t-class').value;
  const t = $('t-type').value;
  $('pw-box').hidden = t !== 'secret';
  $('img-lbl').hidden = t !== 'image_ref';
  $('t-target').disabled = t === 'secret' || t === 'image_ref';
  $('t-target').placeholder = t === 'email' ? 'me@example.com'
    : t === 'handle' ? '@myhandle' : t === 'domain' ? 'example.com'
    : t === 'ip' ? '93.184.216.34' : t === 'claim_text' ? 'Paste the claim to verify…'
    : t === 'image_ref' ? 'upload an image ↑ (ref appears here)' : 'target…';
  if (t === 'secret') $('t-target').value = '';
  const needOwn = c === 'self_audit' && ['email', 'handle', 'secret'].includes(t);
  $('att-own-box').hidden = !needOwn;
  syncAuthBox();
}
function syncAuthBox() {
  // show the authorization box iff an ACTIVE source is currently selected
  const actives = state.sources.filter((s) => s.contact === 'active').map((s) => s.id);
  const checked = $$('#src-picker input[type=checkbox]:checked').map((i) => i.value);
  $('att-auth-box').hidden = !actives.some((a) => checked.includes(a));
}
async function loadCaps() {
  const caps = await localActions.osintCapabilities();
  if (!caps || !caps.ok) {
    setPill('pill-bridge', false, caps && caps.code === 'feature_off' ? 'OSINT OFF' : 'BRIDGE OFF');
    if (caps && caps.code === 'feature_off') toast('OSINT pipeline is off in Master Controls.');
    return;
  }
  state.caps = caps;
  state.sources = caps.sources || [];
  setPill('pill-av', (caps.av && caps.av.engine || 'none') !== 'none',
    `AV ${((caps.av && caps.av.engine) || 'none').toUpperCase()}`);
  syncPicker();
}
function syncPicker() {
  const box = $('src-picker');
  if (!state.sources.length) { box.innerHTML = '<p class="dim">No registry (bridge offline?).</p>'; return; }
  const c = $('t-class').value;
  const list = state.sources.filter((s) => (s.classes || []).includes(c));
  box.innerHTML = list.map((s) => `
    <label class="src" title="${esc(s.legal_notes || '')}">
      <input type="checkbox" value="${esc(s.id)}" ${s.enabled ? 'checked' : ''} ${s.enabled ? '' : 'disabled'}>
      <span><b>${esc(s.name)}</b>
        <span><span class="badge ${esc(s.contact)}">${esc(s.contact)}</span>${s.needsKey ? `<span class="badge key">${s.hasKey ? 'key ✓' : 'needs key'}</span>` : ''}${s.enabled ? '' : '<span class="badge">killed</span>'}</span>
        <small>${esc((s.legal_notes || '').slice(0, 110))}</small>
      </span>
    </label>`).join('') || '<p class="dim">No sources for this class.</p>';
  $$('#src-picker input').forEach((i) => i.addEventListener('change', syncAuthBox));
  syncAuthBox();
}

/* ── run flow ───────────────────────────────────────────────────────── */
async function sha1hex(text) {
  const buf = await crypto.subtle.digest('SHA-1', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, '0')).join('');
}
async function onRun() {
  if (!localActions.available) { toast('Bridge offline — cannot start runs.'); return; }
  const tclass = $('t-class').value;
  const ttype = $('t-type').value;
  let target = $('t-target').value.trim();
  state.pendingPw = null;
  if (ttype === 'secret') {
    const pw = $('pw-input').value;
    if (!pw) { toast('Type the password to check.'); return; }
    const full = await sha1hex(pw);
    $('pw-input').value = '';
    state.pendingPw = { full: full.toUpperCase(), prefix: full.slice(0, 5) };
    target = full.slice(0, 5); // ONLY the prefix leaves this page
  }
  if (!target) { toast('Enter a target.'); return; }
  const checked = $$('#src-picker input[type=checkbox]:checked').map((i) => i.value);
  const params = {
    targetClass: tclass, targetType: ttype, target,
    intent: $('t-intent').value.trim(), depth: state.depth,
    excludeSources: state.sources.filter((s) => !checked.includes(s.id)).map((s) => s.id),
    ownership: $('att-own').value.trim() || null,
    authorization: $('att-auth').value.trim() || null,
  };
  $('refusal-card').hidden = true;
  $('results-card').hidden = true;
  const r = await localActions.osintRunCreate(params);
  if (!r || !r.ok) {
    if (r && (r.code === 'scope_refused' || r.code === 'needs_ownership' || r.code === 'needs_attestation')) {
      showRefusal(r);
    } else if (r && r.code === 'feature_off') {
      toast('OSINT pipeline is off in Master Controls.');
    } else {
      toast(`Run failed: ${(r && r.message) || 'bridge error'}`);
    }
    return;
  }
  showBanner(r.banner);
  state.current = r.runId;
  pollStatus(r.runId);
}
function showRefusal(r) {
  $('refusal-card').hidden = false;
  $('ref-rule').textContent = r.rule || r.code;
  $('ref-msg').textContent = r.message || 'Refused.';
  $('ref-alt').textContent = r.alternative || '';
  const box = $('ref-actions');
  box.innerHTML = '';
  const mk = (label, fn) => {
    const b = document.createElement('button');
    b.className = 'gbtn sm'; b.textContent = label;
    b.addEventListener('click', fn); box.appendChild(b);
  };
  mk('Scan my own identity', () => {
    $('t-class').value = 'self_audit'; syncTypes();
    $('att-own').focus();
  });
  if (r.code === 'needs_ownership') mk('Fill ownership ↓', () => $('att-own').focus());
  if (r.code === 'needs_attestation') mk('Fill authorization ↓', () => $('att-auth').focus());
  if (r.banner) showBanner(r.banner);
  loadAudit();
}
async function onCancel() {
  if (!state.current) return;
  await localActions.osintRunCancel(state.current);
  toast('Cancellation requested.');
}
function pollStatus(runId) {
  clearInterval(state.pollTimer);
  $('progress-card').hidden = false;
  const tick = async () => {
    let s;
    try { s = await q(`/api/db/osint/runs/${encodeURIComponent(runId)}/status`); }
    catch { return; }
    if (!s || !s.ok) return;
    const p = s.progress || {};
    $('progress-bar').style.width = `${p.pct || 0}%`;
    $('progress-line').textContent = `${s.state} · ${p.doneSources || 0}/${p.totalSources || 0} sources`;
    if (['done', 'partial', 'failed', 'cancelled', 'refused'].includes(s.state)) {
      clearInterval(state.pollTimer);
      $('progress-card').hidden = true;
      if (s.state === 'failed') toast('Run failed — see degraded notes.');
      await loadResults(runId);
      await refreshRuns();
    }
  };
  tick();
  state.pollTimer = setInterval(tick, 2000);
}

/* ── results ────────────────────────────────────────────────────────── */
function wireResults() {
  $$('.rtab').forEach((b) => b.addEventListener('click', () => {
    $$('.rtab').forEach((x) => x.classList.toggle('active', x === b));
    $$('.rpane').forEach((p) => p.classList.toggle('active', p.dataset.rtab === b.dataset.rtab));
  }));
  $('btn-refresh-runs').addEventListener('click', refreshRuns);
  $('btn-exp-json').addEventListener('click', () => onExport('json'));
  $('btn-exp-pdf').addEventListener('click', () => onExport('pdf'));
  $('btn-del-run').addEventListener('click', onDelete);
}
async function loadResults(runId) {
  const r = await q(`/api/db/osint/runs/${encodeURIComponent(runId)}/results`);
  if (!r || !r.ok) { toast('Could not load results.'); return; }
  state.current = runId;
  showBanner(r.banner);
  $('results-card').hidden = false;
  renderFindings(r.findings || []);
  renderGraph(r.entities || [], r.links || [], r.findings || []);
  renderTimeline(r.timeline || []);
  renderReport(r);
}
function maskedChip(v) {
  return /…••{2,4}|redacted/i.test(String(v || '')) ? ' <span class="mchip">masked</span>' : '';
}
function renderFindings(findings) {
  $('n-find').textContent = String(findings.length);
  const host = $('r-findings');
  host.innerHTML = LABELS.map((label) => {
    const fs = findings.filter((f) => f.label === label);
    if (!fs.length) return '';
    return `<div class="fgroup g-${label}"><h4>${label.toUpperCase()} (${fs.length})</h4>${fs.map((f) => `
      <div class="finding" data-fid="${esc(f.id)}">
        <button><span>${esc(f.title)}${maskedChip(f.detail)}</span><span class="evn">${(f.evidence || []).length} evidence</span></button>
        <div class="evlist">
          <p>${esc(f.detail)}</p>
          ${(f.evidence || []).map((e) => `
            <div class="ev">
              <span class="esrc">${esc(e.source)}</span> · <span class="etime">${fmtT(e.observed_at)}</span>
              <div>${esc(e.value)}${maskedChip(e.value)}</div>
              <div class="etime">ref: ${esc(e.raw_ref)}</div>
              <div class="eder">${esc((e.derivation || []).join(' → '))}</div>
              <div class="ebar"><i style="width:${Math.round((e.confidence || 0) * 100)}%"></i></div>
            </div>`).join('')}
        </div>
      </div>`).join('')}</div>`;
  }).join('') || '<p class="dim">No findings.</p>';
  $$('.finding > button', host).forEach((b) => b.addEventListener('click', () => {
    b.parentElement.classList.toggle('open');
  }));
}
function edgeColor(w) {
  w = Number(w || 0);
  return w >= 0.85 ? '#22c55e' : w >= 0.6 ? '#eab308' : '#6b7280';
}
function renderGraph(entities, links, findings) {
  const svg = $('graph-svg');
  const W = 640, H = 380;
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  const panel = $('graph-panel');
  panel.hidden = true;
  if (!entities.length) {
    svg.innerHTML = `<text x="20" y="30" fill="#93a0bd" font-size="13">No entities — run sources that emit relations (DNS, RDAP, CT).</text>`;
    return;
  }
  const nodes = entities.slice(0, 60);
  const ids = new Set(nodes.map((n) => n.id));
  const edges = links.filter((l) => ids.has(l.from_entity) && ids.has(l.to_entity));
  const degree = {};
  edges.forEach((l) => { degree[l.from_entity] = (degree[l.from_entity] || 0) + 1; degree[l.to_entity] = (degree[l.to_entity] || 0) + 1; });
  const center = nodes.slice().sort((a, b) => (degree[b.id] || 0) - (degree[a.id] || 0))[0];
  const pos = { [center.id]: [W / 2, H / 2] };
  const rest = nodes.filter((n) => n.id !== center.id);
  rest.forEach((n, i) => {
    const a = (2 * Math.PI * i) / Math.max(rest.length, 1);
    const rx = W / 2 - 90, ry = H / 2 - 60;
    pos[n.id] = [W / 2 + rx * Math.cos(a), H / 2 + ry * Math.sin(a)];
  });
  const byId = Object.fromEntries(nodes.map((n) => [n.id, n]));
  let html = `<g id="gworld" transform="translate(${state.graphT.x},${state.graphT.y}) scale(${state.graphT.k})">`;
  edges.forEach((l) => {
    const a = pos[l.from_entity], b = pos[l.to_entity];
    if (!a || !b) return;
    html += `<line class="glink" x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}" stroke="${edgeColor(l.weight)}"><title>${esc(l.relation)} (${Number(l.weight || 0).toFixed(2)})</title></line>`;
  });
  nodes.forEach((n) => {
    const [x, y] = pos[n.id];
    const lbl = String(n.display || n.key || '').slice(0, 22);
    html += `<g class="gnode" data-nid="${esc(n.id)}" transform="translate(${x},${y})"><circle r="${n.id === center.id ? 16 : 11}"/><text y="30" text-anchor="middle">${esc(lbl)}</text><title>${esc(n.type)}: ${esc(n.display || '')}</title></g>`;
  });
  svg.innerHTML = html + '</g>';
  // pan + zoom
  let drag = null;
  svg.onmousedown = (e) => { drag = [e.clientX, e.clientY, state.graphT.x, state.graphT.y]; };
  window.onmouseup = () => { drag = null; };
  svg.onmousemove = (e) => {
    if (!drag) return;
    state.graphT.x = drag[2] + (e.clientX - drag[0]);
    state.graphT.y = drag[3] + (e.clientY - drag[1]);
    const g = svg.querySelector('#gworld');
    if (g) g.setAttribute('transform', `translate(${state.graphT.x},${state.graphT.y}) scale(${state.graphT.k})`);
  };
  svg.onwheel = (e) => {
    e.preventDefault();
    state.graphT.k = Math.min(3, Math.max(0.4, state.graphT.k * (e.deltaY < 0 ? 1.1 : 0.9)));
    const g = svg.querySelector('#gworld');
    if (g) g.setAttribute('transform', `translate(${state.graphT.x},${state.graphT.y}) scale(${state.graphT.k})`);
  };
  svg.querySelectorAll('.gnode').forEach((g) => g.addEventListener('click', () => {
    const n = byId[g.getAttribute('data-nid')];
    if (!n) return;
    const attrs = n.attributes || {};
    const rel = findings.filter((f) => (f.entity_ids || []).includes(n.id));
    panel.hidden = false;
    panel.innerHTML = `<h4>${esc(n.display || n.key)}</h4>
      <p class="dim">${esc(n.type)} · ${(n.evidence_ids || []).length} evidence</p>
      ${Object.entries(attrs).slice(0, 10).map(([k, v]) => `<div><b>${esc(k)}:</b> ${esc(String(v).slice(0, 120))}</div>`).join('')}
      ${rel.length ? `<h4>In findings</h4>${rel.map((f) => `<div>· <a href="#" data-openf="${esc(f.id)}">${esc(f.title)}</a></div>`).join('')}` : ''}`;
    panel.querySelectorAll('[data-openf]').forEach((a) => a.addEventListener('click', (e) => {
      e.preventDefault();
      $$('.rtab').forEach((x) => x.classList.toggle('active', x.dataset.rtab === 'findings'));
      $$('.rpane').forEach((p) => p.classList.toggle('active', p.dataset.rtab === 'findings'));
      const el = host_query(a.getAttribute('data-openf'));
      if (el) { el.classList.add('open'); el.scrollIntoView({ block: 'center' }); }
    }));
  }));
}
function host_query(fid) {
  return document.querySelector(`.finding[data-fid="${CSS.escape(fid)}"]`);
}
function renderTimeline(events) {
  $('r-timeline').innerHTML = events.map((e) => `
    <li class="${e.kind === 'asserted' ? 'asserted' : ''}">
      <time>${fmtT(e.at)}${e.kind === 'asserted' ? ' · asserted (weaker)' : ' · observed'}</time>
      ${esc(e.title)}
    </li>`).join('') || '<p class="dim">No dated events.</p>';
}
function renderReport(r) {
  const st = r.stats || {};
  $('rep-score').textContent = st.score ?? '—';
  $('rep-verdict').textContent = st.verdict || r.state;
  $('rep-factors').textContent = (st.factors || []).join(' · ');
  $('rep-degraded').innerHTML = (r.degraded || []).map((d) => `<li>${esc(d)}</li>`).join('') || '<li>none — full coverage</li>';
  $('rep-redact').textContent = `Redactions: ${st.redactionCount || 0} · evidence: ${st.evidenceCount || 0} · cached fetches: ${st.fetchesCached || 0} · took ${st.durationMs || 0} ms`;
  // client-side k-anonymity verdict (the server never sees the password)
  const pv = $('pw-verdict');
  pv.hidden = true;
  if (state.pendingPw) {
    let bucket = 0, hit = null;
    (r.findings || []).forEach((f) => (f.evidence || []).forEach((e) => {
      ((e.attributes || {}).suffixes || []).forEach((s) => {
        bucket++;
        const [suf, cnt] = String(s).split(':');
        if (suf === state.pendingPw.full.slice(5)) hit = cnt;
      });
    }));
    pv.hidden = false;
    pv.innerHTML = hit
      ? `⚠️ This exact password appears <b>${esc(hit)} times</b> in breach corpora. Rotate it everywhere + enable 2FA.`
      : `✓ This exact password was <b>not found</b> (bucket of ${bucket} published suffixes checked locally).`;
  }
}
async function refreshRuns() {
  const r = await q('/api/db/osint/runs?limit=20');
  const runs = (r && r.runs) || [];
  state.runs = runs;
  setPill('pill-count', true, `${runs.length} runs`);
  $('runs-list').innerHTML = runs.map((x) => `
    <div class="runrow" data-run="${esc(x.run_id)}">
      <span>${esc((x.banner && x.banner.targetClass) || x.target_class)} · <b>${esc((x.banner && x.banner.target) || x.target)}</b></span>
      <span class="st ${esc(x.state)}">${esc(x.state)}${x.stats && x.stats.score != null ? ` · ${x.stats.score}` : ''}</span>
    </div>`).join('') || '<p class="dim">None yet.</p>';
  $$('#runs-list .runrow').forEach((el) => el.addEventListener('click', () => {
    loadResults(el.getAttribute('data-run'));
  }));
}
async function onExport(fmt) {
  if (!state.current) return;
  const r = await localActions.osintExport(state.current, fmt);
  if (!r || !r.ok) { toast(`Export failed: ${(r && r.message) || 'error'}`); return; }
  toast(`Saved ${r.file.name} (${r.file.sizeBytes} bytes)`);
  const a = document.createElement('a');
  a.href = r.download;
  a.download = r.file.name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  loadAudit();
}
async function onDelete() {
  if (!state.current) return;
  if (!confirm('Delete this run and all its findings? (The audit keeps an existence record.)')) return;
  const r = await localActions.osintRunDelete(state.current);
  if (!r || !r.ok) { toast(`Delete failed: ${(r && r.message) || 'error'}`); return; }
  $('results-card').hidden = true;
  showBanner(null);
  state.current = null;
  await refreshRuns();
  toast('Run deleted.');
}
async function onUpload(e) {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  if (f.size > 4_000_000) { toast('Image must be ≤ 4 MB.'); return; }
  const b64 = await new Promise((res, rej) => {
    const rd = new FileReader();
    rd.onload = () => res(String(rd.result).split(',', 2)[1] || '');
    rd.onerror = rej;
    rd.readAsDataURL(f);
  });
  const r = await postQ('/api/db/osint/uploads', { name: f.name, b64 });
  if (!r || !r.ok) { toast(`Upload refused: ${(r && r.message) || 'error'}`); return; }
  $('t-target').value = r.ref;
  toast(`Quarantined + hashed (AV: ${r.av}). Ref ${r.ref} set as target.`);
}

/* ── sources + audit views ──────────────────────────────────────────── */
function wireSourcesAudit() {
  $('audit-filter').addEventListener('change', loadAudit);
  $('btn-ret-save').addEventListener('click', async () => {
    const r = await postQ('/api/db/osint/retention', { days: Number($('ret-days').value) || 90 });
    toast(r && r.ok ? `Retention: ${r.retentionDays} days.` : 'Save failed.');
    loadAudit();
  });
  $('btn-purge').addEventListener('click', async () => {
    const r = await postQ('/api/db/osint/retention', { purge: true });
    toast(r && r.ok ? `Purged ${r.runs} run(s).` : 'Purge failed.');
    refreshRuns();
    loadAudit();
  });
}
async function loadSourcesView() {
  const grid = $('sources-grid');
  const r = await q('/api/db/osint/sources');
  if (!r || !r.ok) { grid.innerHTML = '<p class="dim">Registry unavailable.</p>'; return; }
  if (r.retentionDays) $('ret-days').value = r.retentionDays;
  grid.innerHTML = (r.sources || []).map((s) => `
    <div class="srcard ${s.enabled ? '' : 'off'}">
      <div class="row"><h4 style="margin:0;flex:1">${esc(s.name)}</h4>
        <label class="switch" title="Kill switch — immediate, no redeploy">
          <input type="checkbox" data-src="${esc(s.id)}" ${s.enabled ? 'checked' : ''}><i></i>
        </label></div>
      <div><span class="badge ${esc(s.contact)}">${esc(s.contact)}</span>${s.authoritative ? '<span class="badge">authoritative</span>' : ''}<span class="badge">${esc(s.breaker || 'closed')}</span>${s.quota_per_day ? `<span class="badge">quota ${s.quotaLeft ?? '?'}/${s.quota_per_day}</span>` : ''}</div>
      <p>${esc(s.id)} · ${(s.classes || []).join(', ')} · ${esc(s.free_tier || 'free')}</p>
      <p>${esc(s.legal_notes || '')}</p>
    </div>`).join('');
  grid.querySelectorAll('input[data-src]').forEach((t) => t.addEventListener('change', async () => {
    const rr = await postQ(`/api/db/osint/sources/${t.getAttribute('data-src')}`, { enabled: t.checked });
    toast(rr && rr.ok ? `${t.getAttribute('data-src')} ${t.checked ? 'enabled' : 'DISABLED'}.` : 'Toggle failed.');
    loadCaps();
    loadAudit();
  }));
}
async function loadAudit() {
  const kind = $('audit-filter').value;
  const r = await q(`/api/db/osint/audit?limit=80${kind ? `&kind=${encodeURIComponent(kind)}` : ''}`);
  if (!r || !r.ok) return;
  const ch = r.chain || {};
  $('chain-line').textContent = ch.intact ? `chain intact · showing ${(r.entries || []).length}` : `⚠️ CHAIN BREAK at seq ${ch.badSeq} — investigate`;
  $('audit-rows').innerHTML = (r.entries || []).map((e) => `
    <tr><td class="mono">${e.seq}</td><td class="mono">${fmtT(e.at)}</td><td>${esc(e.kind)}</td>
    <td class="mono">${e.run_id ? esc(String(e.run_id).slice(0, 8)) : '—'}</td><td>${esc(e.summary)}</td></tr>`).join('');
}
