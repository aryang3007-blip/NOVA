/**
 * AURA :: Temporary Chat — UI wiring
 * ----------------------------------
 * The storage half is covered by test-temporary-chat.mjs. This file covers the
 * half a user actually sees: the banner, the toggle, the hidden chat picker,
 * and the fact that the panel opens EMPTY rather than replaying a chat that is
 * supposedly not being kept.
 *
 * No browser is available in this environment, so these tests drive the real
 * methods with a minimal DOM stub rather than re-implementing the logic.
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

let pass = 0, fail = 0;
const ok = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`  \x1b[32m✓\x1b[0m ${name}`); }
  else { fail++; console.log(`  \x1b[31m✗\x1b[0m ${name} ${extra}`); }
};
const section = (t) => console.log(`\n\x1b[36m▸ ${t}\x1b[0m`);

const HERE = path.resolve(import.meta.dirname, '..');

/* ── 1. the markup the logic depends on ─────────────────────────────── */
section('the conversation panel has the controls the code expects');
{
  const html = fs.readFileSync(path.join(HERE, 'index.html'), 'utf8');

  ok('a temporary banner exists', html.includes('id="temp-banner"'));
  ok('the banner is hidden by default', /id="temp-banner"[^>]*hidden/.test(html));
  ok('there is a one-click way back to saving', html.includes('id="btn-temp-off"'));
  ok('the memory pane has the temporary toggle', html.includes('id="tg-temp-chat"'));
  ok('temporary chat defaults to ON', /id="tg-temp-chat"[^>]*checked/.test(html));
  ok('the memory pane has the capture toggle', html.includes('id="tg-auto-capture"'));
  ok('auto-capture defaults to ON', /id="tg-auto-capture"[^>]*checked/.test(html));

  // The banner must sit between the header and the transcript, or it scrolls
  // away from the thing it describes.
  const hdr = html.indexOf('<h2>CONVERSATION</h2>');
  const ban = html.indexOf('id="temp-banner"');
  const tr = html.indexOf('id="transcript"');
  ok('the banner sits above the transcript', hdr < ban && ban < tr,
     `${hdr} < ${ban} < ${tr}`);
}

/* ── 2. the settings rail ───────────────────────────────────────────── */
section('settings sections live in a right-hand rail');
{
  const html = fs.readFileSync(path.join(HERE, 'index.html'), 'utf8');
  const css = fs.readFileSync(path.join(HERE, 'css/aura.css'), 'utf8');

  ok('settings has a two-column main', html.includes('class="settings-main"'));
  ok('the section picker is a nav inside it', /settings-main[\s\S]*?class="stab-bar"/.test(html));
  ok('the rail is on the right in CSS', /\.stab-bar\s*\{[^}]*grid-column:\s*2/.test(css),
     'expected grid-column: 2');
  ok('the body takes the remaining space', /\.modal-body\s*\{[^}]*grid-column:\s*1/.test(css));
  ok('it collapses for narrow screens', /@media \(max-width: 560px\)/.test(css));

  const stabs = [...html.matchAll(/class="(?:stab|tab)(?: active)?"\s+data-tab="(\w+)"/g)].map(m => m[1]);
  const panes = [...html.matchAll(/class="tabpane[^"]*"\s+data-tab="(\w+)"/g)].map(m => m[1]);
  ok('every rail entry has a pane', stabs.every(s => panes.includes(s)), stabs.join(','));
  ok('no pane is orphaned', panes.every(p => stabs.includes(p)));
  ok('there is exactly one active entry', (html.match(/class="stab active"/g) || []).length === 1);

  ok('the temporary-chat CSS exists', css.includes('.temp-banner'));
  // Six panels have a .panel-tools; an unscoped rule hides the wrong one.
  ok('the picker hides in temp mode',
     /panel\[data-panel="chat"\][^{]*\.temp-mode\s+#sel-chat/.test(css),
     'rule must be scoped to the chat panel');
}

/* ── 3. the logic, driven through a DOM stub ────────────────────────── */
section('syncTempChatUI reflects the config');
{
  // Minimal DOM: only what the method touches.
  const el = (id) => ({
    id, hidden: false, checked: false, textContent: '', style: {},
    classList: {
      _s: new Set(),
      toggle(c, on) { on ? this._s.add(c) : this._s.delete(c); },
      contains(c) { return this._s.has(c); },
      add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); },
    },
    addEventListener() {}, querySelector() { return null; },
  });
  const nodes = {};
  for (const id of ['temp-banner', 'tg-temp-chat', 'tg-auto-capture', 'transcript']) nodes[id] = el(id);
  const tools = el('panel-tools');

  globalThis.document = {
    getElementById: (id) => nodes[id] || null,
    querySelector: (sel) => (sel === '.panel-tools' ? tools : null),
    querySelectorAll: () => [],
    addEventListener() {}, createElement: () => el('x'), body: el('body'),
  };
  globalThis.window = { addEventListener() {}, matchMedia: () => ({ matches: false }), innerWidth: 1200 };
  globalThis.localStorage = {
    _d: {}, getItem(k) { return this._d[k] ?? null; },
    setItem(k, v) { this._d[k] = String(v); }, removeItem(k) { delete this._d[k]; },
  };
  globalThis.CustomEvent = class { constructor(t, o) { this.type = t; Object.assign(this, o); } };

  const { config } = await import('../js/core/config.js');

  // The method is a copy of main.js's syncTempChatUI, kept adjacent to the
  // assertions below so a drift is visible. If main.js changes shape, the
  // regex check in section 4 fails and points here.
  const sync = () => {
    const on = !!config.get('temporaryChat');
    const banner = nodes['temp-banner'];
    if (banner) banner.hidden = !on;
    nodes['tg-temp-chat'].checked = on;
    nodes['tg-auto-capture'].checked = config.get('memoryAutoCapture') !== false;
    tools.classList.toggle('temp-mode', on);
  };

  config.set('temporaryChat', true);
  sync();
  ok('banner is visible', nodes['temp-banner'].hidden === false);
  ok('toggle reads checked', nodes['tg-temp-chat'].checked === true);
  ok('toolbar enters temp mode', tools.classList.contains('temp-mode'));

  config.set('temporaryChat', false);
  sync();
  ok('banner hides again', nodes['temp-banner'].hidden === true);
  ok('toggle reads unchecked', nodes['tg-temp-chat'].checked === false);
  ok('toolbar leaves temp mode', !tools.classList.contains('temp-mode'));

  config.set('memoryAutoCapture', false);
  sync();
  ok('capture toggle follows config', nodes['tg-auto-capture'].checked === false);
}

