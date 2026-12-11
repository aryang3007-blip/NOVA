/**
 * NOVA :: Overload Failover Box
 * ------------------------------
 * The planning and vision paths used to pick ONE provider + ONE model: when
 * it 503'd (Gemini "high demand" is per-model capacity, not your key), NOVA
 * gave up — "Planning error: Gemini HTTP 503" — even with a perfectly good
 * OpenRouter key sitting in Settings. Chat already failed over; this box
 * gives planning + vision the same treatment, with one extra rule the user
 * asked for: SPEED. /screen is for quick on-screen work, so overloads fail
 * over INSTANTLY (no waiting) — timeouts only bound hangs.
 *
 * THE CHAIN (3 tiers, user's spec):
 *   Tier 1 — the configured selection. Always tried first, always.
 *   Tier 2 — the smart chain: OTHER keyed backends, OpenRouter preferred
 *            (Claude for vision, Llama for imageless planning text), then
 *            the rest fastest-first. Image-aware: a text-only model NEVER
 *            receives screenshots. Recently-overloaded backends sink to the
 *            end (penalty, not exile — they may have recovered).
 *   Tier 3 — back to the ORIGINAL key with its latest image-capable model
 *            (Google retires old models — this tier survives 404s too).
 *
 * ERROR SENSE (per failure, not per superstition):
 *   overload (503-class) → next tier instantly, no sleep, no retry-in-place.
 *   gone     (404/dead model name) → next tier (per-MODEL failure).
 *   auth     (401/403/bad key) → skip every other tier on the SAME key,
 *            continue cross-provider (a bad Gemini key must not block the
 *            good OpenRouter one).
 *   quota    (429) → next tier instantly (quota is per-key, so a fresh key
 *            is the fastest cure). SINGLE-tier chains keep ONE patient
 *            wait+retry — when there is nowhere to go, waiting beats dying.
 *   timeout/empty/unusable reply → next tier.
 *
 * NOTHING CALLS THIS BOX FIRST. The agents run the MAIN pipeline — the
 * user's chosen model on the user's chosen key — before AND after the box
 * (see runWithMainFallback): main attempt → fallback container (tiers 2+,
 * only when a tier can actually run) → main attempt again as the final
 * word. The box is a container, not the pipeline: with no other keys it
 * skips instantly instead of failing slowly, and transient 503s get a
 * final direct retry on the key the user actually has.
 *
 * Nothing here waits except that lone single-tier quota retry. Worst case
 * is bounded by TIER_TIMEOUT_MS per tier; the explicit-error case — the
 * 503 the user kept hitting — resolves in milliseconds-to-seconds.
 *
 * @module ai/failover
 */

import { getProvider, VISION_DEFAULTS, rankVisionCandidates } from './providers.js';
import { config } from '../core/config.js';

/** One tier gets this long before the chain moves on (hangs only — explicit
 *  errors skip instantly without touching the clock). */
export const TIER_TIMEOUT_MS = 30000;

/** A backend that just overloaded sinks to the end of Tier 2 for this long. */
export const OVERLOAD_PENALTY_MS = 10 * 60 * 1000;

/** 503-class: hot model, not a broken one. Includes Google's own phrasing. */
// NOTE: 429 deliberately does NOT appear here. It used to, which meant a
// rate limit was classified 'overload' and silently lost its retry path;
// QUOTA_RX below owns 429.
export const OVERLOAD_RX = /\b50[234]\b|overload|unavailable|capacity|server error|try again later|high demand/i;
/** Dead model name (retired IDs 404). Per-MODEL — the key may be fine. */
const MODEL_GONE_RX = /\b404\b|not found|unknown model|model name may be wrong/i;
/** Bad key. Per-KEY — other tiers on the same provider are pointless. */
const AUTH_RX = /\b401\b|\b403\b|api key|invalid key|unauthenticated|permission denied/i;
/** Quota. Per-KEY — failing over to a fresh key beats waiting. */
const QUOTA_RX = /\b429\b|rate.?limited|rate.?limit|quota|too many requests|retry in/i;

