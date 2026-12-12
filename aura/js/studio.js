/**
 * NOVA :: Studio  (video production, client half)
 * ==============================================
 * The server decides the SHOTS. This file decides how they are drawn, and —
 * for the webcanvas renderer — actually encodes the video.
 *
 * THE RECORDER IS REAL
 * --------------------
 * `recordVideo()` draws every shot to a canvas at the board's true resolution,
 * pushes each frame through `canvas.captureStream()`, and lets MediaRecorder
 * encode it into a .webm the user downloads. No ffmpeg, no server, no
 * dependencies. That is why webcanvas is the default renderer rather than a
 * fallback: it is the one that always works.
 *
 * What it deliberately does NOT do is claim a soundtrack. A silent .webm is
 * labelled silent.
 */

import { dbFetch } from './core/db-token.js';

const $ = (id) => document.getElementById(id);

const api = (sub, body) => dbFetch(`/api/video${sub ? '/' + sub : ''}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body || {}),
  cache: 'no-store',
}).then((r) => r.json());

const esc = (s) => String(s ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/* ══════════════ state ══════════════ */
const state = {
  style: 'cinematic',
  aspect: '16:9',
  scenes: [],
  caps: null,
  board: null,
  current: 0,
  projectId: null,
  recording: false,
};

const DEFAULT_SCENES = [
  { kind: 'title', title: 'The Long Night', caption: 'A short film', seconds: 5, transition: 'fade' },
  { title: 'It began quietly', speech: 'Nobody noticed at first.', seconds: 6, transition: 'fade' },
  { title: 'Then the sky went dark', caption: '3:14 AM', speech: 'The lights failed one street at a time.', seconds: 8, transition: 'wipe' },
  { kind: 'outro', title: '...', speech: 'More tomorrow.', seconds: 4, transition: 'fade' },
];

/* ══════════════ notices ══════════════ */
const notice = (host, msg, kind = '') => {
  const el = $(host);
  if (el) el.innerHTML = msg ? `<div class="note ${kind}">${esc(msg)}</div>` : '';
};

/* ══════════════ styles + aspects ══════════════ */
function renderStyles() {
  const styles = state.caps?.styles || {};
  $('style-pick').innerHTML = Object.entries(styles).map(([id, s]) => `
    <button data-style="${esc(id)}" class="${id === state.style ? 'on' : ''}"
            title="${esc(s.note || '')}">
      <span class="swatch" style="background:${esc(styleSwatch(id))}"></span>
      ${esc(s.label)}
    </button>`).join('');
}

function styleSwatch(id) {
  const g = {
    cinematic: 'linear-gradient(90deg,#08080c,#f0b429)',
    documentary: 'linear-gradient(90deg,#0d1117,#58a6ff)',
    retro: 'linear-gradient(90deg,#12070a,#ff5f56)',
    neon: 'linear-gradient(90deg,#05010d,#22e6ff)',
    light: 'linear-gradient(90deg,#f7f7f4,#d1365b)',
  };
  return g[id] || '#333';
}

function renderAspects() {
  const a = state.caps?.aspects || {};
  $('f-aspect').innerHTML = Object.entries(a)
    .map(([k, v]) => `<option value="${esc(k)}">${esc(v.label)} — ${v.w}×${v.h}</option>`)
    .join('');
  $('f-aspect').value = state.aspect;
}

/* ══════════════ the scene editor ══════════════ */
const TRANS = ['cut', 'fade', 'slide', 'zoom', 'wipe'];

function renderScenes() {
  $('scene-count').textContent = state.scenes.length ? `(${state.scenes.length})` : '';
  $('scenes').innerHTML = state.scenes.map((s, i) => `
    <div class="scene" data-i="${i}">
      <div class="scene-head">
        <span class="scene-n">${String(i + 1).padStart(2, '0')}</span>
        <input data-k="title" value="${esc(s.title || '')}" placeholder="What the audience reads"
               style="flex:1;padding:6px 9px;font-size:12.5px">
        <span class="scene-time">${(Number(s.seconds) || 0).toFixed(1)}s</span>
        <button class="del" data-del="${i}" title="Remove this shot">✕</button>
      </div>
      <div class="mini">
        <div>
          <label class="f">Caption</label>
          <input data-k="caption" value="${esc(s.caption || '')}" placeholder="3:14 AM">
        </div>
        <div>
          <label class="f">Seconds</label>
          <input data-k="seconds" type="number" min="0.4" max="120" step="0.1"
                 value="${esc(s.seconds)}">
        </div>
      </div>
      <div style="margin-top:7px">
        <label class="f">Narration (spoken over this shot)</label>
        <textarea data-k="speech" placeholder="What NOVA says here">${esc(s.speech || '')}</textarea>
      </div>
      <div class="mini">
        <div>
          <label class="f">Transition in</label>
          <select data-k="transition">
            ${TRANS.map(t => `<option value="${t}" ${s.transition === t ? 'selected' : ''}>${t}</option>`).join('')}
          </select>
        </div>
        <div>
          <label class="f">Image (optional)</label>
          <input data-k="image" value="${esc(s.image || '')}" placeholder="path or URL">
        </div>
      </div>
    </div>`).join('') || '<div class="note">No shots yet. Add one, or LOAD EXAMPLE.</div>';
}

/* ══════════════ preview drawing ══════════════ */
/* ONE drawing function, used by both the preview and the recorder, so what you
   preview is what gets encoded. Two drawing paths would drift. */
function drawScene(ctx, board, index, W, H, t = 0) {
  const sc = board.scenes[index];
  const st = board.styleSpec;
  ctx.save();

  const grad = ctx.createLinearGradient(0, 0, W, H);
  grad.addColorStop(0, st.gradient[0]);
  grad.addColorStop(1, st.gradient[1]);
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, W, H);

  const pad = W * 0.08;
  const titlePx = Math.max(28, Math.min(96, W * 0.055));
  const bodyPx = Math.max(16, Math.min(40, W * 0.024));
  const smallPx = Math.max(11, Math.min(22, W * 0.014));
  const accent = sc.accent || st.accent;

  // One footer for every kind — the branches above return early, so a copy
  // per branch would drift the moment one of them changed.
  const footer = () => {
    ctx.textAlign = 'left';
    ctx.fillStyle = accent;
    ctx.fillRect(pad, H - pad - 40, W * 0.12, 3);
    ctx.fillStyle = st.muted;
    ctx.font = `${smallPx}px monospace`;
    const kindTag = kind !== 'shot' ? `   ${kind}` : '';
    ctx.fillText(
      `${String(index + 1).padStart(2, '0')} / ${String(board.scenes.length).padStart(2, '0')}   `
      + `${sc.start.toFixed(1)}s-${sc.end.toFixed(1)}s   ${sc.transition}${kindTag}`,
      pad, H - pad);
    if (st.letterbox) {
      const bar = H * 0.06;
      ctx.fillStyle = '#000';
      ctx.fillRect(0, 0, W, bar);
      ctx.fillRect(0, H - bar, W, bar);
    }
  };

  let y = H * 0.36;

  // ── kind-aware layouts ────────────────────────────────────────────────
  // These mirror scene_svg() in server/video.py on purpose. The preview, the
  // recorded frames and the exported still must show the same picture, or the
  // storyboard is lying about what you are going to get.
  const kind = sc.kind || 'shot';

  if (kind === 'stat') {
    const figure = String(sc.title || sc.caption || '').slice(0, 12);
    const label = sc.title ? sc.caption : sc.speech;
    const figPx = Math.max(64, Math.min(W * 0.26, H * 0.34));
    const figBase = H * 0.5;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = accent;
    ctx.font = `700 ${figPx}px ${st.font}`;
    ctx.fillText(figure, W / 2, figBase);
    // clear of the descenders: see the same calculation in video.py
    const ruleY = figBase + figPx * 0.24 + 10;
    ctx.fillRect(W / 2 - W * 0.05, ruleY, W * 0.10, 3);
    if (label) {
      ctx.globalAlpha = 0.85;
      ctx.fillStyle = st.muted;
      ctx.font = `${bodyPx}px ${st.font}`;
      let ly = ruleY + bodyPx * 2.0;
      for (const line of wrapText(ctx, label, W - pad * 2).slice(0, 2)) {
        ctx.fillText(line, W / 2, ly);
        ly += bodyPx * 1.5;
      }
      ctx.globalAlpha = 1;
    }
    ctx.textAlign = 'left';
    footer();
    return;
  }

  if (kind === 'quote') {
    const quotePx = Math.max(20, Math.min(52, W * 0.032));
    const q = sc.caption || sc.title;
    const attribution = sc.caption ? sc.title : sc.speech;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    let ly = H * 0.30;
    ctx.globalAlpha = 0.45;
    ctx.fillStyle = accent;
    ctx.font = `${quotePx * 2.4}px ${st.font}`;
    ctx.fillText('\u201C', pad, ly - quotePx * 0.4);
    ctx.globalAlpha = 1;
    ly += quotePx * 0.6;
    ctx.fillStyle = st.fg;
    ctx.font = `italic ${quotePx}px ${st.font}`;
    for (const line of wrapText(ctx, q, W - pad * 2).slice(0, 5)) {
      ctx.fillText(line, pad, ly);
      ly += quotePx * 1.4;
    }
    if (attribution) {
      ctx.fillStyle = accent;
      ctx.font = `${bodyPx}px ${st.font}`;
      ctx.fillText(`\u2014 ${String(attribution).slice(0, 70)}`, pad, ly + quotePx * 0.5);
    }
    footer();
    return;
  }

  if (kind === 'title') {
    let ty = H * 0.46;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'alphabetic';
    ctx.fillStyle = st.fg;
    ctx.font = `700 ${titlePx}px ${st.font}`;
    for (const line of wrapText(ctx, sc.title || board.title, W - pad * 2).slice(0, 2)) {
      ctx.fillText(line, W / 2, ty);
      ty += titlePx * 1.2;
    }
    ctx.fillStyle = accent;
    ctx.fillRect(W / 2 - W * 0.06, ty - titlePx * 0.4, W * 0.12, 4);
    let cy = ty + bodyPx * 1.4;
    if (sc.caption) {
      ctx.fillStyle = st.muted;
      ctx.font = `${bodyPx}px ${st.font}`;
      for (const line of wrapText(ctx, sc.caption, W - pad * 2).slice(0, 2)) {
        ctx.fillText(line, W / 2, cy);
        cy += bodyPx * 1.5;
      }
    }
    ctx.textAlign = 'left';
    footer();
    return;
  }

  if (sc.image) {
    const bh = H * 0.34;
    ctx.strokeStyle = accent;
    ctx.globalAlpha = 0.55;
    ctx.lineWidth = 2;
    ctx.setLineDash([8, 6]);
    ctx.strokeRect(pad, pad, W - pad * 2, bh);
    ctx.setLineDash([]);
    ctx.globalAlpha = 0.85;
    ctx.fillStyle = accent;
    ctx.font = `${smallPx}px monospace`;
    ctx.textAlign = 'center';
    ctx.fillText(`IMAGE · ${String(sc.image).slice(0, 70)}`, W / 2, pad + bh / 2);
    ctx.textAlign = 'left';
    ctx.globalAlpha = 1;
    y = pad + bh + titlePx;
  }

  ctx.textAlign = 'left';
  ctx.textBaseline = 'alphabetic';

  if (sc.title) {
    ctx.fillStyle = st.fg;
    ctx.font = `600 ${titlePx}px ${st.font}`;
    for (const line of wrapText(ctx, sc.title, W - pad * 2).slice(0, 3)) {
      ctx.fillText(line, pad, y);
      y += titlePx * 1.18;
    }
    y += titlePx * 0.25;
  }

  if (sc.caption) {
    ctx.fillStyle = accent;
    ctx.font = `${bodyPx}px ${st.font}`;
    for (const line of wrapText(ctx, sc.caption, W - pad * 2).slice(0, 3)) {
      ctx.fillText(line, pad, y);
      y += bodyPx * 1.45;
    }
    y += bodyPx * 0.4;
  }

  if (sc.speech) {
    ctx.fillStyle = st.muted;
    ctx.font = `${smallPx}px ${st.font}`;
    for (const line of wrapText(ctx, sc.speech, W - pad * 2).slice(0, 5)) {
      ctx.fillText(line, pad, y);
      y += smallPx * 1.6;
    }
  }

  ctx.restore();
}

function wrapText(ctx, text, maxWidth) {
  const words = String(text || '').split(/\s+/).filter(Boolean);
  const lines = [];
  let cur = '';
  for (const w of words) {
    const test = cur ? cur + ' ' + w : w;
    if (ctx.measureText(test).width <= maxWidth || !cur) cur = test;
    else { lines.push(cur); cur = w; }
  }
  if (cur) lines.push(cur);
  return lines;
}

function drawPreview() {
  const board = state.board;
  const stage = $('stage');
  if (!board || !board.scenes?.length) {
    stage.innerHTML = '<div class="hint">Add a shot, then press STORYBOARD.</div>';
    return;
  }
  const i = Math.min(state.current, board.scenes.length - 1);
  const W = board.size.w;
  const H = board.size.h;
  let c = stage.querySelector('canvas');
  if (!c) {
    stage.innerHTML = '';
    c = document.createElement('canvas');
    stage.appendChild(c);
  }
  c.width = W;
  c.height = H;
  // Display size is CSS-constrained; the backing store stays at true size so
  // the export is not a blurry upscale of the preview.
  c.style.width = '100%';
  c.style.maxHeight = '62vh';
  c.style.objectFit = 'contain';
  const ctx = c.getContext('2d');
  drawScene(ctx, board, i, W, H);
  renderStrip();
}

function renderStrip() {
  const board = state.board;
  if (!board) { $('strip').innerHTML = ''; return; }
  $('strip').innerHTML = board.scenes.map((s, i) => `
    <div class="thumb ${i === state.current ? 'on' : ''}" data-thumb="${i}">
      <span>${String(i + 1).padStart(2, '0')}</span>
      <span style="color:${i === state.current ? 'var(--accent)' : 'var(--faint)'}">
        ${(Number(s.seconds) || 0).toFixed(0)}s
      </span>
    </div>`).join('');
}

/* ══════════════ build / storyboard ══════════════ */
function collect() {
  return {
    title: $('f-title').value.trim(),
    subtitle: $('f-sub').value.trim(),
    style: state.style,
    aspect: state.aspect,
    soundtrack: { mood: $('f-mood').value },
    scenes: state.scenes.map((s) => ({
      kind: s.kind || 'shot',
      title: s.title || '',
      caption: s.caption || '',
      speech: s.speech || '',
      seconds: Number(s.seconds) || 4,
      transition: s.transition || 'fade',
      image: s.image || '',
    })),
  };
}

async function buildBoard() {
  const spec = collect();
  if (!spec.scenes.length) {
    notice('overrun-slot', 'Add at least one shot first.', 'warn');
    return null;
  }
  const r = await api('storyboard', spec);
  if (!r.ok) {
    notice('overrun-slot', r.message || 'Could not build the board.', 'bad');
    return null;
  }
  state.board = r;
  state.current = 0;
  renderTotals(r.totals);
  drawPreview();
  notice('overrun-slot', '', '');
  return r;
}

function renderTotals(t) {
  const rows = [
    ['scenes', t.scenes],
    ['running time', t.runningSeconds.toFixed(1) + 's'],
    ['words of narration', t.words],
    ['spoken aloud', t.spokenSeconds.toFixed(1) + 's'],
  ];
  $('totals').innerHTML = rows.map(([k, v]) =>
    `<div class="kv"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');
  if (t.overruns) {
    notice('overrun-slot',
      `The narration needs ${t.spokenSeconds.toFixed(0)}s but the pictures give it ` +
      `${t.runningSeconds.toFixed(0)}s. Either lengthen the shots or cut words.`, 'warn');
  } else {
    notice('overrun-slot', '', '');
  }
}

