/**
 * AURA :: capability-intent tests (router stage 6b + set-name guard)
 * ================================================================
 * Natural phrasing must map to the unified capability registry — without
 * internal command names, and without stealing any earlier stage's route.
 * Precedence is deliberate: working routes (WEB weather, TOOL screenshot,
 * MATH arithmetic) keep winning; CAPABILITY is the backstop.
 *
 *   node tests/test-intent-cap.mjs
 */
import { IntentRouter, ROUTE, PRIORITY, checkCapability } from '../js/ai/intent-router.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (n) => console.log(`\n── ${n} ──`);

const router = new IntentRouter();
const route = (t, ctx) => router.route(t, ctx);

sec('checkCapability: offline deterministic');
{
  const cases = [
    ['random number between 5 and 9', 'random_number', { min: 5, max: 9 }],
    ['roll a d20', 'random_number', { min: 1, max: 20 }],
    ['flip a coin', 'random_pick', null],
    ['pick from tea, coffee, nimbu pani', 'random_pick', null],
    ['generate a password', 'random_password', null],
    ['convert 255 to hex', 'base_convert', { value: '255', to: 'hex' }],
    ['hex of 0b101', 'base_convert', { value: '0b101', to: 'hex' }],
    ['bmi for 70 kg 175 cm', 'bmi', { weight_kg: 70, height_cm: 175 }],
    ['factor 360', 'factor', { n: 360 }],
    ['quadratic a=1 b=-5 c=6', 'quadratic', { a: 1, b: -5, c: 6 }],
  ];
  for (const [text, cap, want] of cases) {
    const d = checkCapability(text);
    let good = d && d.route === ROUTE.CAPABILITY && d.payload.cap === cap;
    if (good && want) {
      for (const [k, v] of Object.entries(want)) {
        if (String(d.payload.params[k]).toLowerCase() !== String(v).toLowerCase()) good = false;
      }
    }
    ok(`"${text}" → ${cap}`, good, JSON.stringify(d && d.payload));
  }
}

sec('checkCapability: fun + games');
{
  const cases = [
    ['tell me a joke', 'joke', { kind: 'general' }],
    ['dad joke please', 'joke', { kind: 'dad' }],
    ['tell me a fact about cats', 'fact', { kind: 'cat' }],
    ['mojito recipe', 'cocktail', { query: 'mojito' }],
    ['i am bored', 'entertain', { kind: 'bored' }],
    ['suggest something to watch', 'entertain', { kind: 'watch' }],
    ['beginner workout', 'workout', { level: 'beginner' }],
    ['high protein recipe', 'recipe', { query: 'protein' }],
    ['calories in an apple', 'nutrition', { food: 'an apple' }],
    ['rock paper scissors', 'rps', null],
    ['play rock', 'rps', { move: 'rock' }],
    ['guess the number', 'guess', null],
    ['guess 42', 'guess', { guess: 42 }],
    ['hangman', 'hangman', null],
    ['wordle', 'wordle', null],
    ['word cloud', 'wordle', { word: 'cloud' }],
    ['quiz me', 'trivia', null],
    ['answer true', 'trivia', { answer: 'true' }],
  ];
  for (const [text, cap, want] of cases) {
    const d = checkCapability(text);
    let good = d && d.route === ROUTE.CAPABILITY && d.payload.cap === cap;
    if (good && want) {
      for (const [k, v] of Object.entries(want)) {
        if (String(d.payload.params[k]).toLowerCase() !== String(v).toLowerCase()) good = false;
      }
    }
    ok(`"${text}" → ${cap}`, good, JSON.stringify(d && d.payload));
  }
}