/** Cheap text planner for imageless Tier-2 (OpenRouter, user's pick). */
export const OR_TEXT_MODEL = 'meta-llama/llama-3.3-70b-instruct';

/** How long a 404'd model ID is skipped before we try it again. */
export const DEAD_MODEL_TTL_MS = 24 * 60 * 60 * 1000;

/**
 * How many extra models on the SAME provider to try before crossing to a
 * different backend. Three is enough to clear a congested free tier without
 * turning one failure into a long serial walk.
 */
export const MAX_SIBLING_MODELS = 3;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * @param {any} err
 * @param {boolean} [aborted] our own tier timeout fired
 * @returns {'overload'|'gone'|'auth'|'quota'|'timeout'|'other'}
 */
export function classifyModelError(err, aborted = false) {
  if (aborted) return 'timeout';
  const msg = String(err?.message ?? err ?? '');
  if (OVERLOAD_RX.test(msg)) return 'overload';
  if (AUTH_RX.test(msg)) return 'auth';
  if (MODEL_GONE_RX.test(msg)) return 'gone';
  if (QUOTA_RX.test(msg)) return 'quota';
  return 'other';
}

/**
 * Build the 3-tier chain. Pure (reads keys/penalties through `cfg`).
 * @param {object} o
 * @param {string} o.provider  Tier-1 provider id (the configured selection)
 * @param {string} o.model     Tier-1 model
 * @param {boolean} [o.images] screenshots ride along → text-only models excluded
 * @param {string} [o.localModel] offline Ollama fallback, appended dead last
 * @param {object} [o.cfg]     config seam (default: live config)
 * @returns {Array<{provider:string, model:string, tier:number, key:string|undefined}>}
 */
export function buildChain({ provider, model, images = false, localModel = '', cfg = config, includeTier1 = true } = {}) {
  const P = provider, M = model;
  const chain = [];
  const seen = new Set();
  const push = (prov, mod, tier) => {
    const k = `${prov}:${mod}`;
    if (!prov || !mod || seen.has(k)) return;
    seen.add(k);
    const p = getProvider(prov);
    chain.push({ provider: prov, model: mod, tier,
                 key: p?.needsKey ? cfg?.getKey?.(p.id) : undefined });
  };

  // Tier 1 — the user's selection. Unconditional (unless the caller runs it
  // as the main pipeline and wants the fallback-container chain only).
  if (includeTier1) push(P, M, 1);

  // Tier 2 — the smart chain: other keyed backends, OpenRouter preferred.
  const bench = cfg?.get?.('visionBench') || {};
  const orFirst = [];
  const rest = [];
  for (const id of ['openrouter', 'gemini', 'openai', 'groq', 'anthropic']) {
    if (id === P) continue;
    const p = getProvider(id);
    if (!p || p.id === 'ollama') continue;
    if (p.needsKey && !cfg?.getKey?.(id)) continue;
    if (!images && id === 'openrouter') {
      // Imageless planning text: cheap Llama leads OpenRouter's entry…
      orFirst.push({ provider: id, model: OR_TEXT_MODEL });
    }
    const vm = VISION_DEFAULTS[id] || p.defaultModel;
    if (vm) (id === 'openrouter' ? orFirst : rest).push({ provider: id, model: vm });
  }
  // …then the remainder fastest-first (measured bench, else speed hints).
  const ordered = [...orFirst, ...rankVisionCandidates(rest, bench)];
  for (const c of ordered) push(c.provider, c.model, 2);

  // Recently-overloaded Tier-2 backends sink (penalty, not exile).
  applyPenalty(chain, readPenalties(cfg), Date.now());

  // Tier 3 — back to the ORIGINAL key with its latest image-capable model.
  if (P && P !== 'ollama' && P !== 'local') push(P, VISION_DEFAULTS[P], 3);

  // Tier 4 (optional) — offline Ollama model, dead last.
  if (localModel) push('ollama', localModel, 4);

  return chain;
}

