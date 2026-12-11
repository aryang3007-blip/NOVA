/**
 * AURA :: overload failover box tests
 * ====================================
 * Planning + vision used to die on the first 503 ("Planning error: Gemini
 * HTTP 503") even with a good OpenRouter key configured. The box runs a
 * 3-tier chain — configured selection → smart chain → latest image model on
 * the original key — and overloads skip INSTANTLY (no sleeping: /screen is
 * for quick work). Failures also route by sense: dead model names advance,
 * bad keys skip their whole provider, lone-tier quota waits once.
 *
 *   node tests/test-failover.mjs
 */
import { buildChain, runChain, classifyModelError, applyPenalty,
         hasUsableTier, runWithMainFallback,
         OVERLOAD_PENALTY_MS, OR_TEXT_MODEL } from '../js/ai/failover.js';
import { VISION_DEFAULTS } from '../js/ai/providers.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (n) => console.log(`\n── ${n} ──`);

const fakeCfg = (keys = {}, extra = {}) => {
  const store = { ...extra };
  return {
    get: (k) => store[k],
    set: (k, v) => { store[k] = v; },
    getKey: (id) => keys[id] || '',
    _store: store,
  };
};

// Fake streams: each behaviour honours the abort signal like real providers.
async function* genOk(text) { yield text; }
async function* genFail(err) { throw err; yield ''; }
async function* genHang(signal) {
  await new Promise((_, rej) => {
    if (signal?.aborted) rej(new Error('aborted'));
    else signal?.addEventListener('abort', () => rej(new Error('aborted')));
  });
  yield '';
}
const E503 = () => new Error('Gemini HTTP 503\nThis model is currently experiencing high demand. Please try again later.');
const E404 = () => new Error('OpenRouter HTTP 404 — model name may be wrong for this provider.');
const E401 = () => new Error('Gemini HTTP 401 — check your API key in Settings.');
const E429 = () => new Error('Gemini HTTP 429 — rate limited. Please retry in 2s.');

sec('CLASSIFY: every failure lands in the right bucket');
{
  const cases = [
    [E503(), false, 'overload'],
    [new Error('HTTP 503 Service Unavailable'), false, 'overload'],
    [new Error('The model is overloaded, capacity exceeded'), false, 'overload'],
    [new Error('upstream 502 Bad Gateway'), false, 'overload'],
    [new Error('whatever'), true, 'timeout'],
    [E404(), false, 'gone'],
    [E401(), false, 'auth'],
    [new Error('HTTP 403 permission denied'), false, 'auth'],
    [E429(), false, 'quota'],
    [new Error('Quota exceeded for metric X'), false, 'quota'],
    [new Error('some prose FIN'), false, 'other'],
    [null, false, 'other'],
  ];
  for (const [err, aborted, want] of cases) {
    ok(`${want}: "${String(err?.message || err).slice(0, 42)}"`,
       classifyModelError(err, aborted) === want, classifyModelError(err, aborted));
  }
}

sec('CHAIN: tier 1 is the selection, tier 2 the smart chain, tier 3 home again');
{
  const cfg = fakeCfg({ gemini: 'g', openrouter: 'o', openai: 'x' });
  const c = buildChain({ provider: 'gemini', model: 'gemini-3.8-flash', images: true, cfg });
  ok('tier 1 is the configured model',
     c[0].provider === 'gemini' && c[0].model === 'gemini-3.8-flash' && c[0].tier === 1,
     JSON.stringify(c[0]));
  const t2 = c.filter((t) => t.tier === 2);
  ok('tier 2 excludes the original provider', t2.every((t) => t.provider !== 'gemini'));
  // The exact ID moves as providers retire models (3.5-sonnet was delisted,
  // claude-sonnet-4 replaced it). Assert the INTENT -- tier 2 leads with an
  // OpenRouter Claude model -- not a string that will rot.
  ok('tier 2 leads with OpenRouter Claude (user pick)',
     t2[0].provider === 'openrouter' && /^anthropic\/claude/.test(t2[0].model),
     JSON.stringify(t2[0]));
  ok('no text-only Llama when screenshots ride along',
     !c.some((t) => /llama/i.test(t.model)), JSON.stringify(c.map((t) => t.model)));
  const t3 = c.filter((t) => t.tier === 3);
  ok('tier 3 returns to the original key with its latest image model',
     t3.length === 1 && t3[0].provider === 'gemini' && t3[0].model === VISION_DEFAULTS.gemini,
     JSON.stringify(t3));
  const keys = c.map((t) => `${t.provider}:${t.model}`);
  ok('no backend tried twice', new Set(keys).size === keys.length, keys.join(' | '));
  ok('keys attached per provider', c[0].key === 'g' && t2[0].key === 'o');
}

