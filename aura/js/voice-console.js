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
import { SpeechInput, SpeechOutput } from './voice/speech.js';
import { bus, EV } from './core/bus.js';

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
  transcript: [],
  caps: null,
};

/* ══════════════ speech ══════════════ */

/*
 * The page uses the SAME SpeechInput/SpeechOutput as the main shell rather than
 * its own SpeechRecognition object. That is not tidiness: speech.js implements
 * half-duplex operation — it mutes the mic synchronously before aborting
 * recognition (Chrome still fires buffered results after stop()), waits out a
 * 900ms acoustic tail, and compares transcripts against what it last said.
 *
 * A private recogniser here had none of that, so the page would transcribe
 * NOVA's own confirmation prompts and then try to parse them as commands. The
 * bug would have looked like "the assistant occasionally does something on its
 * own", which is the worst possible bug to debug from a screenshot.
 */
const mic = new SpeechInput();
const speaker = new SpeechOutput();

/** The voice this page is allowed to use, set by the user or by config. */
let ttsWanted = true;

function setSpeechNote() {
  const bits = [];
  if (!mic.supported) {
    bits.push('<div class="note warn">This browser has no SpeechRecognition, so '
      + 'the mic is unavailable. Typing still works, and it is the same parser.</div>');
  } else {
    bits.push('<div class="note">Listening uses the browser\'s speech recognition, '
      + 'which may send audio to your browser vendor. This page does not.</div>');
  }
  if (!speaker.supported) {
    bits.push('<div class="note warn">No speech synthesis here, so replies are '
      + 'shown but not spoken.</div>');
  }
  $('speech-note').innerHTML = bits.join('');
  if (!mic.supported) $('orb').style.opacity = '.45';
}

function setListeningUI(on) {
  $('orb').classList.toggle('on', on);
  $('btn-mic').classList.toggle('listening', on);
  $('btn-mic').textContent = on ? 'STOP LISTENING' : 'START LISTENING';
  if (on) $('heard').innerHTML = '<b>Listening…</b>';
}

function startListening() {
  if (!mic.supported) {
    $('speech-note').innerHTML =
      '<div class="note bad">No speech recognition in this browser. '
      + 'Type the phrase instead — the parser is identical.</div>';
    return;
  }
  if (mic.listening) return;
  mic.mode = 'command';
  mic.wantListening = true;
  try {
    mic.start();
    state.listening = true;
    setListeningUI(true);
  } catch (e) {
    $('heard').textContent = `Could not start listening: ${e.message}`;
  }
}

function stopListening() {
  mic.wantListening = false;
  try { mic.stop(); } catch { /* already stopped */ }
  state.listening = false;
  setListeningUI(false);
  $('heard').innerHTML = 'Stopped.';
}

/**
 * Say something back. Going through SpeechOutput is what arms the half-duplex
 * guard: TTS_START mutes the mic, so the next thing the page hears is the
 * user, not itself.
 */
async function say(text) {
  if (!text || !ttsWanted || !speaker.supported) return;
  try { await speaker.speak(text, { interrupt: true }); } catch { /* non-fatal */ }
}

/* ── the shared speech system's own events ── */
if (typeof bus?.on === 'function') {
  bus.on(EV.STT_FINAL, ({ text }) => {
    const t = String(text || '').trim();
    if (!t) return;
    $('heard').innerHTML = `<b>${esc(t)}</b>`;
    submit(t);
  });
  bus.on(EV.STT_PARTIAL, ({ text }) => {
    if (text) $('heard').innerHTML = `<b>${esc(text)}</b>`;
  });
  bus.on(EV.STT_START, () => { state.listening = true; setListeningUI(true); });
  bus.on(EV.STT_END, () => { state.listening = false; setListeningUI(false); });
  bus.on(EV.STT_ERROR, ({ message, error }) => {
    state.listening = false;
    setListeningUI(false);
    if (message) $('heard').textContent = message;
    else if (error) $('heard').textContent = `Speech recognition: ${error}`;
  });
  // Being told an utterance was suppressed is useful here, not noise: it is
  // the page proving the half-duplex guard is working.
  bus.on('voice:echo-suppressed', ({ text, reason }) => {
    log('x', `ignored own voice (${reason}): ${text}`);
  });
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
  // Read the resolution back. This is what a voice interface is for: you say
  // something, and you hear what was understood without looking at a screen.
  await say(r.spoken || (r.followUp ? r.message : ''));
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
      ${followUps(r)}
    </div>`;
}

/**
 * What can be said NEXT, given what was just understood.
 *
 * The server remembers the previous command for two minutes but the page gave
 * no sign of it, so "make it longer" looked like a guess rather than a
 * feature. These chips are generated from the parse that just happened, so the
 * affordance is only offered when the server can actually honour it. Clicking
 * one submits it through the same path as speech.
 */
function followUps(r) {
  const a = (r.actions || [])[0];
  if (!a) return '';
  const chips = [];
  if (a.intent === 'make_video') {
    chips.push('make it longer', 'make it shorter', 'make that 2 minutes', 'again');
  } else if (a.slots?.device) {
    chips.push(`turn off the ${esc(a.slots.device)}`, 'again');
    if (a.needsConfirm) chips.push('yes', 'no');
  } else {
    chips.push('again');
  }
  const uniq = [...new Set(chips)];
  return `<div class="chips" style="margin-top:10px">
    <span style="font-size:10px;color:var(--faint);font-family:var(--mono);
                 letter-spacing:.1em;align-self:center">THEN SAY</span>
    ${uniq.map((c) => `<span class="chip" data-say="${esc(c)}">${esc(c)}</span>`).join('')}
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

$('parse-out').addEventListener('click', (e) => {
  const v = e.target?.dataset?.say;
  if (v) submit(v);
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