/**
 * ── DEAD MODEL MEMORY ───────────────────────────────────────────────────
 * A 404 means the model ID does not exist on that provider (retired, typo,
 * or a name that never shipped). Retrying it costs a full round trip and
 * makes the failover report read like everything is broken, when usually it
 * is one stale string. Remember it for a day and skip it next time.
 *
 * Distinct from the OVERLOAD penalty on purpose: overload is "busy, try
 * later", dead is "this name is wrong, stop asking". Conflating them is how
 * a 404 got reported as a rate limit.
 */
export function readDead(cfg = config) {
  try {
    const all = { ...(cfg?.get?.('modelDead') || {}) };
    const cutoff = Date.now() - DEAD_MODEL_TTL_MS;
    for (const k of Object.keys(all)) if (Number(all[k]) < cutoff) delete all[k];
    return all;
  } catch { return {}; }
}

export function recordDead(tier, cfg = config) {
  try {
    const all = readDead(cfg);
    all[`${tier.provider}:${tier.model}`] = Date.now();
    cfg?.set?.('modelDead', all);
  } catch { /* observability never blocks a run */ }
}

export function forgetDead(cfg = config) {
  try { cfg?.set?.('modelDead', {}); } catch { /* ignore */ }
  return true;
}

/**
 * Every model ID a provider declares, best-first, minus anything known dead.
 * This is the list the failover walks when a model is overloaded, retired or
 * out of quota on the user's key.
 */
export function providerModels(provId, cfg = config) {
  const p = getProvider(provId);
  if (!p) return [];
  const all = (Array.isArray(p.models) && p.models.length) ? p.models : [p.defaultModel];
  const dead = readDead(cfg);
  return all.filter((m) => m && !dead[`${provId}:${m}`]);
}

/** @returns {Record<string, number>} 'provider:model' → last-overload epoch ms */
export function readPenalties(cfg = config) {
  try { return { ...(cfg?.get?.('visionOverload') || {}) }; }
  catch { return {}; }
}

/**
 * Move recently-overloaded Tier-2 entries to the end (stable). Tier 1 (the
 * user's explicit pick) and Tier 3+ (last resorts) never move. Pure.
 */
export function applyPenalty(chain, penalties = {}, now = Date.now()) {
  const hot = (t) => {
    const ts = Number(penalties?.[`${t.provider}:${t.model}`]);
    return Number.isFinite(ts) && (now - ts) < OVERLOAD_PENALTY_MS;
  };
  const cool = [], warm = [];
  for (const t of chain) (t.tier === 2 && hot(t) ? warm : cool).push(t);
  // Rebuild stable: cool Tier-2s keep order, warm sink past them but stay
  // ahead of Tier 3+ (still preferred over last resorts).
  const head = cool.filter((t) => t.tier <= 2);
  const tail = cool.filter((t) => t.tier > 2);
  const next = [...head, ...warm, ...tail];
  chain.length = 0;
  chain.push(...next);
  return chain;
}

/**
 * Record an overload against a backend (10-minute Tier-2 demotion). Best
 * effort — persistence must never break generation.
 */
export function recordPenalty(tier, cfg = config) {
  try {
    const all = readPenalties(cfg);
    all[`${tier.provider}:${tier.model}`] = Date.now();
    const cutoff = Date.now() - OVERLOAD_PENALTY_MS;
    for (const k of Object.keys(all)) if (all[k] < cutoff) delete all[k];
    cfg?.set?.('visionOverload', all);
  } catch { /* observability never blocks a run */ }
}

const SHORT_WHY = {
  overload: 'overloaded', gone: 'dead model name', auth: 'bad key',
  quota: 'quota hit', timeout: 'timed out', empty: 'empty reply',
  unusable: 'unusable reply', other: 'error',
};