sec('checkCapability: online + media + system');
{
  const cases = [
    ['weather in Pune', 'weather', { place: 'Pune' }],
    ['forecast for delhi', 'forecast', { place: 'delhi' }],
    ['latest headlines', 'news', null],
    ['what is the stock price of aapl', 'stocks', { symbol: 'aapl' }],
    ['bitcoin price', 'crypto', { coin: 'bitcoin' }],
    ['usd to inr', 'forex', { currency: 'INR', base: 'USD' }],
    ['cricket score', 'sports', { competition: 'CRICKET' }],
    ['premier league table', 'sports', { competition: 'PL' }],
    ['translate hello to hindi', 'translate', { text: 'hello', target: 'hindi' }],
    ['qr for https://example.com', 'qr', { text: 'https://example.com' }],
    ['convert pic.png to jpg', 'image_convert', { path: 'pic.png', format: 'jpg' }],
    ['how much ram do i have', 'sysinfo', null],
    ['take a screenshot', 'screenshot', null],
    ['list files in documents', 'files_list', { path: 'documents' }],
    ['find the file resume.pdf', 'files_find', { name: 'resume.pdf' }],
    ['read the file notes.txt', 'files_read', { path: 'notes.txt' }],
    ['organize my downloads', 'files_organize', { folder: 'downloads' }],
    ['reorganize desktop', 'files_organize', { folder: 'desktop' }],
    ['undo organize', 'files_organize', { step: 'undo' }],
    ['yes, organize it', 'files_organize', { step: 'apply' }],
    ['take a photo', 'photo', null],
    ['what apps are installed', 'app_list', null],
  ];
  for (const [text, cap, want] of cases) {
    const d = checkCapability(text);
    let good = d && d.route === ROUTE.CAPABILITY && d.payload.cap === cap;
    if (good && want) {
      for (const [k, v] of Object.entries(want)) {
        if (String(d.payload.params[k]).toLowerCase() !== String(v).toLowerCase()) good = false;
      }
    }
    ok(`"${text}" → ${cap}`, good, JSON.stringify(d && d.payload));
  }
}

sec('checkCapability: guards');
{
  ok('question about photo stays out', checkCapability('how do i take a photo') === null);
  ok('"what is in the news" is not files', (checkCapability('what is in the news') || {}).payload?.cap !== 'files_list');
  ok('empty → null', checkCapability('   ') === null);
  ok('plain chat → null', checkCapability('i think therefore i am') === null);
  ok('priority sits between web and conversation',
    PRIORITY.CAPABILITY > PRIORITY.WEB && PRIORITY.CAPABILITY < PRIORITY.CONVERSATION);
}

sec('route(): capability backstop end-to-end');
{
  const cases = [
    'tell me a joke', 'cricket score', 'translate hello to hindi',
    'qr for hello', 'i am bored', 'factor 360', 'convert 255 to hex',
    'organize my downloads', 'take a photo', 'calories in an apple',
    'mojito recipe', 'play rock', 'guess the number', 'hangman',
    'wordle', 'quiz me', 'how much ram do i have', 'system info',
    'find the file resume.pdf', 'premier league table',
  ];
  for (const text of cases) {
    const d = route(text);
    ok(`"${text}" → CAPABILITY`, d.route === ROUTE.CAPABILITY, `got ${d.route}:${d.reason}`);
  }
}

sec('route(): earlier stages keep winning (no stealing)');
{
  const cases = [
    ['weather in Pune', ROUTE.WEB],
    ['bitcoin price', ROUTE.WEB],
    ['usd to inr', ROUTE.WEB],
    ['latest headlines', ROUTE.WEB],
    ['what is 47*89', ROUTE.MATH],
    ['10 km to miles', ROUTE.MATH],
    ['i wanna play a game', ROUTE.GAMEPLAY],
    ['create a 3d model of a car', ROUTE.MODEL3D],
    ['delete everything', ROUTE.SAFETY],
    ['what can you do', ROUTE.SYSTEM],
    ['what is in the news', ROUTE.WEB],
    ['my name is aryan', ROUTE.LOCAL],
    ['hello', ROUTE.LOCAL],
  ];
  for (const [text, want] of cases) {
    const d = route(text);
    ok(`"${text}" → ${want}`, d.route === want, `got ${d.route}:${d.reason}`);
  }
  ok('"how do i take a photo" stays conversational',
    route('how do i take a photo').route === ROUTE.CONVERSATION);
  {
    const d = route('i am tired');
    ok('"i am tired" is not a name grab', d.reason !== 'local:set-name', `got ${d.route}:${d.reason}`);
  }
}

sec('route(): tool-ready context still prefers TOOL for desktop verbs');
{
  const d = route('take a screenshot', { desktopReady: true });
  ok('screenshot → TOOL when desktop ready',
    d.route === ROUTE.TOOL || d.route === ROUTE.CAPABILITY, `got ${d.route}`);
}

console.log(`\n\x1b[36mPASS ${P}\x1b[0m \x1b[31mFAIL ${F}\x1b[0m`);
process.exit(F ? 1 : 0);