sec('CHAIN: imageless planning gets cheap Llama; tier 3 dedupes');
{
  const cfg = fakeCfg({ gemini: 'g', openrouter: 'o' });
  const c = buildChain({ provider: 'gemini', model: 'gemini-3.8-flash', images: false, cfg });
  const t2 = c.filter((t) => t.tier === 2);
  ok('Llama leads tier 2 for imageless text',
     t2[0].provider === 'openrouter' && t2[0].model === OR_TEXT_MODEL, JSON.stringify(t2[0]));
  const c2 = buildChain({ provider: 'openrouter', model: VISION_DEFAULTS.openrouter,
                          images: true, cfg });
  ok('tier 3 skipped when it equals tier 1', !c2.some((t) => t.tier === 3),
     JSON.stringify(c2.map((t) => `${t.tier}:${t.provider}:${t.model}`)));
  const c3 = buildChain({ provider: 'ollama', model: 'qwen2.5vl:7b', images: true,
                          cfg: fakeCfg({}) });
  ok('no keys → lone local tier', c3.length === 1 && c3[0].provider === 'ollama');
}

sec('PENALTY: hot backends sink, never vanish; picks and last resorts stay');
{
  const now = 1_000_000_000;
  const chain = [
    { provider: 'gemini', model: 'gemini-3.8-flash', tier: 1 },
    { provider: 'openrouter', model: 'anthropic/claude-3.5-sonnet', tier: 2 },
    { provider: 'openai', model: 'gpt-4o-mini', tier: 2 },
    { provider: 'gemini', model: 'gemini-2.5-flash', tier: 3 },
  ];
  applyPenalty(chain, { 'openrouter:anthropic/claude-3.5-sonnet': now - 1000 }, now);
  ok('penalised tier-2 sinks below cool tier-2s',
     chain[1].provider === 'openai' && chain[2].provider === 'openrouter',
     chain.map((t) => t.provider).join(','));
  ok('tier 1 and tier 3 never move',
     chain[0].tier === 1 && chain[3].tier === 3);
  const chain2 = [
    { provider: 'gemini', model: 'gemini-3.8-flash', tier: 1 },
    { provider: 'openrouter', model: 'anthropic/claude-3.5-sonnet', tier: 2 },
    { provider: 'openai', model: 'gpt-4o-mini', tier: 2 },
  ];
  applyPenalty(chain2, { 'openrouter:anthropic/claude-3.5-sonnet': now - OVERLOAD_PENALTY_MS - 1 }, now);
  ok('expired penalty ignored', chain2[1].provider === 'openrouter',
     chain2.map((t) => t.provider).join(','));
}

sec('RUN: 503 skips instantly — no sleeping, no waiting');
{
  let slept = 0;
  const chain = [
    { provider: 'gemini', model: 'gemini-3.8-flash', tier: 1 },
    { provider: 'openrouter', model: 'anthropic/claude-3.5-sonnet', tier: 2 },
  ];
  const r = await runChain(chain, {
    call: (t) => (t.tier === 1 ? genFail(E503()) : genOk('{"action":"done"}')),
    sleepFn: async () => { slept++; },
    onPenalty: () => {},
  });
  ok('recovers via tier 2', r.ok && r.provider === 'openrouter' && r.tier === 2,
     JSON.stringify({ ok: r.ok, p: r.provider, t: r.tier }));
  ok('zero waiting on overload', slept === 0, `slept ${slept}x`);
  ok('tried trail names the overload', r.tried?.[0]?.why === 'overload',
     JSON.stringify(r.tried));
}

sec('RUN: empty / unusable / hung tiers all advance');
{
  const chain = (n) => [
    { provider: 'gemini', model: 'a', tier: 1 },
    { provider: 'openrouter', model: 'b', tier: 2 },
  ].slice(0, n);
  const r1 = await runChain(chain(2), {
    call: (t) => (t.tier === 1 ? genOk('   ') : genOk('fine')), onPenalty: () => {},
  });
  ok('empty reply advances', r1.ok && r1.tier === 2 && r1.tried[0].why === 'empty');
  const r2 = await runChain(chain(2), {
    call: (t) => (t.tier === 1 ? genOk('prose, not json') : genOk('{"action":"done"}')),
    validate: (t) => t.trim().startsWith('{'), onPenalty: () => {},
  });
  ok('unusable reply advances', r2.ok && r2.tier === 2 && r2.tried[0].why === 'unusable');
  const r3 = await runChain(chain(2), {
    call: (t, signal) => (t.tier === 1 ? genHang(signal) : genOk('fine')),
    timeoutMs: 40, onPenalty: () => {},
  });
  ok('hung tier times out and advances', r3.ok && r3.tier === 2 && r3.tried[0].why === 'timeout');
}