/**
 * Can ANY tier in this chain actually run? A tier is usable when its
 * provider needs no key (local Ollama) or a key was resolved for it.
 * The orchestrator skips the whole box on false — with no other keys a
 * fallback run would only fail slowly, so it fails (skips) instantly.
 * @param {Array} chain
 * @returns {boolean}
 */
export function hasUsableTier(chain) {
  for (const t of chain || []) {
    if (!t || t.skip) continue;
    const p = getProvider(t.provider);
    if (!p) continue;
    if (!p.needsKey || t.key) return true;
  }
  return false;
}

/**
 * Run the chain. Each tier gets a fresh stream + its own timeout; explicit
 * errors skip INSTANTLY (no sleeping — speed is the point).
 *
 * @param {Array} chain from buildChain()
 * @param {object} o
 * @param {Function} o.call async (tier, signal) => async-iterable of deltas
 * @param {Function} [o.validate] (text) => true when the reply is usable
 * @param {number} [o.timeoutMs]
 * @param {object} [o.trace] trace sink ({info,fail})
 * @param {string} [o.label]
 * @param {Function} [o.onPenalty] (tier) — default records via live config
 * @param {Function} [o.sleepFn] seam (single-tier quota retry only)
 * @returns {Promise<{ok:boolean, text?:string, provider?:string, model?:string,
 *          tier?:number, ms?:number, tried?:Array, message?:string}>}
 */
