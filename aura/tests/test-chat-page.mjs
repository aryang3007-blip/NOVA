/**
 * AURA :: Chat page — markdown safety and shape
 * ---------------------------------------------
 * The chat page renders model output as HTML. That makes it the one place in
 * this project where untrusted text becomes markup, so the ordering
 * "escape first, format second" is a security property, not a style choice.
 *
 * These tests feed it the shapes an attacker (or a confused model) actually
 * produces and assert that NO tag outside the allowlist ever reaches the DOM.
 * Checking for the literal string "<script" is not enough — `<svg onload>`,
 * `<iframe>` and `<img onerror>` are all equally fatal and none of them
 * contain the word "script".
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

// No DOM: boot() must be a no-op so the pure renderer is importable.
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.document = {
  getElementById: () => null, querySelector: () => null,
  addEventListener() {}, createElement: () => ({
    style: {}, classList: { add() {}, remove() {}, toggle() {} },
    append() {}, appendChild() {}, addEventListener() {},
  }),
};
globalThis.window = { addEventListener() {}, location: {} };

const { renderMarkdown } = await import(path.join(ROOT, 'js/chat.js'));

const ALLOWED = new Set(['p', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
  'ul', 'ol', 'li', 'strong', 'em', 'del', 'code', 'pre', 'div', 'span', 'a',
  'table', 'thead', 'tbody', 'tr', 'th', 'td', 'blockquote', 'button']);

function injectedTags(html) {
  const bad = [];
  for (const m of html.matchAll(/<\/?([a-zA-Z][\w-]*)/g)) {
    if (!ALLOWED.has(m[1].toLowerCase())) bad.push(m[1]);
  }
  return bad;
}

/* ── 1. no hostile input becomes a tag ──────────────────────────────── */
section('model output can never introduce a tag we did not write');
{
  const attacks = [
    ['<script>alert(1)</script>', 'script'],
    ['<img src=x onerror=alert(1)>', 'img onerror'],
    ['<svg onload=alert(1)>', 'svg onload'],
    ['<iframe src=//evil.example>', 'iframe'],
    ['<style>*{display:none}</style>', 'style'],
    ['<a href="https://x" onclick="alert(1)">y</a>', 'anchor with handler'],
    ['**<script>**', 'script inside emphasis'],
    ['`<script>`', 'script inside inline code'],
    ['```\n<script>x</script>\n```', 'script inside fence'],
    ['# <img src=x onerror=alert(1)>', 'in a heading'],
    ['- <svg onload=alert(1)>', 'in a list item'],
    ['| <iframe> | x |\n|---|---|\n| 1 | 2 |', 'in a table cell'],
    ['> <script>alert(1)</script>', 'in a blockquote'],
    ['<SCRIPT>alert(1)</SCRIPT>', 'uppercase script'],
    ['<img/src=x/onerror=alert(1)>', 'slashes instead of spaces'],
  ];
  for (const [src, label] of attacks) {
    const html = renderMarkdown(src);
    const bad = injectedTags(html);
    ok(label, bad.length === 0, `injected: ${bad.join(',')}`);
  }
}

/* ── 2. javascript: URLs never become hrefs ─────────────────────────── */
section('javascript: and data: URLs are not linkified');
{
  for (const [src, label] of [
    ['[x](javascript:alert(1))', 'javascript: in markdown link'],
    ['[x](data:text/html,<script>alert(1)</script>)', 'data: in markdown link'],
    ['[x](vbscript:msgbox(1))', 'vbscript: in markdown link'],
  ]) {
    const html = renderMarkdown(src);
    ok(`${label} does not become an anchor`,
       !/<a\s/i.test(html) || !/href="(javascript|data|vbscript):/i.test(html),
       html.slice(0, 100));
  }
  // A real https link MUST still work, or the protection has eaten the feature.
  const good = renderMarkdown('[docs](https://example.com/x)');
  ok('a normal https link still renders', /<a href="https:\/\/example\.com\/x"/.test(good), good);
  ok('links carry noopener', /rel="noopener noreferrer nofollow"/.test(good), good);
}

/* ── 3. the renderer actually formats things ────────────────────────── */
section('formatting still works');
{
  const cases = [
    ['**b**', '<strong>b</strong>', 'bold'],
    ['*i*', '<em>i</em>', 'italic'],
    ['~~s~~', '<del>s</del>', 'strike'],
    ['`c`', '<code>c</code>', 'inline code'],
    ['# H', '<h2>H</h2>', 'heading (shifted down one level)'],
    ['- a\n- b', '<ul>', 'unordered list'],
    ['1. a\n2. b', '<ol>', 'ordered list'],
    ['> q', '<blockquote>', 'blockquote'],
    ['---', '<hr>', 'rule'],
    ['| a |\n|---|\n| 1 |', '<table>', 'table'],
    ['```py\nx=1\n```', '<pre>', 'fenced code'],
  ];
  for (const [src, needle, label] of cases) {
    ok(label, renderMarkdown(src).includes(needle), renderMarkdown(src).slice(0, 80));
  }
}

/* ── 4. code blocks get a copy control ──────────────────────────────── */
section('code blocks are usable');
{
  const html = renderMarkdown('```python\nprint(1)\n```');
  ok('the language is labelled', /code-lang">python</.test(html), html.slice(0, 120));
  ok('there is a copy button', /data-copy/.test(html));
  ok('content is inside <pre><code>', /<pre><code>/.test(html));
  // An unterminated fence is what streaming looks like mid-answer.
  const partial = renderMarkdown('```js\nconst a = 1');
  ok('an unterminated fence still renders as code', /<pre><code>/.test(partial), partial.slice(0, 80));
}

/* ── 5. the page contract ───────────────────────────────────────────── */
section('chat.html has what the module expects');
{
  const html = fs.readFileSync(path.join(ROOT, 'chat.html'), 'utf8');
  for (const id of ['scroll', 'thread', 'empty', 'input', 'btn-send', 'status',
                    'model', 'notice-slot', 'btn-new', 'btn-copyall', 'btn-menu', 'sugg']) {
    ok(`#${id} exists`, html.includes(`id="${id}"`));
  }
  ok('it loads the chat module', /src="\.\/js\/chat\.js"/.test(html));
  ok('it has a viewport meta (mobile)', /name="viewport"/.test(html));
  ok('it sets its own theme colour', /name="theme-color"/.test(html));
  ok('it does not import the cockpit shell',
     !/js\/main\.js/.test(html), 'chat.html should be standalone');
}

/* ── 6. it reuses the shared provider layer instead of its own ──────── */
section('chat.js reuses the one provider implementation');
{
  const src = fs.readFileSync(path.join(ROOT, 'js/chat.js'), 'utf8');
  ok('imports providers.js', /from '\.\/ai\/providers\.js'/.test(src));
  ok('imports the failover chain', /from '\.\/ai\/failover\.js'/.test(src));
  ok('does not hand-roll a fetch to a provider',
     !/fetch\(['"]https:\/\/(generativelanguage|api\.groq|openrouter)/.test(src));
  ok('boot is guarded so the renderer is testable', /function boot\(\)/.test(src));
}

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail ? 1 : 0);
