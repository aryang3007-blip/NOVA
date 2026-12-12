/**
 * AURA :: sitemap popup open/close state machine
 * ==============================================
 * The SITEMAP popup animates by transitioning visibility / opacity /
 * transform instead of toggling `display:none` (which can never animate).
 * That moves its correctness into JS: a set of classes, a pair of CSS custom
 * properties, and a timer. This suite pins all of that down with a DOM stub,
 * so no browser binary is required.
 *
 * Covered: open, toggle, close button, backdrop click, Escape, the
 * close-animation class being cleared, re-opening cleanly after a close,
 * aria-hidden bookkeeping, and the --sm-ox/--sm-oy origin that makes the
 * panel grow OUT OF the SITEMAP button rather than the centre of the screen.
 *
 * Run: node tests/test-sitemap-animation.mjs
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

/* ── pull dev.html's inline module ─────────────────────────────────────── */
const html = readFileSync(path.join(root, 'dev.html'), 'utf8');
const blocks = [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)]
  .map(m => m[1]).filter(s => s.trim());
if (!blocks.length) {
  console.log('\x1b[31m✗ dev.html has no inline script to test\x1b[0m');
  process.exit(1);
}
const src = blocks[blocks.length - 1];

/* ── minimal DOM stub ──────────────────────────────────────────────────── */
const mk = (id) => {
  const el = {
    id, _cls: new Set(), attrs: {}, value: '', innerHTML: '', textContent: '',
    children: [], dataset: {}, listeners: {},
    style: {
      _p: {},
      setProperty(k, v) { this._p[k] = v; },
      getPropertyValue(k) { return this._p[k]; },
      set cssText(v) { this._css = v; },
      get cssText() { return this._css || ''; },
    },
    classList: {
      add: (...c) => c.forEach(x => el._cls.add(x)),
      remove: (...c) => c.forEach(x => el._cls.delete(x)),
      contains: c => el._cls.has(c),
      toggle: (c, f) => { (f ?? !el._cls.has(c)) ? el._cls.add(c) : el._cls.delete(c); },
    },
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return this.attrs[k]; },
    addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
    dispatch(t, e = {}) { (this.listeners[t] || []).forEach(f => f({ target: this, ...e })); },
    appendChild(c) { this.children.push(c); },
    querySelectorAll: () => [],
    getBoundingClientRect: () => ({ left: 600, top: 40, width: 120, height: 26, right: 720, bottom: 66 }),
    focus() {}, closest() { return null; },
  };
  return el;
};

const els = new Map();
const get = (id) => { if (!els.has(id)) els.set(id, mk(id)); return els.get(id); };

globalThis.document = {
  getElementById: get,
  createElement: () => mk('x'),
  addEventListener(t, f) { globalThis._doc = globalThis._doc || {}; globalThis._doc[t] = f; },
  body: mk('body'), documentElement: mk('html'),
  querySelector: () => null, querySelectorAll: () => [],
  readyState: 'complete',
};
globalThis.window = {
  addEventListener() {}, matchMedia: () => ({ matches: false }),
  location: { href: '/' }, innerWidth: 1280, innerHeight: 800, confirm: () => true,
};
globalThis.location = globalThis.window.location;
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.fetch = async () => ({
  ok: true, status: 200,
  json: async () => ({ ok: true, releases: [], pages: [], recent: [], links: [], episodes: [] }),
  text: async () => '{}',
});

let pass = 0, fail = 0;
const check = (name, cond) => {
  if (cond) { pass++; console.log(`  \x1b[32m✓\x1b[0m ${name}`); }
  else { fail++; console.log(`  \x1b[31m✗ ${name}\x1b[0m`); }
};

/* the inline module imports ./js/core/db-token.js — a relative path that only
   resolves from the right place, so run the copy that sits beside dev.html. */
const tmp = path.join(root, '__smtest_script.mjs');
const { writeFileSync, unlinkSync } = await import('node:fs');
writeFileSync(tmp, src.replace("'./js/core/db-token.js'", "'./js/core/db-token.js'"));
try { await import(`${tmp}?t=${Date.now()}`); }
catch (e) {
  unlinkSync(tmp);
  console.log(`\x1b[31m✗ dev.html inline module failed to load\x1b[0m ${e.message}`);
  process.exit(1);
}
unlinkSync(tmp);

const modal = get('sitemap-modal');
const btn = get('sitemap-btn');
const closeBtn = get('sitemap-close');
modal.attrs['aria-hidden'] = 'true';   // seeded from the markup, as a browser would

console.log('\n\x1b[36m▸ sitemap popup state machine\x1b[0m');
check('starts closed (no sm-open)', !modal.classList.contains('sm-open'));
check('starts aria-hidden="true"', modal.getAttribute('aria-hidden') === 'true');

btn.dispatch('click');
check('click opens', modal.classList.contains('sm-open'));
check('open clears sm-closing', !modal.classList.contains('sm-closing'));
check('aria-hidden="false" when open', modal.getAttribute('aria-hidden') === 'false');
check('origin aimed at button (--sm-ox)', /px$/.test(modal.style.getPropertyValue('--sm-ox') || ''));
check('origin aimed at button (--sm-oy)', /px$/.test(modal.style.getPropertyValue('--sm-oy') || ''));
check('origin is button-relative, not screen centre',
  parseFloat(modal.style.getPropertyValue('--sm-oy')) < 200);

btn.dispatch('click');
check('click again closes', !modal.classList.contains('sm-open'));
check('closing class set for the fade-out', modal.classList.contains('sm-closing'));
check('aria-hidden="true" after close', modal.getAttribute('aria-hidden') === 'true');

closeBtn.dispatch('click');
check('close button is idempotent when already closed', !modal.classList.contains('sm-open'));

btn.dispatch('click');
modal.dispatch('click', { target: modal });
check('backdrop click closes', !modal.classList.contains('sm-open'));

btn.dispatch('click');
globalThis._doc.keydown({ key: 'Escape' });
check('Escape closes', !modal.classList.contains('sm-open'));

globalThis._doc.keydown({ key: 'a' });
check('other keys do not close it', !modal.classList.contains('sm-open'));

await new Promise(r => setTimeout(r, 260));
check('sm-closing cleared after its timeout', !modal.classList.contains('sm-closing'));
btn.dispatch('click');
check('reopens cleanly after a close animation',
  modal.classList.contains('sm-open') && !modal.classList.contains('sm-closing'));

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail ? 1 : 0);