/* ══════════════ renderers ══════════════ */
function renderRenderers() {
  const rs = state.caps?.renderers || {};
  $('renderers').innerHTML = Object.entries(rs).map(([id, r]) => `
    <div class="tw">
      <div>
        <div>${esc(r.label)}</div>
        <div style="font-size:11px;color:var(--faint);margin-top:2px">${esc(r.note)}</div>
      </div>
      <span class="tag ${r.available ? 'ok' : 'no'}">${r.available ? 'READY' : 'MISSING'}</span>
    </div>`).join('');
}

/* ══════════════ THE RECORDER ══════════════ */
/**
 * Draw the whole board to a canvas and let MediaRecorder encode it.
 *
 * Timing: the recorder is driven by real wall-clock time, not by a frame
 * counter, because MediaRecorder timestamps frames as they arrive. Dragging a
 * shot out to 20 seconds by writing 600 frames instantly would produce a
 * three-second video. So each shot runs for its stated duration and the loop
 * waits on rAF.
 */
async function recordVideo() {
  if (state.recording) return;
  const board = state.board || await buildBoard();
  if (!board) return;

  if (typeof MediaRecorder === 'undefined' || !('captureStream' in HTMLCanvasElement.prototype)) {
    notice('export-slot',
      'This browser cannot capture a canvas into a recording '
      + '(no MediaRecorder or no captureStream). Nothing was produced.', 'bad');
    return;
  }

  const W = board.size.w;
  const H = board.size.h;
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d');

  let stream;
  try {
    stream = canvas.captureStream(30);
  } catch (e) {
    notice('export-slot', `Could not capture the canvas: ${e.message}`, 'bad');
    return;
  }

  // Pick a codec the browser will actually accept, in preference order.
  const CANDIDATES = [
    'video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm',
    'video/mp4;codecs=avc1', 'video/mp4',
  ];
  const mime = CANDIDATES.find((m) => {
    try { return MediaRecorder.isTypeSupported(m); } catch { return false; }
  });
  if (!mime) {
    notice('export-slot', 'No supported recording format in this browser.', 'bad');
    return;
  }

  let rec;
  try {
    rec = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 6_000_000 });
  } catch (e) {
    notice('export-slot', `Could not start the recorder: ${e.message}`, 'bad');
    return;
  }

  const chunks = [];
  rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };

  state.recording = true;
  $('btn-record').disabled = true;
  $('btn-record').innerHTML = '<span class="rec-dot"></span> RECORDING';
  $('prog').style.display = 'block';
  $('prog').value = 0;
  notice('export-slot', '', '');

  const total = board.totals.runningSeconds;
  let finished = false;

  const done = new Promise((resolve) => {
    rec.onstop = () => {
      finished = true;
      resolve();
    };
  });

  rec.start(250);

  const t0 = performance.now();
  try {
    for (let i = 0; i < board.scenes.length; i++) {
      const sc = board.scenes[i];
      const shotMs = Math.max(200, (sc.seconds - (sc.tail || 0)) * 1000);
      const shotStart = performance.now();
      // A tiny settle delay before the first frame of a shot, so the encoder
      // has something on screen before the clock starts.
      await nextFrame();
      while (performance.now() - shotStart < shotMs) {
        drawScene(ctx, board, i, W, H);
        $('prog').value = Math.min(100,
          ((performance.now() - t0) / (total * 1000)) * 100);
        $('rec-status').innerHTML =
          `<div class="note">Shot ${i + 1} of ${board.scenes.length} — ${esc(sc.title || '')}</div>`;
        await nextFrame();
      }
    }
    $('prog').value = 100;
  } catch (e) {
    notice('export-slot', `Recording failed midway: ${e.message}`, 'bad');
  }

  rec.stop();
  await done;
  try { stream.getTracks().forEach((t) => t.stop()); } catch { /* not fatal */ }

  state.recording = false;
  $('btn-record').disabled = false;
  $('btn-record').textContent = '● RECORD VIDEO';
  $('rec-status').innerHTML = '';

  if (!chunks.length) {
    notice('export-slot',
      'The recorder produced no data, so no file was created. '
      + 'Nothing is being offered as a download.', 'bad');
    return;
  }

  const blob = new Blob(chunks, { type: mime });
  const ext = mime.startsWith('video/mp4') ? 'mp4' : 'webm';
  const name = `${(board.title || 'nova-video').replace(/[^a-z0-9]+/gi, '-').toLowerCase()}.${ext}`;
  const url = URL.createObjectURL(blob);
  const mb = (blob.size / 1048576).toFixed(2);

  notice('export-slot',
    `Recorded ${total.toFixed(1)}s — ${mb} MB ${ext.toUpperCase()}. `
    + `CODEC: ${mime}. ${board.soundtrack.silent
      ? 'This file is SILENT: no soundtrack was supplied and none was invented.'
      : 'A soundtrack was specified but is not mixed into this export.'}`,
    'good');

  $('export-slot').innerHTML += `
    <a class="btn primary" href="${url}" download="${esc(name)}"
       style="display:block;text-align:center;margin-top:10px">
      ⬇ DOWNLOAD ${esc(name)} (${mb} MB)
    </a>`;

  // A preview of the very file that will download, not a re-draw of it.
  const stage = $('stage');
  stage.innerHTML = '';
  const vid = document.createElement('video');
  vid.src = url;
  vid.controls = true;
  vid.style.width = '100%';
  vid.style.maxHeight = '62vh';
  stage.appendChild(vid);

  // If this board was saved, note the render against it.
  if (state.projectId) {
    saveProject(state.projectId);
  }
}