sec('RUN: 404 advances, 401 skips its whole provider, all-fail is honest');
{
  const chain = [
    { provider: 'gemini', model: 'gemini-2.0-flash', tier: 1 },
    { provider: 'openrouter', model: 'anthropic/claude-3.5-sonnet', tier: 2 },
    { provider: 'gemini', model: 'gemini-2.5-flash', tier: 3 },
  ];
  const r1 = await runChain(chain.map((t) => ({ ...t })), {
    call: (t) => (t.tier === 1 ? genFail(E404()) : genOk('fine')), onPenalty: () => {},
  });
  ok('dead model name advances', r1.ok && r1.tier === 2 && r1.tried[0].why === 'gone');
  const seen = [];
  const r2 = await runChain(chain.map((t) => ({ ...t })), {
    call: (t) => { seen.push(t.provider); return t.tier === 1 ? genFail(E401()) : genOk('fine'); },
    onPenalty: () => {},
  });
  ok('bad key skips same-provider tiers', r2.ok && r2.provider === 'openrouter' && seen.join() === 'gemini,openrouter',
     seen.join());
  const r3 = await runChain([
    { provider: 'gemini', model: 'gemini-3.8-flash', tier: 1 },
    { provider: 'openrouter', model: 'anthropic/claude-3.5-sonnet', tier: 2 },
  ], { call: () => genFail(E503()), onPenalty: () => {} });
  // The COUNT is not asserted: when everything is overloaded the chain now
  // expands into same-provider sibling models, so 2 configured tiers can
  // legitimately become 7 attempts. What must hold is that the message is
  // honest about total failure and names every provider it actually tried.
  ok('all-fail is honest', !r3.ok && /All \d+ backend/.test(r3.message)
     && /gemini/.test(r3.message) && /openrouter/.test(r3.message)
     && /overloaded/.test(r3.message), r3.message);
  ok('the failure count matches the attempts, not the configuration',
     /All (\d+) backend/.exec(r3.message)[1] === String(r3.tried.length),
     `${r3.tried.length} tried`);
}

sec('RUN: lone tier + quota keeps one patient retry (nowhere else to go)');
{
  let slept = 0;
  let n = 0;
  const r = await runChain([{ provider: 'gemini', model: 'm', tier: 1 }], {
    call: () => (++n === 1 ? genFail(E429()) : genOk('recovered')),
    sleepFn: async () => { slept++; }, onPenalty: () => {},
  });
  ok('waits once then recovers', r.ok && r.text === 'recovered' && slept === 1, `slept ${slept}x`);
}

sec('CONTAINER: fallback chain (tiers 2+) + usability gate');
{
  const cfg = fakeCfg({ gemini: 'gk', openrouter: 'ok' });
  const full = buildChain({ provider: 'gemini', model: 'gemini-3.8-flash', images: true, cfg });
  const fb = buildChain({ provider: 'gemini', model: 'gemini-3.8-flash', images: true, cfg, includeTier1: false });
  ok('default chain still leads with tier 1', full[0]?.tier === 1, `tier ${full[0]?.tier}`);
  ok('container chain has NO tier-1 entries', fb.every((t) => t.tier !== 1), fb.map((t) => t.tier).join(','));
  ok('container chain keeps tier 2 + tier 3',
     fb.some((t) => t.tier === 2) && fb.some((t) => t.tier === 3),
     fb.map((t) => `t${t.tier}:${t.provider}`).join(' '));
  ok('keyed tier is usable', hasUsableTier([{ provider: 'gemini', model: 'm', tier: 2, key: 'gk' }]));
  ok('keyless cloud tier is NOT usable',
     !hasUsableTier([{ provider: 'openai', model: 'm', tier: 2, key: '' }]));
  ok('ollama tier is usable without a key',
     hasUsableTier([{ provider: 'ollama', model: 'm', tier: 4, key: undefined }]));
  ok('empty chain is not usable', !hasUsableTier([]));
  ok('skipped tiers do not count',
     !hasUsableTier([{ provider: 'gemini', model: 'm', tier: 2, key: 'gk', skip: true }]));
}