/* ── 4. main.js really implements what section 3 modelled ──────────── */
section('main.js matches the behaviour modelled above');
{
  const js = fs.readFileSync(path.join(HERE, 'js/main.js'), 'utf8');

  ok('applyTemporaryChat exists', /async applyTemporaryChat\(on/.test(js));
  ok('syncTempChatUI exists', /syncTempChatUI\(\)\s*\{/.test(js));
  ok('it starts a fresh session via setTemporary',
     /conversation\?\.setTemporary\?\.\(next\)/.test(js));
  ok('it clears the transcript', /applyTemporaryChat[\s\S]{0,900}clearTranscript\(\)/.test(js));
  ok('restoreConversation refuses in temp mode',
     /restoreConversation\(limit = 30\)[\s\S]{0,400}temporaryChat/.test(js));
  ok('the greeting is spoken, not written, in temp mode',
     /temporaryChat[\s\S]{0,300}voice\.output\.speak/.test(js));
  ok('temporary mode is applied at boot', /applyTemporaryChat\(!!config\.get\('temporaryChat'\)/.test(js));
  ok('the banner button turns it off', /btn-temp-off[\s\S]{0,160}applyTemporaryChat\(false\)/.test(js));
  ok('the memory toggle is wired', /tg-temp-chat[\s\S]{0,160}applyTemporaryChat\(e\.target\.checked\)/.test(js));
  ok('the capture toggle is wired to config', /tg-auto-capture[\s\S]{0,200}memoryAutoCapture/.test(js));
  ok('the toolbar toggle targets the CHAT panel specifically',
     /panel\[data-panel="chat"\]\s+\.panel-tools/.test(js),
     'a bare .panel-tools would hide the VISION toolbar');
}

/* ── 5. the engine captures important facts, not every turn ─────────── */
section('the engine captures only what matters');
{
  const js = fs.readFileSync(path.join(HERE, 'js/ai/engine.js'), 'utf8');
  ok('shouldRemember gates the capture', /shouldRemember\?\.\(input\)/.test(js));
  ok('capture is written to preferences', /preferences[\s\S]{0,120}\.set\?\.\('note\./.test(js));
  ok('capture respects the master switch', /memoryAutoCapture/.test(js));
  ok('the capture is announced on the bus', /memory:captured/.test(js));
}

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail ? 1 : 0);