const nextFrame = () => new Promise((r) => requestAnimationFrame(r));

/* ══════════════ projects ══════════════ */
async function saveProject(pid) {
  const spec = collect();
  if (pid) {
    const r = await api('update', { id: pid, ...spec });
    if (r.ok) { state.projectId = pid; notice('export-slot', 'Saved.', 'good'); }
    else notice('export-slot', r.message || 'Could not save.', 'bad');
  } else {
    const r = await api('create', spec);
    if (r.ok) {
      state.projectId = r.project.id;
      notice('export-slot', `Saved as “${r.project.title}”.`, 'good');
    } else {
      notice('export-slot', r.message || 'Could not save.', 'bad');
    }
  }
  loadProjects();
}

async function loadProjects() {
  try {
    const d = await api('');
    if (!d.ok) return;
    renderLog(d.events);
    const ps = d.projects || [];
    $('projects').innerHTML = ps.length ? ps.map((p) => `
      <div class="tw">
        <div>
          <div>${esc(p.title)}</div>
          <div style="font-size:11px;color:var(--faint)">
            ${esc(p.totals.scenes)} shots · ${p.totals.runningSeconds.toFixed(1)}s
            · ${esc(p.style)}
            ${p.renders?.length ? ' · ' + p.renders.length + ' render(s)' : ''}
          </div>
        </div>
        <div class="row" style="gap:5px">
          <button class="btn" data-open="${esc(p.id)}" style="padding:5px 9px;font-size:11px">OPEN</button>
          <button class="btn" data-del="${esc(p.id)}" style="padding:5px 9px;font-size:11px">✕</button>
        </div>
      </div>`).join('') : '<div class="note">No saved projects.</div>';
  } catch (e) {
    $('projects').innerHTML = `<div class="note bad">${esc(e.message)}</div>`;
  }
}

