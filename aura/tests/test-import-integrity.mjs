/**
 * AURA :: Import integrity
 * ------------------------
 * A dynamic `import()` that points at a path that does not exist fails on
 * whatever feature needed it — and only then. It is invisible to boot, to the
 * build, and to every test that does not exercise that exact button.
 *
 * That is precisely how KEYS & SPEND shipped broken: `js/main.js` asked for
 * `'../ui/keys-spend.js'`, which resolves to `/aura/ui/` (no such directory)
 * instead of `/aura/js/ui/`. The pane rendered the catch-block's error text and
 * nothing else.
 *
 * This test resolves every static and dynamic relative import in js/ against
 * the FILE's own directory and fails if the target is missing. It also checks
 * that the path does not escape the document root, since a 404 there looks
 * identical to a typo.
 */

import fs from 'node:fs';
import path from 'node:path';

let pass = 0, fail = 0;
const ok = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`  \x1b[32m✓\x1b[0m ${name}`); }
  else { fail++; console.log(`  \x1b[31m✗\x1b[0m ${name} ${extra}`); }
};
const section = (t) => console.log(`\n\x1b[36m▸ ${t}\x1b[0m`);

const ROOT = path.resolve(import.meta.dirname, '..');

/** Every .js file under js/, plus the html pages' inline module scripts. */
function walk(dir, out = []) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (e.name.endsWith('.js')) out.push(p);
  }
  return out;
}

const files = walk(path.join(ROOT, 'js'));

/** specifier + 1-based line, for both static and dynamic imports. */
function importsOf(src) {
  const out = [];
  const rx = /(?:^|[\s;{(])(?:import\s[^'"]*from\s*|import\s*|export\s[^'"]*from\s*|import\(\s*)['"]([^'"]+)['"]/g;
  let m;
  while ((m = rx.exec(src))) {
    const spec = m[1];
    const line = src.slice(0, m.index).split('\n').length;
    out.push({ spec, line });
  }
  return out;
}

const EXTERNAL = /^(https?:|node:|data:)/;

/* ── 1. every relative import resolves ──────────────────────────────── */
section('every relative import points at a file that exists');
{
  const broken = [];
  let checked = 0;
  for (const f of files) {
    const src = fs.readFileSync(f, 'utf8');
    for (const { spec, line } of importsOf(src)) {
      if (EXTERNAL.test(spec)) continue;
      if (!spec.startsWith('.')) continue;         // bare specifier, skip
      checked++;
      const target = path.resolve(path.dirname(f), spec);
      if (!fs.existsSync(target)) {
        broken.push(`${path.relative(ROOT, f)}:${line} → ${spec}`);
      }
    }
  }
  ok(`checked ${checked} relative imports across ${files.length} files`, checked > 100, `${checked}`);
  ok('none are broken', broken.length === 0, broken.slice(0, 8).join(' | '));
}

/* ── 2. no import escapes the document root ─────────────────────────── */
section('no import walks above the served root');
{
  const escaping = [];
  for (const f of files) {
    const src = fs.readFileSync(f, 'utf8');
    for (const { spec, line } of importsOf(src)) {
      if (EXTERNAL.test(spec) || !spec.startsWith('.')) continue;
      const target = path.resolve(path.dirname(f), spec);
      if (!target.startsWith(ROOT)) {
        escaping.push(`${path.relative(ROOT, f)}:${line} → ${spec}`);
      }
    }
  }
  ok('none escape the root', escaping.length === 0, escaping.join(' | '));
}

/* ── 3. the specific bug that prompted this ─────────────────────────── */
section('the KEYS & SPEND import is correct');
{
  const main = fs.readFileSync(path.join(ROOT, 'js/main.js'), 'utf8');
  ok('keys-spend is imported from ./ui/, not ../ui/',
     /import\('\.\/ui\/keys-spend\.js'\)/.test(main),
     'js/main.js must use ./ui/');
  ok('the ../ui/ form is gone', !/import\('\.\.\/ui\//.test(main));
  ok('the module it names really exists',
     fs.existsSync(path.join(ROOT, 'js/ui/keys-spend.js')));
}

/* ── 4. html pages reference assets that exist ──────────────────────── */
section('every page asset reference resolves on disk');
{
  const pages = fs.readdirSync(ROOT).filter((f) => f.endsWith('.html'));
  const broken = [];
  let checked = 0;
  for (const page of pages) {
    const html = fs.readFileSync(path.join(ROOT, page), 'utf8');
    const rx = /(?:src|href)="(\.{0,2}\/?[^"#?:]+\.(?:js|css))"/g;
    let m;
    while ((m = rx.exec(html))) {
      const ref = m[1];
      if (ref.startsWith('http')) continue;
      checked++;
      const clean = ref.replace(/^\.?\//, '');
      const target = path.resolve(ROOT, clean);
      if (!fs.existsSync(target)) broken.push(`${page} → ${ref}`);
    }
  }
  ok(`checked ${checked} asset references across ${pages.length} pages`, checked > 10, `${checked}`);
  ok('none are missing', broken.length === 0, broken.slice(0, 8).join(' | '));
}

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail ? 1 : 0);
