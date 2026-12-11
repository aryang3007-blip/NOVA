/**
 * NOVA :: fastest-vision auto-pick tests
 * ======================================
 * Auto vision = fastest KEYED cloud model. Measured bench ms always beats
 * static hints; Ollama is never auto-picked; the pinned model is never sent
 * to a different provider than the one it was chosen for.
 *
 *   node tests/test-vision-pick.mjs
 */
import { rankVisionCandidates, VISION_DEFAULTS, PROVIDERS } from '../js/ai/providers.js';
import { ScreenAgent } from '../js/ai/screen-agent.js';

let P = 0, F = 0;
const ok = (cond, name) => { if (cond) { P++; } else { F++; console.error('FAIL:', name); } };
const first = (cands, bench) => rankVisionCandidates(cands, bench)[0];

// 1. measured ms beats everything
{
  const cands = [
    { provider: 'gemini', model: 'gemini-2.0-flash' },
    { provider: 'openai', model: 'gpt-4o-mini' },
  ];
  const w = first(cands, { 'gemini:gemini-2.0-flash': 2000, 'openai:gpt-4o-mini': 200 });
  ok(w.provider === 'openai', 'bench winner picked despite hint order');
}

// 2. hints break ties when nothing is measured
{
  const cands = [
    { provider: 'anthropic', model: 'claude-opus-4-1' },
    { provider: 'anthropic', model: 'claude-3-5-haiku-20241022' },
  ];
  ok(first(cands, {}).model.includes('haiku'), 'haiku outranks opus on hints');
}

// 3. unmeasured candidates sort after measured ones
{
  const cands = [
    { provider: 'groq', model: VISION_DEFAULTS.groq },
    { provider: 'gemini', model: 'gemini-2.0-flash' },
  ];
  ok(first(cands, { 'gemini:gemini-2.0-flash': 9999 }).provider === 'gemini',
    'slow-but-measured beats unmeasured');
}

// 4. does not mutate the input
{
  const cands = [
    { provider: 'openai', model: 'gpt-4o' },
    { provider: 'gemini', model: 'gemini-2.0-flash' },
  ];
  rankVisionCandidates(cands, { 'gemini:gemini-2.0-flash': 1 });
  ok(cands[0].provider === 'openai', 'input order untouched');
}

// 5. unknown providers sink below known ones
{
  const cands = [
    { provider: 'mystery', model: 'mystery-flash' },
    { provider: 'gemini', model: 'gemini-2.0-flash' },
  ];
  ok(first(cands, {}).provider === 'gemini', 'unknown provider sinks');
}

// 6. every keyed cloud provider has a vision default
{
  const ids = Object.values(PROVIDERS).filter((p) => p.needsKey && p.id !== 'ollama').map((p) => p.id);
  ok(ids.length > 0 && ids.every((id) => typeof VISION_DEFAULTS[id] === 'string' && VISION_DEFAULTS[id]),
    `vision defaults cover: ${ids.join(',')}`);
}

// 7. groq/openrouter defaults are vision-capable (their defaultModel is not)
{
  ok(!/llama-3\.3-70b/i.test(VISION_DEFAULTS.groq), 'groq default is not the text-only llama');
  ok(!/llama-3\.3-70b/i.test(VISION_DEFAULTS.openrouter), 'openrouter default is not the text-only llama');

  // Groq's Llama/Mixtral/Gemma generation is a trap: those IDs were every one
  // of them retired by 2026-08-16, so a catalogue that still names them sends
  // every request to a 404 that the failover has to walk past.
  const RETIRED_GROQ = /llama-3\.3-70b-versatile|llama-3\.1-8b-instant|mixtral-8x7b|gemma2-9b-it|llama-4-scout/;
  ok(!PROVIDERS.groq.models.some((m) => RETIRED_GROQ.test(m)),
    `no retired IDs in the groq catalogue: ${PROVIDERS.groq.models.join(',')}`);
  // And the vision default must actually be one of the models we advertise.
  ok(PROVIDERS.groq.models.includes(VISION_DEFAULTS.groq),
    `groq vision default is in its catalogue: ${VISION_DEFAULTS.groq}`);
}

// pickVisionBackend with a fake config (agent needs no screen for picking)
const fakeAgent = (keys, { bench = {}, vProv = 'auto', vModel = '', resolved = null } = {}) =>
  new ScreenAgent({
    screen: null, actions: null, cursor: null,
    ai: { resolvedProvider: resolved },
    config: {
      get: (k) => (k === 'visionBench' ? bench : k === 'visionProvider' ? vProv : k === 'visionModel' ? vModel : undefined),
      getKey: (id) => keys[id] || '',
    },
  });

// 8. auto honours bench data
{
  const b = fakeAgent({ openai: 'k', gemini: 'k' },
    { bench: { 'gemini:gemini-2.0-flash': 2000, 'openai:gpt-4o-mini': 200 } }).pickVisionBackend();
  ok(b && b.id === 'openai' && b.model === 'gpt-4o-mini', 'auto picks the benched-fastest backend');
}

// 9. auto without bench uses hints (haiku outranks flash)
{
  const b = fakeAgent({ anthropic: 'k', gemini: 'k' }).pickVisionBackend();
  ok(b && b.id === 'anthropic' && b.model === VISION_DEFAULTS.anthropic,
    'auto without bench prefers the hint-fastest keyed provider');
}

// 10. no keys → null (caller falls back to local)
{
  ok(fakeAgent({}).pickVisionBackend() === null, 'auto with no keys returns null');
}

// 11. pinned provider keeps its pinned model
{
  const b = fakeAgent({ openai: 'k', gemini: 'k' },
    { vProv: 'openai', vModel: 'gpt-4o', bench: { 'gemini:gemini-2.0-flash': 1 } }).pickVisionBackend();
  ok(b && b.id === 'openai' && b.model === 'gpt-4o', 'pinned provider+model win over bench');
}

// 12. pinned provider without that model falls back to its vision default
{
  const b = fakeAgent({ groq: 'k' }, { vProv: 'groq' }).pickVisionBackend();
  ok(b && b.id === 'groq' && b.model === VISION_DEFAULTS.groq, 'pinned groq gets a vision-capable model');
}

// 13. auto never sends the pinned model to another provider
{
  const b = fakeAgent({ openai: 'k' }, { vModel: 'gemini-2.0-flash' }).pickVisionBackend();
  ok(b && b.model !== 'gemini-2.0-flash', 'stale pinned model not reused cross-provider');
}

// 14. ollama is never auto-picked even when "keyed"
{
  const b = fakeAgent({ ollama: 'k', openai: 'k' }).pickVisionBackend();
  ok(b && b.id !== 'ollama', 'ollama excluded from auto');
}

console.log(`test-vision-pick: ${P} passed, ${F} failed`);
process.exit(F ? 1 : 0);