function loadProjectIntoEditor(p) {
  const b = p.board;
  $('f-title').value = b.title || '';
  $('f-sub').value = b.subtitle || '';
  state.style = b.style;
  state.aspect = b.aspect;
  $('f-aspect').value = b.aspect;
  state.scenes = b.scenes.map((s) => ({
    kind: s.kind, title: s.title, caption: s.caption, speech: s.speech,
    seconds: s.seconds, transition: s.transition, image: s.image,
  }));
  state.board = b;
  state.projectId = p.id;
  state.current = 0;
  renderStyles();
  renderScenes();
  renderTotals(b.totals);
  drawPreview();
}

/* ══════════════ log ══════════════ */
function renderLog(events) {
  if (!events?.length) { $('log').textContent = 'No events yet.'; return; }
  $('log').innerHTML = events.map((e) => {
    const t = new Date(e.at * 1000).toLocaleTimeString('en-GB', { hour12: false });
    const bits = Object.entries(e)
      .filter(([k]) => !['at', 'kind'].includes(k))
      .map(([k, v]) => `${k}=${v}`).join(' ');
    return `<div>${t} ${esc(e.kind)} ${esc(bits)}</div>`;
  }).join('');
}

/* ══════════════ wiring ══════════════ */
$('style-pick').addEventListener('click', (e) => {
  const b = e.target.closest('[data-style]');
  if (!b) return;
  state.style = b.dataset.style;
  renderStyles();
});

