/**
 * AURA :: deterministic DOC-route tests (the PPT moodiness fix)
 * =============================================================
 * "make a ppt on X" used to fall through to CONVERSATION and depend on the
 * LLM's semantic tool-selection — the same request sometimes built the file
 * and sometimes just chatted. The DOC router stage claims explicit creation
 * phrasing deterministically: same input → same route, kind and topic, zero
 * model calls. Questions ABOUT documents must never create one, and no other
 * stage may lose its inputs to DOC.
 *
 *   node tests/test-intent-doc.mjs
 */
import { IntentRouter, ROUTE, checkDoc } from '../js/ai/intent-router.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (n) => console.log(`\n── ${n} ──`);

const router = new IntentRouter();
const CTX = { desktopReady: true, liveDataEnabled: true };
const route = (t) => router.route(t, CTX);

sec('ROUTER: creation phrases → DOC with parsed request');
{
  const cases = [
    ['make a ppt on quantum computing', 'pptx', 'quantum computing', undefined],
    ['create a 10-slide presentation about mars', 'pptx', 'mars', 10],
    ['generate an excel sheet of my monthly budget', 'xlsx', 'my monthly budget', undefined],
    ['write a report on climate policy for investors', 'docx', 'climate policy', undefined],
    ['can you make a ppt on photosynthesis', 'pptx', 'photosynthesis', undefined],
    ['build me a deck on startup funding', 'pptx', 'startup funding', undefined],
  ];
  for (const [text, kind, topic, slides] of cases) {
    const d = route(text);
    ok(`"${text}" → DOC`, d.route === ROUTE.DOC, d.route);
    ok(`… kind=${kind}`, d.payload?.doc?.kind === kind, JSON.stringify(d.payload?.doc));
    ok(`… topic="${topic}"`, d.payload?.doc?.topic === topic, JSON.stringify(d.payload?.doc));
    if (slides !== undefined) {
      ok(`… slides=${slides}`, d.payload?.doc?.slides === slides, JSON.stringify(d.payload?.doc));
    }
  }
  const aud = route('write an essay on ww2 for class 10 students');
  ok('audience parsed', aud.payload?.doc?.audience === 'class 10 students',
     JSON.stringify(aud.payload?.doc));
  const det = route('create ppt on mars with: history + timeline');
  ok('details parsed', det.payload?.doc?.details === 'history + timeline',
     JSON.stringify(det.payload?.doc));
}

sec('DETERMINISM: same input, same decision, every time');
{
  const inputs = [
    'make a ppt on quantum computing',
    'create a 12-slide presentation about black holes for beginners',
    'generate an excel sheet of my expenses',
  ];
  for (const text of inputs) {
    const seen = new Set();
    for (let i = 0; i < 5; i++) {
      const d = route(text);
      seen.add(JSON.stringify({ r: d.route, k: d.payload?.doc?.kind,
                                t: d.payload?.doc?.topic, s: d.payload?.doc?.slides }));
    }
    ok(`5 identical decisions for "${text}"`, seen.size === 1, [...seen].join(' | '));
  }
}

sec('TRIGGERS: everyday phrasings route, near-misses do not');
{
  const cases = [
    ['make a sheet of my expenses', 'xlsx', 'my expenses'],
    ['create a document on black holes', 'docx', 'black holes'],
    ['make docs for my api', 'docx', 'my api'],
    ['build a balance sheet for q3', 'xlsx', 'q3'],
    ['write letters to my team', 'docx', 'my team'],
    ['make presentations for monday', 'pptx', 'monday'],
  ];
  for (const [text, kind, topic] of cases) {
    const d = route(text);
    ok(`"${text}" → DOC/${kind}`, d.route === ROUTE.DOC && d.payload?.doc?.kind === kind,
       `${d.route} ${JSON.stringify(d.payload?.doc)}`);
    ok(`… topic="${topic}"`, d.payload?.doc?.topic === topic, d.payload?.doc?.topic);
  }
  for (const text of ['make a cheat sheet for git', 'create sheet music for piano']) {
    const d = route(text);
    ok(`"${text}" → not DOC (${d.route})`, d.route !== ROUTE.DOC, d.reason);
  }
  const trail = route('make a best of 2024 ppt');
  ok('trailing kind word trimmed ("best of 2024 ppt" → "2024")',
     trail.payload?.doc?.topic === '2024', trail.payload?.doc?.topic);
  const keep = route('make a ppt on how to write a report');
  ok('long topic keeps its words', keep.payload?.doc?.topic === 'how to write a report',
     keep.payload?.doc?.topic);
}

sec('GUARDS: questions about documents never create one');
{
  const questions = [
    'how do I make a ppt',
    'how to make a presentation',
    'what do I put in a presentation about mars',
    'what is a good slide deck',
    'should I make a ppt for my thesis',
    'do I need to make slides for friday',
  ];
  for (const text of questions) {
    const d = route(text);
    ok(`"${text}" → not DOC (${d.route})`, d.route !== ROUTE.DOC, d.reason);
    ok(`checkDoc vetoes "${text}"`, checkDoc(text) === null, JSON.stringify(checkDoc(text)));
  }
}

sec('NO-STEAL: every other stage keeps its inputs');
{
  const cases = [
    ['create a 3d model of a wooden chair', ROUTE.MODEL3D],
    ['i wanna play some games', ROUTE.GAMEPLAY],
    ['what is 47*89', ROUTE.MATH],
    ['make me laugh', ROUTE.CAPABILITY],
    ['weather in Delhi tomorrow', ROUTE.WEB],
    ['open whatsapp', ROUTE.TOOL],
  ];
  for (const [text, want] of cases) {
    const d = route(text);
    ok(`"${text}" → ${want}`, d.route === want, `${d.route} (${d.reason})`);
  }
}

console.log(`\ntest-intent-doc: ${P} passed, ${F} failed`);
process.exit(F ? 1 : 0);
