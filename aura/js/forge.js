/* NOVA Game Forge — page frontend.
   Talks to the backend only through localActions.forge* (the same gated
   transport as every other AURA action). Never sees an API key. */
import { localActions } from './actions/local-actions.js';

const state = {
  project: null,
  jobId: null,
  pollTimer: null,
  levels: {},
  caps: null,
  lastJobStatus: '',
};

const $ = (id) => document.getElementById(id);

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function notice(text, kind) {
  const el = $('notice');
  el.textContent = text;
  el.className = 'notice' + (kind ? ' ' + kind : '');
  el.classList.remove('hidden');
  clearTimeout(el._h);
  el._h = setTimeout(() => el.classList.add('hidden'), kind === 'bad' ? 12000 : 6000);
}

/* ── tiny markdown (headings, tables, bold, code, quotes, lists) ────── */
function md(src) {
  const lines = String(src || '').split('\n');
  const out = [];
  let inTable = false;
  let inQuote = false;
  const bold = (t) => esc(t)
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/`([^`]+)`/g, '<code>$1</code>');
  for (const raw of lines) {
    const line = raw.replace(/\s+$/, '');
    if (/^\|/.test(line)) {
      const cells = line.split('|').slice(1, -1).map((c) => c.trim());
      if (/^[\s|:-]+$/.test(line)) continue;
      if (!inTable) { out.push('<table>'); inTable = true; }
      out.push('<tr>' + cells.map((c) => '<td>' + bold(c) + '</td>').join('') + '</tr>');
      continue;
    }
    if (inTable) { out.push('</table>'); inTable = false; }
    if (/^>\s?/.test(line)) {
      if (!inQuote) { out.push('<blockquote>'); inQuote = true; }
      out.push(bold(line.replace(/^>\s?/, '')) + '<br>');
      continue;
    }
    if (inQuote) { out.push('</blockquote>'); inQuote = false; }
    if (/^##\s/.test(line)) { out.push('<h2>' + bold(line.slice(3)) + '</h2>'); continue; }
    if (/^#\s/.test(line)) { out.push('<h2>' + bold(line.slice(2)) + '</h2>'); continue; }
    if (!line.trim()) { out.push(''); continue; }
    out.push('<div>' + bold(line) + '</div>');
  }
  if (inTable) out.push('</table>');
  if (inQuote) out.push('</blockquote>');
  return out.join('\n');
}

/* ── status chips ───────────────────────────────────────────────────── */
function chip(status) {
  const el = $('status-chip');
  const labels = (state.caps && state.caps.statuses) || [];
  const found = labels.find((s) => s.id === status);
  el.textContent = found ? found.label : (status || 'planned');
  el.className = 'chip ' + ({
    tested: 'ok',
    running_with_warnings: 'warn',
    build_failed: 'bad',
    generating: 'run',
    planned: '',
    generated_untested: 'warn',
    exported: 'ok',
  }[status] || '');
}

/* ── providers ──────────────────────────────────────────────────────── */
function renderProviders(caps) {
  state.caps = caps;
  const host = $('providers');
  host.innerHTML = (caps.providers || []).map((p) => `
    <div class="provider">
      <div>
        <b>${esc(p.label)}</b> <span class="muted">· ${esc(p.kind)}</span><br>
        <span class="muted">${esc(p.reason || '')}</span>
      </div>
      <span class="pill ${p.available ? 'on' : 'off'}">${p.available ? 'ready' : 'unavailable'}</span>
    </div>`).join('');

  const sel = $('provider');
  const auto = sel.querySelector('option[value="auto"]');
  if (auto) {
    auto.textContent = caps.default
      ? `Auto (${caps.default === 'arena' ? 'Arena AI' : caps.default === 'ollama' ? 'local Ollama' : caps.default})`
      : 'Auto (no provider ready)';
  }
  const hint = $('provider-hint');
  if (!caps.default) {
    hint.innerHTML = 'No generation provider is ready yet — add an Arena key below, or start local Ollama. '
      + 'You can still run the whole pipeline on the bundled <b>ECHO</b> project: '
      + '<button id="demo-link" class="btn small ghost" style="margin-left:6px">Build ECHO (no key)</button>';
    const dl = document.getElementById('demo-link');
    if (dl) dl.onclick = () => startJob(localActions.forgeDemo());
  } else {
    hint.textContent = 'Ready: ' + (caps.providers.find((p) => p.id === caps.default) || {}).label
      + '. Builds take one to three minutes.';
  }
  renderProjectList(caps.projects || []);
}

function renderProjectList(projects) {
  const sel = $('project-select');
  const current = state.project ? state.project.id : '';
  sel.innerHTML = '<option value="">— projects —</option>' + projects.map((p) =>
    `<option value="${esc(p.id)}"${p.id === current ? ' selected' : ''}>${esc(p.title)} · ${esc(p.status)}</option>`
  ).join('');
}

/* ── progress ───────────────────────────────────────────────────────── */
const STAGE_ORDER = ['planning', 'generating', 'validating', 'repairing', 'checkpoint', 'done'];

function renderProgress(steps) {
  const host = $('progress');
  if (!steps || !steps.length) {
    host.innerHTML = '<li class="muted">Nothing built yet.</li>';
    return;
  }
  host.innerHTML = steps.slice(-18).map((s) => {
    const cls = s.kind === 'error' ? 'error' : s.kind === 'warn' ? 'warn' : s.kind === 'ok' ? 'ok' : '';
    const time = new Date((s.t || 0) * 1000).toLocaleTimeString();
    return `<li class="${cls}"><span class="stage">${esc(s.stage)}</span>
      <span>${esc(s.text)}</span><span class="muted" style="margin-left:auto">${time}</span></li>`;
  }).join('');
}

/* ── project loading ────────────────────────────────────────────────── */
async function loadProject(id) {
  if (!id) return;
  const r = await localActions.forgeGet(id);
  if (!r || !r.ok) { notice(r && r.message ? r.message : 'Could not load project.', 'bad'); return; }
  const p = r.project;
  state.project = p;
  $('project-title').textContent = p.title + ' · v' + (p.currentVersion || 1);
  chip(p.status);
  $('blueprint').innerHTML = md(r.project.blueprint || '');
  $('blueprint').classList.remove('muted');

  const sel = $('file-select');
  sel.innerHTML = (p.files || []).map((f) => `<option>${esc(f)}</option>`).join('');
  if (p.files && p.files.length) showFile(p.files[0]);

  const preview = $('preview');
  preview.src = p.previewUrl + '?t=' + Date.now();
  const play = $('play-link');
  play.href = p.playUrl;
  play.classList.remove('disabled');
  $('preview-hint').textContent = p.status === 'tested'
    ? 'Load-tested over HTTP with no errors.'
    : p.status === 'running_with_warnings'
      ? 'It loads, but the build reported warnings — check Project files.'
      : p.status === 'build_failed'
        ? 'This build failed validation — the preview may be blank on purpose.'
        : 'Preview of the saved version.';

  renderVersions(p.versions || [], p.currentVersion);
  $('export-hint').textContent = 'Exports are source-only: no meta, no keys, no logs.';
  if (p.usage && p.usage.note) $('export-hint').textContent += ' ' + p.usage.note;

  if (p.log && p.log.length) {
    renderProgress(p.log.map((l) => ({ stage: 'log', text: l.text, kind: l.kind, t: l.t })));
  }
  const caps = await localActions.forgeCapabilities();
  if (caps && caps.ok) renderProjectList(caps.projects || []);
}

function renderVersions(versions, current) {
  const host = $('versions');
  if (!versions.length) {
    host.innerHTML = '<li class="muted">No versions yet.</li>';
    return;
  }
  host.innerHTML = versions.slice().reverse().map((v) => `
    <li>
      <div><b>v${v.n}</b> <span class="muted">${esc(v.label || '')}</span><br>
        <span class="muted">${esc(v.status)} · ${Math.round((v.bytes || 0) / 1024)} KB</span></div>
      <div class="v-actions">
        <button data-view="${v.n}">View</button>
        <button data-restore="${v.n}">Restore</button>
        <button data-export="${v.n}">ZIP</button>
      </div>
    </li>`).join('');
  host.querySelectorAll('[data-view]').forEach((b) => {
    b.onclick = () => loadProject(state.project.id) && null;
  });
  host.querySelectorAll('[data-restore]').forEach((b) => {
    b.onclick = async () => {
      const r = await localActions.forgeUndo(state.project.id, Number(b.dataset.restore));
      if (r && r.ok) { notice('Restored v' + b.dataset.restore + ' as a new version.', 'ok'); loadProject(state.project.id); }
      else notice((r && r.message) || 'Restore failed.', 'bad');
    };
  });
  host.querySelectorAll('[data-export]').forEach((b) => {
    b.onclick = () => exportZip(Number(b.dataset.export));
  });
}

async function showFile(path) {
  if (!state.project) return;
  const r = await localActions.forgeFile(state.project.id, path);
  $('file-view').textContent = r && r.ok ? r.text : (r && r.message) || 'Could not read file.';
  $('file-view').classList.remove('muted');
}

async function exportZip(version) {
  const r = await localActions.forgeExport(state.project.id, version);
  if (!r || !r.ok) { notice((r && r.message) || 'Export failed.', 'bad'); return; }
  notice(r.message || 'Exported.', 'ok');
  const a = document.createElement('a');
  a.href = r.download;
  a.download = '';
  document.body.appendChild(a);
  a.click();
  a.remove();
  loadProject(state.project.id);
}

/* ── jobs ───────────────────────────────────────────────────────────── */
async function poll(jobId) {
  clearTimeout(state.pollTimer);
  const r = await localActions.forgeJob(jobId);
  if (!r || !r.ok) { notice((r && r.message) || 'Job lost.', 'bad'); return; }
  const job = r.job;
  renderProgress(job.steps || []);
  if (job.status === 'running') {
    chip(job.stage === 'generating' ? 'generating' : 'planned');
    $('status-chip').textContent = 'working · ' + job.stage;
    $('status-chip').className = 'chip run';
    state.pollTimer = setTimeout(() => poll(jobId), 1300);
    return;
  }
  if (job.project && job.project.status) chip(job.project.status);
  if (job.status === 'error') {
    notice(job.error || 'Build failed.', 'bad');
  } else {
    notice('Build finished.', 'ok');
  }
  if (job.projectId) loadProject(job.projectId);
  refreshProviders();
}

async function startJob(promise) {
  const r = await promise;
  if (!r || !r.ok) { notice((r && r.message) || 'Could not start.', 'bad'); return; }
  notice(r.message || 'Started.', 'ok');
  if (r.jobId) poll(r.jobId);
}

/* ── wiring ─────────────────────────────────────────────────────────── */
async function refreshProviders() {
  const caps = await localActions.forgeCapabilities();
  if (caps && caps.ok) renderProviders(caps);
}

function init() {
  $('plan').onclick = async () => {
    const idea = $('idea').value.trim();
    if (!idea) { notice('Write the game idea first.'); return; }
    $('blueprint').textContent = 'Reading the idea…';
    const r = await localActions.forgeSpec(idea);
    if (!r || !r.ok) { $('blueprint').textContent = (r && r.message) || 'Could not read that.'; return; }
    $('blueprint').innerHTML = md(r.blueprint)
      + (r.essential && r.essential.length
        ? '<blockquote><b>Assumed:</b> ' + esc(r.essential[0]) + ' — prototype defaults used.</blockquote>'
        : '');
    $('blueprint').classList.remove('muted');
  };

  $('build').onclick = async () => {
    const idea = $('idea').value.trim();
    if (!idea) { notice('Describe the game first.'); return; }
    const provider = $('provider').value;
    if (provider === 'demo') { startJob(localActions.forgeDemo()); return; }
    startJob(localActions.forgeCreate(idea, { provider }));
  };

  $('send-change').onclick = async () => {
    if (!state.project) { notice('Build or open a project first.'); return; }
    const request = $('change').value.trim();
    if (!request) { notice('Say what to change.'); return; }
    const r = await localActions.forgeModify(state.project.id, request);
    if (!r || !r.ok) { notice((r && r.message) || 'Could not start the change.', 'bad'); return; }
    $('change').value = '';
    notice('Change started — checkpoint saved first.', 'ok');
    poll(r.jobId);
  };

  $('checkpoint').onclick = async () => {
    if (!state.project) { notice('No project open.'); return; }
    const r = await localActions.forgeCheckpoint(state.project.id, 'manual checkpoint');
    if (r && r.ok) { notice('Checkpoint v' + r.version.n + ' saved.', 'ok'); loadProject(state.project.id); }
    else notice((r && r.message) || 'Checkpoint failed.', 'bad');
  };

  $('undo').onclick = async () => {
    if (!state.project) { notice('No project open.'); return; }
    const r = await localActions.forgeUndo(state.project.id);
    if (r && r.ok) { notice('Restored v' + r.restoredFrom + '.', 'ok'); loadProject(state.project.id); }
    else notice((r && r.message) || 'Nothing to undo.', 'bad');
  };

  $('export').onclick = () => {
    if (!state.project) { notice('No project open.'); return; }
    exportZip();
  };

  $('file-select').onchange = (e) => showFile(e.target.value);
  $('reload-preview').onclick = () => {
    if (!state.project) return;
    $('preview').src = state.project.previewUrl + '?t=' + Date.now();
  };
  $('project-select').onchange = (e) => { if (e.target.value) loadProject(e.target.value); };

  $('save-key').onclick = async () => {
    const key = $('arena-key').value.trim();
    if (!key) { notice('Paste the key first.'); return; }
    const r = await localActions.forgeSetKey(key);
    $('arena-key').value = '';
    notice((r && r.message) || (r && r.ok ? 'Key saved.' : 'Could not save.'), r && r.ok ? 'ok' : 'bad');
    refreshProviders();
  };
  $('clear-key').onclick = async () => {
    const r = await localActions.forgeClearKey();
    notice((r && r.message) || 'Key removed.', r && r.ok ? 'ok' : 'bad');
    refreshProviders();
  };
  $('test-arena').onclick = async () => {
    notice('Testing Arena…');
    const r = await localActions.forgeTestProvider('arena');
    notice((r && (r.message || (r.ok ? 'Arena reachable.' : 'Arena unavailable.'))) || 'No answer.',
      r && r.ok ? 'ok' : 'bad');
    refreshProviders();
  };
}

async function boot() {
  const ok = await localActions.init();
  init();
  if (!ok) {
    notice('Local actions are off — start NOVA with serve.py --allow-actions (your Launcher.bat already does).', 'bad');
    return;
  }
  await refreshProviders();
  const caps = state.caps;
  if (caps && caps.projects && caps.projects.length) loadProject(caps.projects[0].id);
}

boot();
