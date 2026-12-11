/**
 * AURA :: deterministic VIDEO-route tests
 * =======================================
 * "make a 30 second video about rain" must not depend on the model's mood, the
 * same way "make a ppt" does not. This stage claims unambiguous production
 * phrasing and hands over duration + topic already parsed.
 *
 * The harder half is the NON-match list. A router stage that over-claims is
 * worse than one that misses: "play that video" and "start a video call" must
 * stay away from the studio, and "how do I make a video" is a question, not a
 * commission.
 *
 *   node tests/test-intent-video.mjs
 */
import { IntentRouter, ROUTE, checkVideo, PRIORITY } from '../js/ai/intent-router.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (n) => console.log(`\n── ${n} ──`);

const router = new IntentRouter();
const CTX = { desktopReady: true, liveDataEnabled: true };
const route = (t) => router.route(t, CTX);

sec('VIDEO sits between DOC and MATH (docs win the same shape)');
ok('PRIORITY.VIDEO exists', typeof PRIORITY.VIDEO === 'number', String(PRIORITY.VIDEO));
ok('VIDEO after DOC', PRIORITY.VIDEO > PRIORITY.DOC, `${PRIORITY.VIDEO} vs ${PRIORITY.DOC}`);
ok('VIDEO before MATH', PRIORITY.VIDEO < PRIORITY.MATH, `${PRIORITY.VIDEO} vs ${PRIORITY.MATH}`);
ok('ROUTE.VIDEO is the string "video"', ROUTE.VIDEO === 'video');

sec('production phrasing → VIDEO');
const yes = [
  'make a 30 second video about rain',
  'create a promo film for the launch',
  'produce a 2 minute trailer about the ocean',
  'make me a video',
  'render a storyboard',
  'film a 15s clip about coffee',
  'generate a montage',
  'build a 1 minute animation about tides',
];
for (const t of yes) {
  const d = route(t);
  ok(`${JSON.stringify(t)} → video`, d.route === ROUTE.VIDEO, `got ${d.route} (${d.reason})`);
}

sec('duration and topic are parsed, not left for the user to retype');
{
  let d = route('make a 30 second video about rain');
  ok('30s parsed', d.payload?.video?.seconds === 30, String(d.payload?.video?.seconds));
  ok('topic "rain" parsed', d.payload?.video?.topic === 'rain', String(d.payload?.video?.topic));

  d = route('produce a 2 minute trailer about the ocean');
  ok('2 minutes → 120s', d.payload?.video?.seconds === 120, String(d.payload?.video?.seconds));

  d = route('film a 15s clip about coffee');
  ok('"15s" → 15', d.payload?.video?.seconds === 15, String(d.payload?.video?.seconds));

  d = route('make me a video');
  ok('no duration → null (studio picks a default)',
     d.payload?.video?.seconds === null, String(d.payload?.video?.seconds));

  d = route('make a 40 minute video about nothing');
  ok('an absurd duration is discarded, not clamped silently',
     d.payload?.video?.seconds === null, String(d.payload?.video?.seconds));
}

sec('plural units are parsed (the \\b-before-plural regression)');
{
  // `second\b` can never match "seconds": \b falls between "d" and "s" only at
  // a word end. Every plural duration used to be silently dropped, which is
  // invisible unless you test for it — "30 seconds" is the more natural phrase.
  const plural = [
    ['make a 30 seconds video', 30],
    ['make a 2 minutes video', 120],
    ['make a 45 secs video', 45],
    ['make a 1.5 mins video', 90],
    ['make a 1 minute video', 60],
    ['make a 30 second video', 30],
  ];
  for (const [t, want] of plural) {
    const d = route(t);
    ok(`${JSON.stringify(t)} → ${want}s`, d.payload?.video?.seconds === want,
       String(d.payload?.video?.seconds));
  }
  const { parseVideoVoice } = await import('../js/voice/command-interpreter.js');
  ok('spoken "add a shot ... for 10 seconds" gets the duration',
     parseVideoVoice('add a shot called sunset for 10 seconds')?.args?.seconds === 10,
     JSON.stringify(parseVideoVoice('add a shot called sunset for 10 seconds')?.args));
  ok('the title does not swallow the timing phrase',
     parseVideoVoice('add a shot called sunset for 10 seconds')?.args?.title === 'sunset',
     JSON.stringify(parseVideoVoice('add a shot called sunset for 10 seconds')?.args));
}

sec('the non-match list: playback, calls and questions must stay out');
const no = [
  ['play that video', 'playback'],
  ['watch the trailer', 'playback'],
  ['start a video call', 'a call, not a film'],
  ['how do I make a video', 'a question'],
  ['what is the best way to make a video', 'a question'],
  ['the video is broken', 'no verb'],
];
for (const [t, why] of no) {
  const d = route(t);
  ok(`${JSON.stringify(t)} does not reach video (${why})`,
     d.route !== ROUTE.VIDEO, `got ${d.route}`);
  ok(`  checkVideo() itself returns null for it`, checkVideo(t) === null, String(checkVideo(t)));
}

sec('no other stage loses its inputs');
{
  ok('a ppt request stays a document',
     route('make a ppt on climate').route === ROUTE.DOC);
  ok('a ppt ABOUT a video is still a document',
     route('make a presentation about video editing').route === ROUTE.DOC,
     route('make a presentation about video editing').route);
  ok('arithmetic stays maths', route('what is 47*89').route === ROUTE.MATH);
  // Greetings are answered by the LOCAL stage without a model call — that is
  // the existing design, and the check here is only that VIDEO did not take them.
  ok('a greeting is not claimed by video',
     route('hello there').route !== ROUTE.VIDEO, route('hello there').route);
  ok('a greeting is still answered locally',
     route('hello there').route === ROUTE.LOCAL, route('hello there').route);
}

sec('determinism and the /why trace');
{
  const a = route('make a 30 second video about rain');
  const b = route('make a 30 second video about rain');
  ok('same input → same route', a.route === b.route);
  ok('same input → same payload',
     JSON.stringify(a.payload) === JSON.stringify(b.payload));
  const trace = router.explain('make a 30 second video about rain', CTX);
  ok('the trace names the video stage', trace.includes('video'), trace);
  ok('the trace marks it matched', /✓ video/.test(trace), trace);
  ok('the trace shows the earlier non-matches',
     trace.includes('doc'), trace);
}

sec('hostile input');
{
  ok('empty string is null', checkVideo('') === null);
  ok('null is null', checkVideo(null) === null);
  ok('whitespace is null', checkVideo('   ') === null);
  ok('a 4000-char utterance is rejected without work', checkVideo('video '.repeat(700)) === null);
  ok('the router still answers a long video request',
     typeof route('make a video about ' + 'x'.repeat(500)).route === 'string');
}

console.log(`\nPASS ${P}  FAIL ${F}`);
process.exit(F ? 1 : 0);