$('f-aspect').addEventListener('change', (e) => { state.aspect = e.target.value; });

$('scenes').addEventListener('input', (e) => {
  const k = e.target.dataset.k;
  if (!k) return;
  const card = e.target.closest('[data-i]');
  if (!card) return;
  const i = Number(card.dataset.i);
  state.scenes[i][k] = e.target.value;
  if (k === 'seconds') {
    card.querySelector('.scene-time').textContent =
      Number(e.target.value || 0).toFixed(1) + 's';
  }
});

$('scenes').addEventListener('click', (e) => {
  const del = e.target.dataset?.del;
  if (del === undefined) return;
  state.scenes.splice(Number(del), 1);
  renderScenes();
});

$('strip').addEventListener('click', (e) => {
  const t = e.target.closest('[data-thumb]');
  if (!t) return;
  state.current = Number(t.dataset.thumb);
  drawPreview();
});

const addScene = (s) => { state.scenes.push(s); renderScenes(); };

$('btn-add').addEventListener('click', () => addScene({ title: '', seconds: 5, transition: 'fade' }));
$('btn-add-title').addEventListener('click', () =>
  addScene({ kind: 'title', title: '', seconds: 4, transition: 'fade' }));
$('btn-add-stat').addEventListener('click', () =>
  addScene({ kind: 'stat', title: '00%', caption: '', seconds: 4, transition: 'fade' }));