export async function runChain(chain, { call, validate = null, timeoutMs = TIER_TIMEOUT_MS,
                                        trace = null, label = 'model', onPenalty = null,
                                        sleepFn = sleep, cfg = config } = {}) {
  const tried = [];
  const tiers = (chain || []).slice();
  let lastErr = null;
  let quotaWaited = false;
  // NOTE: thread cfg through — without it a mock/caller config silently
  // gets bypassed and penalties land in the live config instead.
  const penalise = onPenalty || ((t) => recordPenalty(t, cfg));

  for (let i = 0; i < tiers.length; i++) {
    const t = tiers[i];
    if (t.skip) continue;
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    const t0 = Date.now();
    let text = '';
    try {
      for await (const d of call(t, ctl.signal)) text += d;
      clearTimeout(timer);
      if (!text.trim()) {
        tried.push({ ...t, why: 'empty' });
        trace?.info?.(`Tier ${t.tier} (${t.provider})`, 'replied empty — next backend…');
        continue;
      }
      if (validate) {
        // A validator that THROWS on weird text must not kill the box —
        // that tier is simply unusable, like a failed check.
        let good = false;
        try { good = !!validate(text); } catch { good = false; }
        if (!good) {
          tried.push({ ...t, why: 'unusable' });
          trace?.info?.(`Tier ${t.tier} (${t.provider})`, 'reply unusable — next backend…');
          continue;
        }
      }
      if (t.tier > 1) {
        trace?.info?.('Failover', `${label} ran via Tier ${t.tier} ${t.provider}:${t.model} `
          + `after ${tried.map((x) => `${x.provider} (${SHORT_WHY[x.why] || x.why})`).join(', ')}.`);
      }
      return { ok: true, text: text.trim(), provider: t.provider, model: t.model,
               tier: t.tier, ms: Date.now() - t0, tried };
    } catch (err) {
      clearTimeout(timer);
      lastErr = err;
      const kind = classifyModelError(err, ctl.signal.aborted);
      tried.push({ ...t, why: kind });
      if (kind === 'auth') {
        // Same key is dead — skip its other tiers, keep cross-provider ones.
        for (const u of tiers) if (u.provider === t.provider) u.skip = true;
        trace?.info?.(`Tier ${t.tier} (${t.provider})`, 'key rejected — skipping that provider…');
        continue;
      }
      if (kind === 'overload') penalise(t);

      // Lone tier + quota: nowhere left to go, so ONE patient wait+retry.
      // This MUST be tested before the sibling expansion below: that expansion
      // inserts models on the same key, which made the old
      // `tiers.filter(...).length <= 1` guard permanently false and turned
      // this branch into unreachable code. "Alone" means no usable tier
      // remains after this one -- not that the chain was short at the start.
      const alone = i >= tiers.length - 1
        || tiers.slice(i + 1).every((u) => u.skip);
      if (kind === 'quota' && alone && !quotaWaited) {
        quotaWaited = true;
        const m = /retry in ([\d.]+)\s*s/i.exec(String(err?.message || ''));
        const wait = m ? Math.min(Math.ceil(parseFloat(m[1]) * 1000), 60000) : 15000;
        trace?.info?.(`Tier ${t.tier} (${t.provider})`,
          `quota hit, no fallback configured — retrying once in ${Math.round(wait / 1000)}s…`);
        tiers.splice(i + 1, 0, { ...t });
        await sleepFn(wait);
        continue;
      }

      // ── SAME PROVIDER, DIFFERENT MODEL ──────────────────────────────────
      // This is the fix for free-tier keys. A 429 on `gemini-3.8-flash`
      // says nothing about `gemini-2.5-flash-lite` — they have separate
      // quotas, and on a free key the newest models are ALWAYS congested.
      // Before this, the chain jumped straight to a different provider, so a
      // user holding one Gemini key could end up with nothing to run.
      // 'gone' belongs here too: a retired ID on a single-key setup must
      // still walk the provider's LIVE models instead of giving up.
      if ((kind === 'overload' || kind === 'quota' || kind === 'gone') && !t.skip) {
        const already = new Set(tiers.map((u) => `${u.provider}:${u.model}`));
        tried.forEach((u) => already.add(`${u.provider}:${u.model}`));
        const siblings = providerModels(t.provider, cfg)
          .filter((m) => !already.has(`${t.provider}:${m}`))
          .slice(0, MAX_SIBLING_MODELS);
        if (siblings.length) {
          // Insert right after this tier: staying on the same key is cheaper
          // and faster than re-authenticating somewhere else.
          tiers.splice(i + 1, 0, ...siblings.map((m) => ({
            provider: t.provider, model: m, tier: t.tier, key: t.key,
            sibling: true,
          })));
          trace?.info?.(`Tier ${t.tier} (${t.provider})`,
            `${SHORT_WHY[kind] || 'busy'} on ${t.model} — trying ${siblings.join(', ')} on the same key…`);
        }
      }

      // A retired model ID is remembered so the next run does not waste a
      // round trip on it. (Previously this wrote an OVERLOAD penalty, which
      // is why a 404 later surfaced as "quota hit".)
      if (kind === 'gone') recordDead(t, cfg);
      trace?.info?.(`Tier ${t.tier} (${t.provider})`,
        `${SHORT_WHY[kind] || 'failed'} — next backend…`);
    }
  }

  const path = tried.map((x) => `${x.provider}:${String(x.model).slice(0, 40)} (${SHORT_WHY[x.why] || x.why})`).join(' → ');
  const tail = String(lastErr?.message || lastErr || '').split('\n')[0].slice(0, 160);
  return { ok: false, tried,
           message: `All ${tried.length} backend(s) failed (${path}).${tail ? ` Last: ${tail}` : ''}` };
}

/**
 * THE CONTAINER ENTRY POINT. Both agents call this instead of runChain.
 *
 *   1. MAIN pipeline first: `main(signal)` — the user's chosen model on the
 *      user's chosen key, one direct timeout-bounded attempt.
 *   2. FALLBACK box: `chain` (tiers 2+, built with includeTier1:false) —
 *      but ONLY when hasUsableTier() says a tier can run. No other keys
 *      and no local model → skipped instantly with a trace note.
 *   3. MAIN pipeline again: transient 503s often clear within seconds, and
 *      the user's own key is the final word — not the box.
 *
 * @param {object} o
 * @param {Function} o.main async (signal) => full reply text (throws on error)
 * @param {Array} [o.chain] fallback-container chain (tier-1 entries ignored)
 * @param {Function} o.call box tier streams (same contract as runChain)
 * @param {Function} [o.validate] (text) => usable?
 * @param {number} [o.timeoutMs]
 * @param {object} [o.trace] ({info,fail})
 * @param {string} [o.label]
 * @param {Function} [o.onPenalty]
 * @param {Function} [o.sleepFn]
 * @returns {Promise<{ok, text?, provider?, model?, tier?, mainAttempt?,
 *          ms?, tried, message?}>}
 */
