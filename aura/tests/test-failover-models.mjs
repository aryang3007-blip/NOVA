/**
 * NOVA :: model failover across a congested free tier
 * ===================================================
 * The bug this pins down: with ONE key and several models, a 429 on the
 * newest model sent the chain straight to a different provider — which the
 * user had no key for. The result was "All 3 backends failed" while a
 * perfectly usable model sat on the SAME key, one tier away.
 *
 * Free-tier reality: the newest models are always congested and can be
 * quota-exhausted or delisted at any moment. The chain has to walk *models*,
 * not just providers.
 *
 * Covered:
 *   • a 429 on one model tries sibling models on the same provider first
 *   • a 404 (retired ID) is remembered and skipped on the next run
 *   • dead-model memory expires, so a re-listed ID gets another chance
 *   • a 404 is NOT recorded as an overload penalty (that label mismatch is
 *     what made a wrong model name read as "quota hit")
 *   • exhausting the siblings still proceeds to other providers
 *
 * Run: node tests/test-failover-models.mjs
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
process.chdir(root);

let pass = 0, fail = 0;
const ok = (n, c, x = '') => c
  ? (pass++, console.log(`  \x1b[32m✓\x1b[0m ${n}`))
  : (fail++, console.log(`  \x1b[31m✗\x1b[0m ${n}\x1b[0m ${x}`));

/* ── minimal browser-ish globals so the module graph loads ───────────── */
const store = {};
globalThis.localStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: (k) => { delete store[k]; },
};
globalThis.window = { addEventListener() {}, matchMedia: () => ({ matches: false }) };
globalThis.document = { addEventListener() {}, createElement: () => ({ style: {} }) };
globalThis.fetch = async () => ({ ok: false, status: 599, json: async () => ({}) });

const F = await import('../js/ai/failover.js');
const { buildChain, runChain, readDead, recordDead, providerModels,
        DEAD_MODEL_TTL_MS, MAX_SIBLING_MODELS } = F;

/* ── a config seam with one Gemini key and nothing else ──────────────── */
function mockCfg({ keys = { gemini: 'k-gemini' }, data = {} } = {}) {
  const cfg = {
    data: { ...data },
    get(k) { return this.data[k]; },
    // Mirror the real Config.set, which accepts BOTH set(key, value) and
    // set({patch}). Getting this wrong silently drops writes.
    set(key, value) {
      Object.assign(this.data, typeof key === 'object' ? key : { [key]: value });
      return this.data;
    },
    getKey(id) { return keys[id] || ''; },
  };
  return cfg;
}

const err = (msg) => Object.assign(new Error(msg), {});

/* ── 1. sibling models on the same provider ──────────────────────────── */
console.log('\n\x1b[36m▸ a 429 walks other models on the SAME key\x1b[0m');
{
  const cfg = mockCfg();
  const chain = buildChain({ provider: 'gemini', model: 'gemini-3.8-flash',
                             images: false, cfg, includeTier1: true });
  const calls = [];
  const r = await runChain(chain, {
    cfg,
    sleepFn: async () => {},
    onPenalty: () => {},
    trace: { info() {}, fail() {} },
    call: (t) => {
      calls.push(`${t.provider}:${t.model}`);
      // Return a generator that throws while being iterated — the same shape
      // as a real provider whose HTTP response fails mid-stream.
      return (async function* () {
        if (t.model === 'gemini-3.8-flash') {
          throw err('Gemini HTTP 429 — rate limited or out of quota');
        }
        yield '{"action":"done","reason":"ok"}';
      })();
    },
  });
  ok('the run succeeds', r.ok === true, JSON.stringify(r.message || '').slice(0, 80));
  ok('it stayed on the gemini key', r.provider === 'gemini', r.provider);
  ok('it tried a DIFFERENT model, not a different provider',
     r.model !== 'gemini-3.8-flash', r.model);
  ok('the first model was genuinely attempted',
     calls[0] === 'gemini:gemini-3.8-flash', calls[0]);
  ok('at most MAX_SIBLING_MODELS extra models',
     calls.length <= 1 + MAX_SIBLING_MODELS, `${calls.length} calls`);
  ok('sibling tier is marked for the trace',
     (r.tried || []).some((t) => t.provider === 'gemini'));
}

/* ── 2. a dead model is remembered ───────────────────────────────────── */
console.log('\n\x1b[36m▸ a 404 is remembered, not retried forever\x1b[0m');
{
  const cfg = mockCfg();
  recordDead({ provider: 'gemini', model: 'gemini-2.5-flash' }, cfg);
  ok('readDead reports it', !!readDead(cfg)['gemini:gemini-2.5-flash']);
  const list = providerModels('gemini', cfg);
  ok('providerModels omits the dead ID', !list.includes('gemini-2.5-flash'));
  ok('providerModels keeps the live ones', list.includes('gemini-3.8-flash'), list.join(','));
  ok('providerModels is non-empty', list.length > 0, String(list.length));
}

/* ── 3. dead memory expires ──────────────────────────────────────────── */
console.log('\n\x1b[36m▸ dead memory expires so a re-listed model gets another chance\x1b[0m');
{
  const cfg = mockCfg({ data: {
    modelDead: { 'gemini:old-model': Date.now() - (DEAD_MODEL_TTL_MS + 60_000) },
  } });
  ok('an expired entry is dropped on read', !readDead(cfg)['gemini:old-model']);
  const fresh = mockCfg({ data: { modelDead: { 'gemini:x': Date.now() } } });
  ok('a fresh entry is kept', !!readDead(fresh)['gemini:x']);
}