$('btn-add-quote').addEventListener('click', () =>
  addScene({ kind: 'quote', caption: '', title: '', seconds: 5, transition: 'fade' }));
$('btn-add-outro').addEventListener('click', () =>
  addScene({ kind: 'outro', title: '', seconds: 4, transition: 'fade' }));

/*
 * FIT NARRATION.
 *
 * The studio already reports overruns, but a report with no remedy is half a
 * feature — and the remedy is not obvious, because the only lever that keeps
 * the script intact is lengthening the pictures. This asks the server to do
 * exactly that, then shows WHAT it changed instead of silently rewriting the
 * board under the user. If it cannot fit, nothing is applied and the reason is
 * shown with the numbers in it.
 */
$('btn-fit').addEventListener('click', async () => {
  const btn = $('btn-fit');
  if (!state.scenes.length) {
    notice('overrun-slot', 'Add at least one shot first.', 'warn');
    return;
  }
  btn.disabled = true;
  try {
    const r = await api('fit', collect());
    if (!r.ok) {
      notice('overrun-slot', r.message || 'Could not fit the narration.', 'bad');
      return;
    }
    if (!r.changed?.length) {
      notice('overrun-slot', r.message || 'Already fits.', 'good');
      return;
    }
    // Apply the adjusted durations to the editor, then rebuild through the
    // SAME path the STORYBOARD button uses, so totals, preview and filmstrip
    // all come from one source of truth.
    r.board.scenes.forEach((sc, i) => {
      if (state.scenes[i]) state.scenes[i].seconds = sc.seconds;
    });
    renderScenes();

    const built = await buildBoard();
    if (!built) return;
    const detail = r.changed
      .map((c) => `shot ${c.index + 1}: ${c.from}s \u2192 ${c.to}s`)
      .join(' \u00b7 ');
    notice('overrun-slot', `${r.message} ${detail}`, 'good');
  } catch (e) {
    notice('overrun-slot', `Fit failed: ${e.message}`, 'bad');
  } finally {
    btn.disabled = false;
  }
});