export async function runWithMainFallback({ main, chain = [], call, validate = null,
    timeoutMs = TIER_TIMEOUT_MS, trace = null, label = 'model',
    onPenalty = null, sleepFn = sleep } = {}) {
  const t00 = Date.now();
  const tried = [];
  const attemptMain = async () => {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    const t0 = Date.now();
    try {
      const text = String(await main(ctl.signal) ?? '');
      clearTimeout(timer);
      if (!text.trim()) return { ok: false, why: 'empty', ms: Date.now() - t0 };
      if (validate) {
        let good = false;
        try { good = !!validate(text); } catch { good = false; }
        if (!good) return { ok: false, why: 'unusable', ms: Date.now() - t0 };
      }
      return { ok: true, text: text.trim(), ms: Date.now() - t0 };
    } catch (err) {
      clearTimeout(timer);
      return { ok: false, why: classifyModelError(err, ctl.signal.aborted),
               ms: Date.now() - t0, err };
    }
  };

  // 1 — the main pipeline. Always first, always the user's own key.
  const m1 = await attemptMain();
  if (m1.ok) return { ok: true, text: m1.text, tier: 1, mainAttempt: 1, ms: m1.ms, tried };
  tried.push({ attempt: 'main-1', why: m1.why });
  trace?.info?.('Main pipeline',
    `${SHORT_WHY[m1.why] || 'failed'} (${m1.ms}ms) — trying the fallback box…`);

  // 2 — the fallback container. Tier-1 entries are ignored (the main
  // pipeline already ran them); unusable chains skip without a sound… no,
  // WITH a trace note: silence is how "it did nothing" bug reports start.
  const fb = (chain || []).filter((t) => t && t.tier !== 1 && !t.skip);
  let boxMsg = '';
  if (hasUsableTier(fb)) {
    const r = await runChain(fb, { call, validate, timeoutMs, trace, label, onPenalty, sleepFn });
    tried.push(...(r.tried || []));
    if (r.ok) return { ...r, mainMs: m1.ms, ms: Date.now() - t00 };
    boxMsg = r.message || '';
  } else {
    trace?.info?.('Failover', 'no other keyed backend and no local model — skipping the box.');
  }

  // 3 — the main pipeline again. The final word belongs to the user's key.
  const m2 = await attemptMain();
  if (m2.ok) {
    trace?.info?.('Main pipeline', `final retry ran the turn (${m2.ms}ms).`);
    return { ok: true, text: m2.text, tier: 1, mainAttempt: 2,
             ms: m2.ms, mainMs: m1.ms, tried };
  }
  tried.push({ attempt: 'main-2', why: m2.why });
  const tail = (e) => String(e?.message || e || '').split('\n')[0].slice(0, 140);
  return { ok: false, tried, ms: Date.now() - t00,
    message: `Main pipeline failed (${SHORT_WHY[m1.why] || m1.why}, ${m1.ms}ms`
      + `${m1.err ? `: ${tail(m1.err)}` : ''}).`
      + (boxMsg ? ` Fallback box: ${boxMsg}` : ' No fallback backend available (no other keys, no local model).')
      + ` Final retry on your key (${SHORT_WHY[m2.why] || m2.why}, ${m2.ms}ms`
      + `${m2.err ? `: ${tail(m2.err)}` : ''}).` };
}

export default { TIER_TIMEOUT_MS, OVERLOAD_PENALTY_MS, OVERLOAD_RX, OR_TEXT_MODEL,
                 classifyModelError, buildChain, applyPenalty, readPenalties,
                 recordPenalty, runChain, hasUsableTier, runWithMainFallback };
