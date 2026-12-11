/**
 * NOVA :: Ecosystem page
 * ======================
 * The client half of server/ecosystem.py.
 *
 * Rules this file follows, because the alternative is a UI that lies:
 *   · A command result is shown as the SERVER reported it. `ok:false` never
 *     renders as a tick, and the server's reason is surfaced verbatim rather
 *     than being replaced with "Done!".
 *   · Health is drawn from `health`, which the server derives from a real
 *     heartbeat timestamp. "unknown" is a first-class state and is drawn
 *     differently from both online and offline.
 *   · Capability chips shown when adding a member come from the KIND defaults;
 *     they are a starting point the user can deselect. What the member claims
 *     is what AURA will send.
 */

import { dbFetch } from './core/db-token.js';

const $ = (id) => document.getElementById(id);
const post = (area, sub, body) => dbFetch(`/api/${area}${sub ? '/' + sub : ''}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body || {}),
  cache: 'no-store',
}).then((r) => r.json());

const api = (sub, body) => dbFetch(`/api/ecosystem${sub ? '/' + sub : ''}`, {
  method: body ? 'POST' : 'GET',
  headers: body ? { 'Content-Type': 'application/json' } : undefined,
  body: body ? JSON.stringify(body) : undefined,
  cache: 'no-store',
}).then((r) => r.json());

const state = {
  workspaces: [],
  providers: {},
  allowHosts: [],
  kinds: {},
  kind: 'speaker',
  caps: new Set(),
  members: [],
};

const esc = (s) => String(s ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/* ══════════════════ notices ══════════════════ */
let noticeTimer = null;
function notice(msg, kind = '') {
  const host = $('notice');
  host.innerHTML = `<div class="note ${kind}">${esc(msg)}</div>`;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => { host.innerHTML = ''; }, 9000);
}

/* ══════════════════ kinds ══════════════════ */
function renderKinds() {
  const host = $('kinds');
  host.innerHTML = Object.entries(state.kinds).map(([id, k]) => `
    <button class="kind ${id === state.kind ? 'on' : ''}" data-kind="${esc(id)}"
            role="radio" aria-checked="${id === state.kind}">
      <i>${esc(k.icon)}</i>${esc(k.label)}
    </button>`).join('');
  $('kind-count').textContent = `${Object.keys(state.kinds).length} kinds`;
}

function selectKind(id) {
  state.kind = id;
  const defaults = state.kinds[id]?.caps || [];
  state.caps = new Set(defaults);
  renderKinds();
  renderCaps();
}

function renderCaps() {
  const all = state.kinds[state.kind]?.caps || [];
  $('cap-pick').innerHTML = all.map((c) => `
    <button class="cap ${state.caps.has(c) ? 'sel' : ''}" data-cap="${esc(c)}"
            style="cursor:pointer">${esc(c)}</button>`).join('')
    || '<span class="mem-k">no capabilities for this kind</span>';
}

/* ══════════════════ members ══════════════════ */
function healthClass(h) {
  return h === 'online' ? 'online' : h === 'offline' ? 'offline' : 'unknown';
}

function renderMembers() {
  const host = $('members');
  $('mem-count').textContent = `${state.members.length}`;
  $('count').textContent = `${state.members.length} member${state.members.length === 1 ? '' : 's'}`;
  $('mem-empty').classList.toggle('hide', state.members.length > 0);

  host.innerHTML = state.members.map((m) => {
    const caps = (m.capabilities || []).map((c) => `<span class="cap">${esc(c)}</span>`).join('');
    const seen = m.lastSeen
      ? new Date(m.lastSeen * 1000).toLocaleTimeString('en-GB', { hour12: false })
      : 'never';
    const noDriver = m.driver === 'manual' || !m.driverConfigured;
    return `
    <div class="mem" data-id="${esc(m.id)}">
      <div class="mem-h">
        <span class="mem-i">${esc(m.icon || '◈')}</span>
        <div>
          <div class="mem-n">${esc(m.name)}</div>
          <div class="mem-k">${esc(m.kindLabel)}${m.room ? ' · ' + esc(m.room) : ''}</div>
        </div>
        <span class="dot ${healthClass(m.health)}" title="${esc(m.health)}"></span>
      </div>
      <div class="caps">${caps || '<span class="mem-k">no capabilities</span>'}</div>
      <div class="kv"><span>Driver</span><b>${esc(m.driver)}</b></div>
      <div class="kv"><span>Address</span><b>${esc(m.address || '—')}</b></div>
      <div class="kv"><span>Last heard</span><b>${esc(seen)}</b></div>
      <div class="kv"><span>Commands sent</span><b>${esc(m.commandsSent ?? 0)}</b></div>
      ${m.lastError ? `<div class="note bad" style="margin-top:9px">${esc(m.lastError)}</div>` : ''}
      <div class="row" style="margin-top:10px">
        <button data-act="ping" data-id="${esc(m.id)}">PING</button>
        <button data-act="cmd" data-id="${esc(m.id)}">SEND…</button>
        <button data-act="rm" data-id="${esc(m.id)}" class="danger">REMOVE</button>
      </div>
      ${noDriver ? `<div class="note warn" style="margin-top:9px">
        No driver: this member is listed for completeness and cannot receive
        commands. Give it an HTTP address, or pair it under Devices.</div>` : ''}
    </div>`;
  }).join('');
}

function renderGroups(groups) {
  const host = $('groups');
  const any = (groups || []).filter((g) => g.members.length);
  $('groups-card').classList.toggle('hide', any.length === 0);
  host.innerHTML = any.map((g) => `
    <button data-group="${esc(g.kind)}">
      ${esc(g.icon)} ALL ${esc(g.label.toUpperCase())} (${g.members.length})
    </button>`).join('');
}

function renderLog(events) {
  const host = $('log');
  if (!events || !events.length) { host.innerHTML = '<div>No events yet.</div>'; return; }
  host.innerHTML = events.map((e) => {
    const t = new Date(e.at * 1000).toLocaleTimeString('en-GB', { hour12: false });
    const bits = Object.entries(e)
      .filter(([k]) => k !== 'at' && k !== 'kind')
      .map(([k, v]) => `${k}=${v}`).join(' ');
    return `<div><span class="t">${t}</span>${esc(e.kind)} ${esc(bits)}</div>`;
  }).join('');
}


/* ══════════════════ workspace ══════════════════ */
function renderWorkspaces(d) {
  state.workspaces = d.workspaces || [];
  state.providers = d.providers || {};
  const assigned = d.assignments || {};

  $('ws-count').textContent = `${state.workspaces.length}`;

  const provSel = $('ws-provider');
  if (!provSel.options.length) {
    provSel.innerHTML = Object.entries(state.providers).map(([id, p]) => `
      <option value="${esc(id)}" ${p.available ? '' : 'disabled'}>
        ${esc(p.label)}${p.available ? '' : ' — unavailable'}
      </option>`).join('');
  }
  const vm = state.providers.vm || {};
  $('ws-provider-note').innerHTML = vm.available
    ? `<div class="note good">A hypervisor was found — VM workspaces are available.</div>`
    : `<div class="note warn">No hypervisor found (${esc(Object.keys(vm.drivers || {}).join(', ') || 'none' )}),
         so VM workspaces are disabled rather than faked. The sandbox provider
         needs nothing and works now.</div>`;

  const auraAssigned = assigned.aura;
  $('ws-assign').innerHTML = state.workspaces.length ? `
    <div class="row" style="margin-bottom:10px">
      <span class="mem-k">AURA ACTS IN</span>
      <select id="ws-assign-sel" style="width:auto;min-width:180px">
        <option value="">— no workspace (unconfined) —</option>
        ${state.workspaces.map((w) => `
          <option value="${esc(w.id)}" ${w.id === auraAssigned ? 'selected' : ''}>
            ${esc(w.name)} (${esc(w.provider)})
          </option>`).join('')}
      </select>
    </div>` : '';

  $('ws-list').innerHTML = state.workspaces.map((w) => `
    <div class="mem" style="margin-bottom:9px">
      <div class="mem-h">
        <span class="mem-i">${w.provider === 'vm' ? '🖥' : '📁'}</span>
        <div>
          <div class="mem-n">${esc(w.name)}</div>
          <div class="mem-k">${esc(w.provider)}${w.assignedTo?.length ? ' · ' + esc(w.assignedTo.join(', ')) : ''}</div>
        </div>
      </div>
      <div class="kv"><span>Path</span><b style="font-size:10px">${esc(w.path)}</b></div>
      ${w.vm ? `<div class="kv"><span>VM state</span><b>${esc(w.vm.state)}</b></div>` : ''}
      <div class="row" style="margin-top:9px">
        ${w.provider === 'vm' ? `
          <button data-ws="start" data-id="${esc(w.id)}">START</button>
          <button data-ws="stop" data-id="${esc(w.id)}">STOP</button>` : ''}
        <button data-ws="rm" data-id="${esc(w.id)}" class="danger">DELETE</button>
      </div>
    </div>`).join('') || '<div class="empty">No workspaces yet.</div>';
}

function renderBrowser(d) {
  state.allowHosts = d.hosts || [];
  $('br-hosts').innerHTML = state.allowHosts.length
    ? state.allowHosts.map((h) => `
        <button class="cap sel" data-unallow="${esc(h)}" title="Remove from allowlist">
          ${esc(h)} ✕
        </button>`).join('')
    : '<span class="mem-k">no hosts allowed — nothing is reachable</span>';
}

async function loadWorkspace() {
  try {
    const w = await post('workspace', 'summary');
    if (w.ok) renderWorkspaces(w);
    else notice(w.message || 'Workspace unavailable.', 'bad');
  } catch (e) { notice(`Workspace unavailable: ${e.message}`, 'bad'); }
  try {
    const b = await post('browser', 'summary');
    if (b.ok) renderBrowser(b);
  } catch { /* the browser panel is optional */ }
}

async function createWorkspace() {
  const name = $('ws-name').value.trim();
  if (!name) { notice('Name the workspace first.', 'warn'); return; }
  const provider = $('ws-provider').value;
  const r = await post('workspace', 'create', { name, provider });
  if (!r.ok) { notice(r.message || 'Could not create it.', 'bad'); return; }
  $('ws-name').value = '';
  notice(`Workspace “${r.workspace.name}” created.`, 'good');
  loadWorkspace();
}

async function assignWorkspace(id) {
  const r = await post('workspace', 'assign', { subsystem: 'aura', id: id || null });
  notice(r.ok
    ? (id ? `AURA now acts inside “${id}”.` : 'AURA is no longer confined to a workspace.')
    : (r.message || 'Could not assign.'), r.ok ? 'good' : 'bad');
  loadWorkspace();
}

async function workspaceAction(act, id) {
  if (act === 'rm') {
    if (!confirm(`Delete workspace “${id}” and everything inside it?\n\nThis cannot be undone.`)) return;
    const r = await post('workspace', 'destroy', { id });
    notice(r.ok ? r.message : (r.message || 'Could not delete.'), r.ok ? 'good' : 'bad');
  } else {
    const r = await post('workspace', 'vm', { id, action: act });
    notice(r.ok ? `VM ${act} succeeded.` : (r.message || `VM ${act} failed.`),
           r.ok ? 'good' : 'bad');
  }
  loadWorkspace();
}

/* ══════════════════ confined browser ══════════════════ */
async function allowHost() {
  const h = $('br-host').value.trim();
  if (!h) return;
  const r = await post('browser', 'allow', { host: h });
  if (!r.ok) { notice(r.message || 'Could not allow that host.', 'bad'); return; }
  $('br-host').value = '';
  renderBrowser(r);
  notice(`“${h}” allowed.`, 'good');
}

async function disallowHost(h) {
  const r = await post('browser', 'disallow', { host: h });
  renderBrowser(r);
}

async function browse(mode) {
  const url = $('br-url').value.trim();
  if (!url) return;
  const out = $('br-out');
  out.innerHTML = '<div class="note">Loading…</div>';
  const r = await post('browser', mode === 'render' ? 'render' : 'text', { url });
  if (!r.ok) {
    out.innerHTML = `<div class="note ${r.refused ? 'warn' : 'bad'}">${esc(r.message || 'Refused.')}</div>`;
    return;
  }
  if (mode === 'render') {
    // No allow-same-origin: the frame is opaque, so it cannot reach this page.
    out.innerHTML = `
      <div class="note" style="margin-bottom:8px">${esc(r.note || '')}</div>
      <iframe src="${esc(r.url)}" sandbox="${esc(r.sandbox)}"
              referrerpolicy="no-referrer"
              style="width:100%;height:420px;border:1px solid var(--edge);border-radius:12px;background:#fff">
      </iframe>`;
  } else {
    out.innerHTML = `
      <div class="note" style="margin-bottom:8px">
        ${esc(r.title || r.url)} — ${esc(r.status)} · ${esc(r.chars)} chars
        ${r.chain?.length > 1 ? ` · ${r.chain.length} hops (each re-checked)` : ''}
      </div>
      <textarea readonly style="min-height:220px">${esc(r.text || '(no text)')}</textarea>`;
  }
}

/* ══════════════════ load ══════════════════ */
async function refresh() {
  try {
    const d = await api('');
    if (!d.ok) { notice(d.message || 'Could not load the ecosystem.', 'bad'); return; }
    state.kinds = d.kinds || {};
    state.members = d.members || [];
    if (!state.caps.size) state.caps = new Set(state.kinds[state.kind]?.caps || []);
    renderKinds();
    renderCaps();
    renderMembers();
    renderGroups(d.groups);
    renderLog(d.events);
  } catch (e) {
    notice(`Ecosystem unavailable: ${e.message}`, 'bad');
  }
}

/* ══════════════════ actions ══════════════════ */
async function addMember() {
  const name = $('f-name').value.trim();
  if (!name) { notice('Give the member a name.', 'warn'); return; }
  const driver = $('f-driver').value;
  const address = $('f-addr').value.trim();
  if (driver === 'http' && !address) {
    notice('An HTTP member needs an address to POST to.', 'warn');
    return;
  }
  const r = await api('register', {
    name, kind: state.kind, driver, address,
    room: $('f-room').value.trim(),
    capabilities: [...state.caps],
  });
  if (!r.ok) { notice(r.message || 'Could not add that member.', 'bad'); return; }
  $('f-name').value = ''; $('f-addr').value = ''; $('f-room').value = '';
  notice(`Added “${r.member.name}”.`, 'good');
  refresh();
}

async function ping(m) {
  // A ping is a heartbeat, which is the member telling us it is alive. If it
  // has no driver there is nothing to ping, and we say that instead of
  // pretending the ping succeeded.
  const r = await api('heartbeat', { id: m.id });
  if (r.ok) {
    notice(`“${m.name}” is reachable.`, 'good');
  } else {
    notice(r.message || `“${m.name}” did not respond.`, 'bad');
  }
  refresh();
}

async function sendCommand(m) {
  const cap = prompt(
    `Send which command to “${m.name}”?\n\nAvailable: ${(m.capabilities || []).join(', ')}`,
    (m.capabilities || [])[0] || '');
  if (!cap) return;
  if (!(m.capabilities || []).includes(cap)) {
    notice(`“${m.name}” does not declare “${cap}”.`, 'warn');
    return;
  }
  const raw = prompt('Parameters as JSON (leave blank for none):', '{}');
  if (raw === null) return;
  let params = {};
  if (raw.trim()) {
    try { params = JSON.parse(raw); }
    catch { notice('That is not valid JSON — nothing was sent.', 'bad'); return; }
  }
  const r = await api('send', { id: m.id, command: cap, params });
  if (r.ok) {
    notice(`“${cap}” delivered to “${m.name}”.${r.status ? ` (${r.status})` : ''}`, 'good');
  } else {
    notice(r.message || `“${cap}” was not delivered to “${m.name}”.`, 'bad');
  }
  refresh();
}

async function removeMember(m) {
  if (!confirm(`Remove “${m.name}” from the ecosystem?\n\nThis forgets the member; it does not touch the device itself.`)) return;
  const r = await api('unregister', { id: m.id });
  notice(r.ok ? `Removed “${m.name}”.` : (r.message || 'Could not remove.'), r.ok ? 'good' : 'bad');
  refresh();
}

async function groupCommand(kind) {
  const host = state.members.filter((m) => m.kind === kind);
  const caps = [...new Set(host.flatMap((m) => m.capabilities || []))];
  const cap = prompt(`Send which command to every ${kind}?\n\nAvailable: ${caps.join(', ')}`, caps[0] || '');
  if (!cap) return;
  const r = await api('send-group', { kind, command: cap, params: {} });
  notice(r.ok
    ? `Delivered to ${r.sent} of ${r.sent + r.failed}.`
    : `Nothing was delivered (${r.message || r.failed + ' failed'}).`,
    r.ok ? 'good' : 'bad');
  refresh();
}

/* ══════════════════ wiring ══════════════════ */
$('kinds').addEventListener('click', (e) => {
  const b = e.target.closest('[data-kind]');
  if (b) selectKind(b.dataset.kind);
});

$('cap-pick').addEventListener('click', (e) => {
  const b = e.target.closest('[data-cap]');
  if (!b) return;
  const c = b.dataset.cap;
  state.caps.has(c) ? state.caps.delete(c) : state.caps.add(c);
  renderCaps();
});

$('f-driver').addEventListener('change', (e) => {
  const http = e.target.value === 'http';
  $('addr-wrap').style.opacity = http ? '1' : '.45';
  $('f-addr').disabled = !http;
});

$('members').addEventListener('click', (e) => {
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const m = state.members.find((x) => x.id === b.dataset.id);
  if (!m) return;
  if (b.dataset.act === 'ping') ping(m);
  if (b.dataset.act === 'cmd') sendCommand(m);
  if (b.dataset.act === 'rm') removeMember(m);
});

$('groups').addEventListener('click', (e) => {
  const b = e.target.closest('[data-group]');
  if (b) groupCommand(b.dataset.group);
});

$('btn-add').addEventListener('click', addMember);

// workspace + browser wiring
$('ws-add')?.addEventListener('click', createWorkspace);
$('ws-assign')?.addEventListener('change', (e) => {
  if (e.target.id === 'ws-assign-sel') assignWorkspace(e.target.value);
});
$('ws-list')?.addEventListener('click', (e) => {
  const b = e.target.closest('[data-ws]');
  if (b) workspaceAction(b.dataset.ws, b.dataset.id);
});
$('br-allow')?.addEventListener('click', allowHost);
$('br-hosts')?.addEventListener('click', (e) => {
  const b = e.target.closest('[data-unallow]');
  if (b) disallowHost(b.dataset.unallow);
});
$('br-render')?.addEventListener('click', () => browse('render'));
$('br-text')?.addEventListener('click', () => browse('text'));
$('btn-refresh').addEventListener('click', refresh);

loadWorkspace();
refresh();
setInterval(refresh, 15000);