$('btn-example').addEventListener('click', () => {
  state.scenes = DEFAULT_SCENES.map((s) => ({ ...s }));
  $('f-title').value = 'The Long Night';
  $('f-sub').value = 'A short film';
  state.style = 'cinematic';
  state.aspect = '16:9';
  $('f-aspect').value = '16:9';
  renderStyles();
  renderScenes();
  buildBoard();
});

$('btn-board').addEventListener('click', buildBoard);
$('btn-record').addEventListener('click', recordVideo);

$('btn-stills').addEventListener('click', async () => {
  const board = state.board || await buildBoard();
  if (!board) return;
  if (!state.projectId) await saveProject(null);
  if (!state.projectId) return;
  const r = await api('stills', { id: state.projectId });
  notice('export-slot', r.ok
    ? `${r.note} Written to ${r.dir}`
    : (r.message || 'Could not write the stills.'), r.ok ? 'good' : 'bad');
});

$('btn-export').addEventListener('click', async () => {
  const board = state.board || await buildBoard();
  if (!board) return;
  const ff = state.caps?.renderers?.ffmpeg;
  if (!ff?.available) {
    notice('export-slot',
      'Only the browser recorder and the SVG stills are available on this machine: '
      + 'ffmpeg is not installed, so an MP4 cannot be produced here. '
      + 'Press ● RECORD VIDEO to get a real .webm instead.', 'warn');
    return;
  }
  if (!state.projectId) await saveProject(null);
  if (!state.projectId) return;
  const r = await api('render', { id: state.projectId, renderer: 'ffmpeg', format: 'mp4' });
  notice('export-slot', r.ok ? `Wrote ${r.bytes} bytes to ${r.path}`
                             : (r.message || 'Render failed.'), r.ok ? 'good' : 'bad');
});

$('projects').addEventListener('click', async (e) => {
  const open = e.target.dataset?.open;
  const del = e.target.dataset?.del;
  if (open) {
    const r = await api('get', { id: open });
    if (r.ok) loadProjectIntoEditor(r.project);
    else notice('export-slot', r.message || 'Could not open that.', 'bad');
  }
  if (del) {
    if (!confirm('Delete this project and its renders?')) return;
    const r = await api('destroy', { id: del });
    if (r.ok) {
      if (state.projectId === del) state.projectId = null;
      loadProjects();
    } else notice('export-slot', r.message || 'Could not delete.', 'bad');
  }
});

/* ══════════════ boot ══════════════ */
async function boot() {
  try {
    const d = await api('');
    if (d.ok && d.capabilities) {
      state.caps = d.capabilities;
      renderStyles();
      renderAspects();
      renderRenderers();
      renderLog(d.events);
    } else {
      // The page still works without capabilities: it just cannot offer the
      // style list. Say so rather than rendering empty controls.
      notice('export-slot', d.message || 'Could not read the studio capabilities.', 'bad');
    }
  } catch (e) {
    notice('export-slot', `Studio unavailable: ${e.message}`, 'bad');
  }
  renderScenes();
  loadProjects();
}

boot();
