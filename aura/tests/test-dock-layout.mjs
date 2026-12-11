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
// CHAT and ECO appear twice on purpose: once as the side panel, once as a
// full page. The page entries are appended after the panels.
const WANT = ['CHAT', 'VISION', 'SYSTEM', 'STYLE', 'MIC', 'WAKE', 'VOICE',
              'CHAT', 'ECO', 'STUDIO', 'VOICE', 'DEV'];
ok(`dock is exactly ${WANT.join(', ')}`,
  JSON.stringify(labels) === JSON.stringify(WANT), `got ${JSON.stringify(labels)}`);
// Five pages are sanctioned exceptions, each with a reason to be a page rather
// than a panel:
//   · CHAT   -- a full-window conversation surface, deliberately NOT the side
//               panel, which lives inside the avatar shell
//   · ECO    -- devices + workspace + confined browser: the edges AURA may touch
//   · STUDIO -- video boarding + recording; the recorder needs a whole canvas
//               and a MediaRecorder, neither of which fits in a panel
//   · VOICE  -- the parse inspector: what was heard, what it resolved to, and
//               the routines that can run. A diagnostic surface, like /dev.
//   · DEV    -- releases and diagnostics, never a panel
// Pinned as a list so a sixth cannot creep in unnoticed. Adding one here is
// deliberately a two-file change: the dock and this list.
const WANT_PAGES = ['dock-chat', 'dock-eco', 'dock-studio', 'dock-voice', 'dock-dev'];
const links = [...dockHtml.matchAll(/<a\s[^>]*id="([^"]+)"/g)].map(m => m[1]);
ok('the dock holds exactly the sanctioned pages',
  JSON.stringify(links) === JSON.stringify(WANT_PAGES), links.join(', ') || 'none');
ok('the DEV link points at /dev', /id="dock-dev"[^>]*href="\/dev"/.test(dockHtml));
ok('the CHAT link points at /chat', /id="dock-chat"[^>]*href="\/chat"/.test(dockHtml));
ok('the ECO link points at /ecosystem', /id="dock-eco"[^>]*href="\/ecosystem"/.test(dockHtml));
ok('the STUDIO link points at /studio', /id="dock-studio"[^>]*href="\/studio"/.test(dockHtml));
ok('the VOICE page link points at /voice', /id="dock-voice"[^>]*href="\/voice"/.test(dockHtml));
ok('every non-page dock entry is a panel button',
  [...dockHtml.matchAll(/<button[^>]*>/g)].length === WANT.length - WANT_PAGES.length,
  `${[...dockHtml.matchAll(/<button[^>]*>/g)].length} buttons`);

/* ── 2. the pages themselves still exist ──────────────────────────────── */
console.log('\n\x1b[36m▸ Pages still exist, entry points removed on purpose\x1b[0m');
const { existsSync } = await import('node:fs');
for (const [what, file] of [
  ['osint', 'osint.html'], ['games', 'games.html'],
  ['forge', 'forge.html'], ['models', 'models.html'], ['live', 'live.html'],
]) {
  ok(`${what}: page file intact`, existsSync(path.join(root, file)));
}
for (const id of ['dock-osint', 'dock-games', 'dock-forge', 'dock-models', 'dock-live']) {
  ok(`${id} removed from the home page`, !html.includes(`id="${id}"`));
}
ok('no workspaces menu either', !html.includes('tb-pages'));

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
