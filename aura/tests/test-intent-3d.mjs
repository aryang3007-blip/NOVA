/**
 * AURA :: 3D-model intent tests (router stage 2.5 + voice mapping)
 * ================================================================
 * "create a model of X" must route to MODEL3D with the query attached,
 * ahead of desktop TOOL — but questions about models, role models, and
 * every other intent must pass through untouched.
 *
 *   node tests/test-intent-3d.mjs
 */
import { IntentRouter, ROUTE, PRIORITY, checkModel3D } from '../js/ai/intent-router.js';
import { interpretSpokenCommand } from '../js/voice/command-interpreter.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (n) => console.log(`\n── ${n} ──`);

const router = new IntentRouter();
const route = (t) => router.route(t);

sec('ROUTER: creation phrases → MODEL3D with query');
{
  const cases = [
    ['create an model of iron man mark 42', 'iron man mark 42'],
    ['create a model of a red retro radio', 'a red retro radio'],
    ['make me a 3d model of a castle', 'a castle'],
    ['build a 3D model of the eiffel tower', 'the eiffel tower'],
    ['generate a 3d model of a low-poly fox', 'a low-poly fox'],
    ['create me a model of iron man?', 'iron man'],
    ['make a model of mars colony base', 'mars colony base'],
  ];
  for (const [text, want] of cases) {
    const d = route(text);
    ok(`"${text}" → MODEL3D`, d.route === ROUTE.MODEL3D,
      `got ${d.route}`);
    ok(`"...": query = "${want}"`, d.route === ROUTE.MODEL3D && d.payload.query === want,
      `got ${JSON.stringify(d.payload)}`);
  }
}

sec('ROUTER: priority sits between SYSTEM and TOOL');
ok('MODEL3D priority is 2.5', PRIORITY.MODEL3D === 2.5, `got ${PRIORITY.MODEL3D}`);
ok('SYSTEM < MODEL3D < TOOL',
  PRIORITY.SYSTEM < PRIORITY.MODEL3D && PRIORITY.MODEL3D < PRIORITY.TOOL);
ok('ROUTE.MODEL3D token', ROUTE.MODEL3D === 'model3d');

sec('ROUTER: never hijacks questions / other models / intents');
{
  const safe = [
    'how do i create a 3d model of a car',
    'what is the best way to make a model of a house',
    'make me a role model quote',
    'she is my role model',
    'create a document for me',
    'how do i change the theme',
    'open whatsapp',
    'what is 47 times 89',
    'what time is it',
  ];
  for (const text of safe) {
    const d = route(text);
    ok(`"${text}" → NOT model3d (${d.route})`, d.route !== ROUTE.MODEL3D,
      `hijacked with ${JSON.stringify(d.payload)}`);
  }
}

sec('ROUTER: bare "create a model" with no subject stays put');
ok('no query → null', checkModel3D('create a 3d model') === null);
ok('empty → null', checkModel3D('') === null);

sec('VOICE: speech maps onto /3d');
{
  const cases = [
    ['create an model of iron man', '/3d iron man'],
    ['build me a 3d model of a castle', '/3d a castle'],
    ['generate a model of mars base', '/3d mars base'],
  ];
  for (const [said, want] of cases) {
    const got = interpretSpokenCommand(said);
    ok(`"${said}" → ${want}`, got === want, `got ${got}`);
  }
  const notHijacked = [
    'how do i create a 3d model of a car',
    'make me a role model quote',
    'open the 3d printer app',
  ];
  for (const said of notHijacked) {
    const got = interpretSpokenCommand(said);
    ok(`"${said}" → NOT /3d`, got !== null && !String(got).startsWith('/3d') || got === null,
      `got ${got}`);
  }
}

console.log(`\n${'─'.repeat(56)}\n  PASS ${P}\tFAIL ${F}`);
process.exit(F ? 1 : 0);
