/**
 * AURA :: dock layout + motion contract
 * =====================================
 * Two things this pins down, because both regressed:

 * 1. THE DOCK IS FOR PANELS, NOT PAGES. It holds exactly the handful of
 *    things you flip between constantly: chat, vision, system, style, mic,
 *    wake, voice. Workspace pages (OSINT, Games, Forge, 3D, Live) and the
 *    developer console live in the header menu. Adding a page link back into
 *    the dock fails this suite.

 * 2. NO BARE `transition: .2s`. A bare duration makes the browser animate
 *    EVERY property that differs between two states. When that set includes a
 *    layout property (font-size, letter-spacing, padding, line-height) the
 *    browser re-lays-out on every frame and the whole UI stutters — which is
 *    why it felt bad "everywhere". Every transition must name its properties.

 * Run: node tests/test-dock-layout.mjs
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const html = readFileSync(path.join(root, 'index.html'), 'utf8');
const css = readFileSync(path.join(root, 'css', 'aura.css'), 'utf8');

let pass = 0, fail = 0;
const ok = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`  \x1b[32m✓\x1b[0m ${name}`); }
  else { fail++; console.log(`  \x1b[31m✗ ${name}\x1b[0m ${extra}`); }
};

/* ── 1. dock composition ───────────────────────────────────────────────── */
console.log('\n\x1b[36m▸ Left dock holds panels, not pages\x1b[0m');
const dock = /<nav class="dock"[\s\S]*?<\/nav>/.exec(html);
ok('dock nav exists', !!dock);
const dockHtml = dock ? dock[0] : '';
const labels = [...dockHtml.matchAll(/dock-lbl">([A-Z]+)</g)].map(m => m[1]);
const WANT = ['CHAT', 'VISION', 'SYSTEM', 'STYLE', 'MIC', 'WAKE', 'VOICE'];
ok(`dock is exactly ${WANT.join(', ')}`,
  JSON.stringify(labels) === JSON.stringify(WANT), `got ${JSON.stringify(labels)}`);
ok('no page links (<a>) left in the dock', !/\bhref=/.test(dockHtml));

/* ── 2. nothing was deleted, only moved ────────────────────────────────── */
console.log('\n\x1b[36m▸ Pages moved to the header, not removed\x1b[0m');
const MOVED = [
  ['osint', 'dock-osint', 'page.osint', '/osint'],
  ['games', 'dock-games', 'page.games', '/games'],
  ['forge', 'dock-forge', 'page.games', '/forge'],
  ['models3d', 'dock-models', 'page.models3d', '/models'],
  ['live', 'dock-live', 'page.live', '/screen'],
];
for (const [what, id, flag, href] of MOVED) {
  ok(`${what}: id + data-flag + href all intact`,
    html.includes(`id="${id}"`) && html.includes(`data-flag="${flag}"`) &&
    html.includes(`href="${href}"`));
}
ok('developer console keeps its data-panel hook',
  html.includes('data-panel="devconsole"'));
ok('header menu container exists', html.includes('id="tb-pages-menu"'));
ok('menu button is a real disclosure (aria-expanded + aria-controls)',
  /id="tb-pages-btn"[\s\S]{0,200}aria-expanded=/.test(html) &&
  html.includes('aria-controls="tb-pages-menu"'));

/* ── 3. no bare transitions anywhere in aura.css ───────────────────────── */
console.log('\n\x1b[36m▸ Every transition names its properties\x1b[0m');
const bare = [];
{
  let depth = 0, buf = '', stack = [];
  for (const ch of css) {
    if (ch === '{') { depth++; stack.push(buf.trim().split('\n').pop().trim()); buf = ''; continue; }
    if (ch === '}') { depth--; stack.pop(); buf = ''; continue; }
    buf += ch;
    if (depth > 0) {
      const m = /transition:\s*(?:\.?\d*\.?\d+m?s)\s*;/.exec(buf);
      if (m) { bare.push(stack[stack.length - 1] || '?'); buf = buf.replace(m[0], ''); }
    }
  }
}
ok('zero bare `transition: <duration>` rules', bare.length === 0, bare.join(', '));

/* ── 4. panels cross-fade instead of hard-cutting ──────────────────────── */
console.log('\n\x1b[36m▸ Panel switching has an exit as well as an entrance\x1b[0m');
ok('panelOut keyframes exist', css.includes('@keyframes panelOut'));
ok('.panel.leaving rule exists', /\.panel\.leaving\s*\{/.test(css));
ok('panels animate on the compositor (translate3d/scale)',
  /@keyframes panelIn[\s\S]{0,200}translate3d/.test(css));
const main = readFileSync(path.join(root, 'js', 'main.js'), 'utf8');
ok('openPanel marks the outgoing panel .leaving',
  /classList\.add\('leaving'\)/.test(main));
ok('the .leaving class is cleaned up on a timer',
  /classList\.remove\('leaving'\)/.test(main));

/* ── 5. reduced motion is still honoured ───────────────────────────────── */
console.log('\n\x1b[36m▸ Accessibility\x1b[0m');
ok('prefers-reduced-motion block present',
  css.includes('prefers-reduced-motion'));
ok('reduce-motion kills animations and transitions',
  /html\[data-anim="off"\] \* \{ animation: none !important; transition: none !important; \}/.test(css));

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail ? 1 : 0);
