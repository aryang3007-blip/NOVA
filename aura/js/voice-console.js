/**
 * NOVA :: Voice Console  (client half of server/voice_routines.py)
 * =================================================================
 * The point of this page is to make the PARSE visible. A voice assistant that
 * silently does the wrong thing is worse than one that shows you what it
 * thought you said and lets you correct it before anything happens.
 *
 * So: every utterance is displayed with the actions it resolved to, the slots
 * it extracted, and whether it needs confirmation. Nothing destructive runs
 * from here — the page reports, it does not execute.
 */

import { dbFetch } from './core/db-token.js';

const $ = (id) => document.getElementById(id);

const api = (sub, body) => dbFetch(`/api/vcmd${sub ? '/' + sub : ''}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body || {}),
  cache: 'no-store',
}).then((r) => r.json());

const esc = (s) => String(s ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

const state = {
  pending: null,
  listening: false,
  recognition: null,
  transcript: [],
  caps: null,
};

/* ══════════════ speech recognition ══════════════ */
function speechSupport() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  return SR || null;
}

function setSpeechNote() {
  const SR = speechSupport();
  $('speech-note').innerHTML = SR
    ? '<div class="note">Listening uses the browser\'s speech recognition. '
      + 'It may send audio to your browser vendor\'s servers — this page does '
      + 'not.</div>'
    : '<div class="note warn">This browser has no SpeechRecognition API, so the '
      + 'mic button is unavailable. Typing still works, and the parser is the '
      + 'same code path.</div>';
  if (!SR) $('orb').style.opacity = '.45';
}

function startListening() {
  const SR = speechSupport();
  if (!SR) {
    $('speech-note').innerHTML =
      '<div class="note bad">No speech recognition in this browser. '
      + 'Type the phrase instead — the parser is identical.</div>';
    return;
  }
  if (state.listening) return;

  const rec = new SR();
  rec.lang = navigator.language || 'en-GB';
  rec.interimResults = true;
  rec.continuous = false;
  rec.maxAlternatives = 1;

  rec.onstart = () => {
    state.listening = true;
    $('orb').classList.add('on');
    $('btn-mic').classList.add('listening');
    $('btn-mic').textContent = 'STOP LISTENING';
    $('heard').innerHTML = '<b>Listening…</b>';
  };
  rec.onerror = (e) => {
    const why = e.error === 'not-allowed'
      ? 'Microphone permission was refused. Nothing was heard.'
      : e.error === 'no-speech'
        ? 'No speech was detected.'
        : `Speech recognition failed: ${e.error}`;
    $('heard').textContent = why;
    state.listening = false;
    $('orb').classList.remove('on');
    $('btn-mic').classList.remove('listening');
    $('btn-mic').textContent = 'START LISTENING';
  };
  rec.onresult = (ev) => {
    let interim = '';
    let finalText = '';
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      const t = ev.results[i][0].transcript;
      if (ev.results[i].isFinal) finalText += t;
      else interim += t;
    }
    if (interim) $('heard').innerHTML = `<b>${esc(interim)}</b>`;
    if (finalText) {
      $('heard').innerHTML = `<b>${esc(finalText.trim())}</b>`;
      submit(finalText.trim());
    }
  };
  rec.onend = () => {
    state.listening = false;
    $('orb').classList.remove('on');
    $('btn-mic').classList.remove('listening');
    $('btn-mic').textContent = 'START LISTENING';
  };

  state.recognition = rec;
  try {
    rec.start();
  } catch (e) {
    $('heard').textContent = `Could not start listening: ${e.message}`;
  }
}

function stopListening() {
  try { state.recognition?.stop(); } catch { /* already stopped */ }
  state.listening = false;
  $('orb').classList.remove('on');
  $('btn-mic').classList.remove('listening');
  $('btn-mic').textContent = 'START LISTENING';
}

/* ══════════════ parse + render ══════════════ */
async function submit(text) {
  const t = String(text || '').trim();
  if (!t) return;
  log('u', t);
  let r;
  try {
    r = await api('parse', { text: t });
  } catch (e) {
    log('x', `error: ${e.message}`);
    $('parse-out').innerHTML = `<div class="note bad">${esc(e.message)}</div>`;
    return;
  }
  renderParse(r);
  log('r', describe(r));
  if (r.needsConfirm) {
    state.pending = r.actions.find((a) => a.needsConfirm) || null;
    renderConfirm(state.pending, r.spoken);
  } else if (r.followUp) {
    state.pending = null;
    renderConfirm(null);
  }
}

function describe(r) {
  if (r.followUp) return `${r.followUp} → ${r.message || ''}`;
  if (!r.understood) return `not understood: ${r.message || ''}`;
  return r.actions.map((a) => a.intent).join(' + ') || '(nothing)';
}

function renderParse(r) {
  const host = $('parse-out');
  if (!r.understood && !r.followUp) {
    host.innerHTML = `<div class="note warn">
      ${esc(r.message || 'That did not match anything I know how to do.')}
      <br><br>It was not guessed at. Say it differently, or teach a routine.
    </div>`;
    return;
  }
  if (r.followUp) {
    host.innerHTML = `<div class="note ${r.followUp === 'confirm' ? 'good' : ''}">
      ${esc(r.message || '')}
      ${r.followUp === 'confirm' && r.pending
        ? `<br>Running: <b>${esc(r.pending.intent)}</b>` : ''}
    </div>`;
    return;
  }

  host.innerHTML = `
    <div style="margin-top:10px">
      <div class="f" style="font-family:var(--mono);font-size:10.5px;
           color:var(--faint);letter-spacing:.12em;margin-bottom:7px">
        ${r.actions.length} ACTION${r.actions.length === 1 ? '' : 'S'}
        ${r.needsConfirm ? ' · CONFIRMATION REQUIRED' : ''}
      </div>
      ${r.actions.map((a, i) => actionCard(a, i)).join('')}
      ${r.spoken ? `<div class="say">NOVA would say: “${esc(r.spoken)}”</div>` : ''}
    </div>`;
}

function actionCard(a, i) {
  const slots = Object.entries(a.slots || {})
    .filter(([k]) => k !== 'text')
    .map(([k, v]) => `<span class="slot">${esc(k)} <b>${esc(v)}</b></span>`)
    .join('');
  return `<div class="act">
    <div class="act-head">
      <span class="act-idx">${i + 1}</span>
      <span class="act-id">${esc(a.intent)}</span>
      <span class="pill">${esc(a.action)}</span>
      ${a.needsConfirm ? '<span class="pill confirm">needs confirm</span>' : ''}
    </div>
    ${slots ? `<div class="slotrow">${slots}</div>` : ''}
    ${a.say ? `<div class="say">“${esc(a.say)}”</div>` : ''}
  </div>`;
}

function renderConfirm(a, spoken) {
  const host = $('confirm-slot');
  if (!a) {
    host.innerHTML = '<div class="note">Nothing waiting.</div>';
    return;
  }
  host.innerHTML = `<div class="conf">
    <p><b>${esc(a.intent)}</b> needs a yes before it runs.</p>
    ${spoken ? `<p style="color:var(--dim);font-style:italic">“${esc(spoken)}”</p>` : ''}
    <div style="font-size:11.5px;color:var(--faint)">
      Nothing has been executed. Say or press YES to allow it, or NO to cancel.
    </div>
  </div>`;
}

function log(kind, text) {
  state.transcript.push({ kind, text, at: Date.now() });
  const cls = kind === 'u' ? 'u' : kind === 'x' ? 'x' : 'r';
  const prefix = kind === 'u' ? 'you ' : kind === 'x' ? 'err ' : 'nova';
  $('transcript').innerHTML = state.transcript.slice(-40).map((e) => {
    const c = e.kind === 'u' ? 'u' : e.kind === 'x' ? 'x' : 'r';
    const p = e.kind === 'u' ? 'you ' : e.kind === 'x' ? 'err ' : 'nova';
    return `<div class="${c}">${esc(p)} ${esc(e.text)}</div>`;
  }).join('');
}

/* ══════════════ routines ══════════════ */
async function loadRoutines() {
  try {
    const d = await api('');
    if (!d.ok) return;
    state.caps = d;
    $('routines').innerHTML = (d.routines?.length)
      ? d.routines.map((r) => `
        <div class="rt">
          <div style="display:flex;align-items:baseline;gap:8px">
            <span class="rt-name">${esc(r.name)}</span>
            <button class="btn" data-forget="${esc(r.name)}"
                    style="margin-left:auto;padding:3px 8px;font-size:10.5px">✕</button>
          </div>
          <div class="rt-phrase">“${esc(r.phrase)}” → ${r.actions.length} step(s)</div>
          <div class="chips">
            ${r.actions.map((a) => `<span class="chip">${esc(a.intent)}</span>`).join('')}
          </div>
        </div>`).join('')
      : '<div class="note">No routines yet. Teach one below.</div>';

    $('intents').innerHTML = (d.intents || []).map((i) =>
      `${esc(i.id)}${i.confirm ? ' <span style="color:var(--warn)">· confirm</span>' : ''}`
    ).join('<br>');
  } catch (e) {
    $('routines').innerHTML = `<div class="note bad">${esc(e.message)}</div>`;
  }
}

async function defineRoutine() {
  const name = $('rt-name').value.trim();
  const steps = $('rt-steps').value.trim();
  if (!name || !steps) {
    $('routines').innerHTML += '<div class="note warn">A routine needs a name and steps.</div>';
    return;
  }
  const r = await api('define', { name, phrase: name, steps });
  if (r.ok) {
    $('rt-name').value = '';
    $('rt-steps').value = '';
    loadRoutines();
  } else {
    // Fail at DEFINITION time, not months later at 7am.
    $('routines').innerHTML = `<div class="note bad">${esc(r.message)}</div>` + $('routines').innerHTML;
  }
}

/* ══════════════ wiring ══════════════ */
$('orb').addEventListener('click', () => state.listening ? stopListening() : startListening());
$('orb').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); startListening(); }
});
$('btn-mic').addEventListener('click', () =>
  state.listening ? stopListening() : startListening());

$('btn-send').addEventListener('click', () => {
  const v = $('typed').value.trim();
  if (!v) return;
  $('typed').value = '';
  submit(v);
});
$('typed').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') $('btn-send').click();
});

$('btn-yes').addEventListener('click', () => submit('yes'));
$('btn-no').addEventListener('click', () => submit('no'));

$('btn-reset').addEventListener('click', async () => {
  await api('reset', {});
  state.pending = null;
  renderConfirm(null);
  $('parse-out').innerHTML = '';
  log('r', 'context cleared');
});

$('btn-define').addEventListener('click', defineRoutine);
$('routines').addEventListener('click', async (e) => {
  const f = e.target.dataset?.forget;
  if (!f) return;
  await api('forget', { name: f });
  loadRoutines();
});

document.addEventListener('keydown', (e) => {
  if (e.code === 'Space' && !e.target.matches('input,textarea')) {
    e.preventDefault();
    state.listening ? stopListening() : startListening();
  }
});

setSpeechNote();
loadRoutines();
