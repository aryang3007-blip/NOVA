/**
 * AURA :: play-a-game intent tests (router stage 2c + voice mapping)
 * ================================================================
 * Generic "i wanna play a game" must route to GAMEPLAY (installed
 * games + quick access + store), ahead of desktop TOOL — but media
 * playback, specific app launches, and every other intent must pass
 * through untouched.
 *
 *   node tests/test-intent-play.mjs
 */
import { IntentRouter, ROUTE, PRIORITY, checkGameplay } from '../js/ai/intent-router.js';
import { interpretSpokenCommand } from '../js/voice/command-interpreter.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (n) => console.log(`\n── ${n} ──`);

const router = new IntentRouter();
const route = (t) => router.route(t);

sec('ROUTER: wanna-play phrases → GAMEPLAY');
{
  const cases = [
    'i wanna play a game',
    'i want to play a game',
    'i would like to play some games',
    'feel like playing a game',
    'play a game',
    'play some games',
    'what games can i play',
    'which games have i got',
  ];
  for (const text of cases) {
    const d = route(text);
    ok(`"${text}" → GAMEPLAY`, d.route === ROUTE.GAMEPLAY,
      `got ${d.route}`);
  }
}

sec('ROUTER: priority sits between MODEL3D and TOOL');
ok('GAMEPLAY priority is 2.6', PRIORITY.GAMEPLAY === 2.6, `got ${PRIORITY.GAMEPLAY}`);
ok('MODEL3D < GAMEPLAY < TOOL',
  PRIORITY.MODEL3D < PRIORITY.GAMEPLAY && PRIORITY.GAMEPLAY < PRIORITY.TOOL);
ok('ROUTE.GAMEPLAY token', ROUTE.GAMEPLAY === 'gameplay');

sec('ROUTER: never hijacks media / specific apps / other intents');
{
  const safe = [
    'play music',
    'play a song',
    'play a video',
    'play a movie',
    'play a game of thrones',
    'open roblox',
    'launch steam',
    'create a model of a castle',
    'how do i change the theme',
    'what is 47 times 89',
  ];
  for (const text of safe) {
    const d = route(text);
    ok(`"${text}" → NOT gameplay (${d.route})`, d.route !== ROUTE.GAMEPLAY,
      `hijacked with ${JSON.stringify(d.payload)}`);
  }
}

sec('ROUTER: empty → null');
ok('empty → null', checkGameplay('') === null);

sec('VOICE: speech maps onto /play');
{
  const cases = [
    ['i want to play a game', '/play'],
    ['what games can i play', '/play'],
    ['play some games', '/play'],
  ];
  for (const [said, want] of cases) {
    const got = interpretSpokenCommand(said);
    ok(`"${said}" → ${want}`, got === want, `got ${got}`);
  }
  const notHijacked = [
    ['play music', '/media play'],
    ['open roblox', '/open roblox'],
    ['play a video', null],
  ];
  for (const [said, want] of notHijacked) {
    const got = interpretSpokenCommand(said);
    ok(`"${said}" → NOT /play`, got !== '/play',
      `got ${got}`);
    if (want !== null) ok(`"${said}" keeps ${want}`, got === want, `got ${got}`);
  }
}

console.log(`\n${'─'.repeat(56)}\n  PASS ${P}\tFAIL ${F}`);
process.exit(F ? 1 : 0);