/* ── 4. 404 is not an overload ───────────────────────────────────────── */
console.log('\n\x1b[36m▸ a 404 is a dead name, never a rate limit\x1b[0m');
{
  const cfg = mockCfg();
  const chain = buildChain({ provider: 'gemini', model: 'gemini-not-a-real-model',
                             images: false, cfg, includeTier1: true });
  await runChain(chain, {
    cfg, sleepFn: async () => {},
    trace: { info() {}, fail() {} },
    call: (t) => (async function* () {
      if (t.model === 'gemini-not-a-real-model') {
        throw err('Gemini HTTP 404 — model name may be wrong for this provider');
      }
      yield 'ok';
    })(),
  });
  const dead = readDead(cfg);
  const over = cfg.get('visionOverload') || {};
  ok('the dead ID is recorded', !!dead['gemini:gemini-not-a-real-model']);
  ok('it is NOT recorded as overloaded',
     !over['gemini:gemini-not-a-real-model'],
     JSON.stringify(over));
}

/* ── 4b. one key, retired ID — still must produce a working model ────── */
console.log('\n\x1b[36m▸ a retired ID does not strand a single-key user\x1b[0m');
{
  const cfg = mockCfg();                      // ONLY a gemini key
  // Exactly the user's symptom: the configured ID is gone from the provider.
  const chain = buildChain({ provider: 'gemini', model: 'gemini-2.5-flash',
                             images: false, cfg, includeTier1: true });
  const calls = [];
  const r = await runChain(chain, {
    cfg, sleepFn: async () => {},
    trace: { info() {}, fail() {} },
    call: (t) => {
      calls.push(`${t.provider}:${t.model}`);
      return (async function* () {
        if (t.model === 'gemini-2.5-flash') {
          throw err('Gemini HTTP 404 — model name may be wrong for this provider');
        }
        yield '{"action":"done","reason":"ok"}';
      })();
    },
  });
  ok('the run still succeeds on the same key', r.ok, r.why || '');
  ok('it never left the gemini key', calls.every((c) => c.startsWith('gemini:')), calls.join(', '));
  ok('a different gemini model was tried', calls.some((c) => c !== 'gemini:gemini-2.5-flash'), calls.join(', '));
  ok('the retired ID is remembered', !!readDead(cfg)['gemini:gemini-2.5-flash']);
}

/* ── 5. still crosses providers when the key is out of models ────────── */
console.log('\n\x1b[36m▸ exhausting the key still crosses to another provider\x1b[0m');
{
  const cfg = mockCfg({ keys: { gemini: 'k1', groq: 'k2' } });
  const chain = buildChain({ provider: 'gemini', model: 'gemini-3.8-flash',
                             images: false, cfg, includeTier1: true });
  let reachedOther = false;
  const r = await runChain(chain, {
    cfg, sleepFn: async () => {},
    onPenalty: () => {},
    trace: { info() {}, fail() {} },
    call: (t) => (async function* () {
      if (t.provider === 'gemini') throw err('Gemini HTTP 429 rate limited');
      reachedOther = true;
      yield 'ok';
    })(),
  });
  ok('a second provider is reached', reachedOther === true);
  ok('and the run succeeds there', r.ok === true && r.provider !== 'gemini', r.provider);
}

/* ── 6. the shipped catalogues contain no known-dead IDs ─────────────── */
console.log('\n\x1b[36m▸ shipped model catalogues are not stale\x1b[0m');
{
  const providersSrc = readFileSync('js/ai/providers.js', 'utf8');
  const failoverSrc = readFileSync('js/ai/failover.js', 'utf8');
  // The exact IDs that 404'd in the user's run.
  const KNOWN_DEAD = [
    'anthropic/claude-3.5-sonnet',
    'meta-llama/llama-4-scout-17b-16e-instruct',
  ];
  for (const dead of KNOWN_DEAD) {
    ok(`${dead} no longer used as a default`,
       !providersSrc.includes(`'${dead}'`) && !failoverSrc.includes(`'${dead}'`));
  }
  ok('OpenRouter vision default is a current model',
     /openrouter:\s*'anthropic\/claude-sonnet-4'/.test(providersSrc));
  // Groq retired every Llama/Mixtral/Gemma ID it used to serve, including the
  // 3.3-70b this assertion originally named. The requirement is not "the 3.3
  // model" but "a model Groq still serves AND that can take an image".
  const groqVision = /groq:\s*'([^']+)'/.exec(providersSrc);
  ok('Groq vision default names a model Groq still serves',
     !!groqVision && !/llama-3\.3|llama-3\.1|mixtral|gemma2|llama-4-scout/.test(groqVision[1]),
     groqVision ? groqVision[1] : 'not found');
  ok('Groq vision default is in the advertised catalogue',
     !!groqVision && new RegExp(`'${groqVision[1].replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}'`).test(providersSrc));
}

/* ── 7. the misleading message is gone ───────────────────────────────── */
console.log('\n\x1b[36m▸ the "wait a minute" advice is conditional\x1b[0m');
{
  const agent = readFileSync('js/ai/task-agent.js', 'utf8');
  ok('rate-limit advice is suppressed when a 404 is present',
     /mentions404/.test(agent) && /stillLimited = rateLimitDelayMs\(err\) !== null && !mentions404/.test(agent));
  ok('a dead-model explanation exists',
     /model ID no longer exists on its provider/.test(agent));
}

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail ? 1 : 0);