sec('RUN: a throwing validator skips the tier, never kills the box');
{
  const chain = [{ provider: 'gemini', model: 'a', tier: 1 }, { provider: 'gemini', model: 'b', tier: 2 }];
  const r = await runChain(chain.map((t) => ({ ...t })), {
    call: (t) => genOk(`text-from-${t.model}`),
    validate: (text) => { if (text.includes('-a')) throw new Error('weird json'); return true; },
    onPenalty: () => {},
  });
  ok('throwing validate → tier skipped, next runs', r.ok && r.text === 'text-from-b', r.text);
}

sec('CONTAINER: main first → box → main last');
{
  const fbChain = [{ provider: 'openrouter', model: 'm2', tier: 2, key: 'ok' }];
  // 1. Main succeeds → box untouched.
  let boxCalls = 0, mainCalls = 0;
  let r = await runWithMainFallback({
    main: async (signal) => { mainCalls++; return 'main-says-hi'; },
    chain: fbChain, onPenalty: () => {},
    call: () => { boxCalls++; return genOk('box'); },
  });
  ok('main success returns tier 1, box never runs',
     r.ok && r.text === 'main-says-hi' && r.tier === 1 && r.mainAttempt === 1 && boxCalls === 0,
     `box ${boxCalls}x`);
  // 2. Main 503s → box runs tier 2.
  boxCalls = 0; mainCalls = 0;
  r = await runWithMainFallback({
    main: async () => { mainCalls++; throw E503(); },
    chain: fbChain, onPenalty: () => {},
    call: () => { boxCalls++; return genOk('box-saved-it'); },
  });
  ok('main 503 → box tier 2 runs it',
     r.ok && r.text === 'box-saved-it' && r.tier === 2 && mainCalls === 1 && boxCalls === 1,
     `main ${mainCalls}x box ${boxCalls}x`);
  // 3. Main fails + nothing usable → box skipped, main retried (final word).
  boxCalls = 0; mainCalls = 0;
  r = await runWithMainFallback({
    main: async () => { mainCalls++; return mainCalls === 1 ? (() => { throw E503(); })() : 'recovered'; },
    chain: [{ provider: 'openai', model: 'm', tier: 2, key: '' }], onPenalty: () => {},
    call: () => { boxCalls++; return genOk('box'); },
  });
  ok('no usable tier → box skipped, final main retry wins',
     r.ok && r.text === 'recovered' && r.mainAttempt === 2 && boxCalls === 0 && mainCalls === 2,
     `main ${mainCalls}x box ${boxCalls}x`);
  // 4. Everything fails → one honest message naming all three phases.
  mainCalls = 0;
  r = await runWithMainFallback({
    main: async () => { mainCalls++; throw E503(); },
    chain: fbChain, onPenalty: () => {},
    call: () => genFail(E503()),
  });
  ok('total failure names main + box + final retry',
     !r.ok && /Main pipeline failed/.test(r.message) && /Fallback box/.test(r.message)
     && /Final retry/.test(r.message) && mainCalls === 2,
     r.message.slice(0, 120));
  // 5. Main signals: abort-capable + timed.
  let sawSignal = null;
  r = await runWithMainFallback({
    main: async (signal) => { sawSignal = signal; return 'ok'; },
    chain: [], onPenalty: () => {}, call: () => genOk('x'),
  });
  ok('main receives an abort signal + ms timings',
     sawSignal instanceof AbortSignal && typeof r.ms === 'number', `ms=${r.ms}`);
  // 6. Main empty/unusable → box, not instant death.
  r = await runWithMainFallback({
    main: async () => '   ',
    chain: fbChain, onPenalty: () => {},
    call: () => genOk('box-after-empty'),
  });
  ok('main empty → box runs', r.ok && r.text === 'box-after-empty', r.text);
  r = await runWithMainFallback({
    main: async () => 'not-json',
    chain: fbChain, onPenalty: () => {},
    call: () => genOk('{"good":true}'),
    validate: (t) => t.startsWith('{'),
  });
  ok('main unusable → box runs', r.ok && r.text === '{"good":true}', r.text);
}

console.log(`\ntest-failover: ${P} passed, ${F} failed`);
process.exit(F ? 1 : 0);
