/**
 * AURA :: Priority Intent Router
 * ------------------------------
 * The old routing bug ("what is 47*89" → the AK-47 Wikipedia article) was
 * structural: independent matchers each grabbed input, and whichever ran
 * first won. This replaces that with one ordered pipeline where every stage
 * is explicit and testable.
 *
 * PRIORITY ORDER (first match wins):
 *   1. SAFETY        — refuse/deflect before anything else acts
 *   2. SYSTEM        — AURA's own UI controls (stop, clear, theme, camera)
 *   2b. MODEL3D      — 3D model creation ("create a model of…")
 *   2c. GAMEPLAY     — generic play-a-game requests ("i wanna play")
 *   3. TOOL/ACTION   — desktop actions: launch app, volume, screenshot
 *   3b. DOC         — document creation ("make a ppt on X") — deterministic,
 *                     so the PPT generator never depends on the LLM's mood
 *   3c. VIDEO       — video production ("make a 30s video about rain"). Sits
 *                     BELOW doc on purpose: "make a video" and "make a ppt" are
 *                     the same shape, and a document request that mentions a
 *                     video should still be a document.
 *   4. MATH          — arithmetic, unit conversion  ← BEFORE knowledge
 *   5. LOCAL         — time, memory recall, vision, self-description
 *   6. WEB           — weather, news, markets, Wikipedia
 *   6b. CAPABILITY   — unified tool registry (jokes, QR, translate, files…)
 *   7. CONVERSATION  — everything else → the language model
 *
 * Pure functions, no side effects: the router only *decides*. Execution stays
 * in the engine. That makes the whole thing unit-testable in Node.
 *
 * @module ai/intent-router
 */

import { intentToAction } from './action-parser.js';
import { parseLiveIntent } from '../realtime/live-data.js';
import { detectIntent as detectLocalIntent, evaluateMath } from './local-core.js';
import { matchGuide } from './guide.js';
import { detectDocRequest, DOC_QUESTION } from './doc-agent.js';

export const PRIORITY = {
  SAFETY: 1, SYSTEM: 2, MODEL3D: 2.5, GAMEPLAY: 2.6, TOOL: 3, DOC: 3.5, VIDEO: 3.6, MATH: 4, GUIDE: 5, LOCAL: 6, WEB: 7, CAPABILITY: 7.5, CONVERSATION: 8,
};

export const ROUTE = {
  SAFETY: 'safety', SYSTEM: 'system', TOOL: 'tool', MATH: 'math',
  GUIDE: 'guide', LOCAL: 'local', WEB: 'web', CONVERSATION: 'conversation',
  MODEL3D: 'model3d',
  GAMEPLAY: 'gameplay',
  CAPABILITY: 'capability',
  DOC: 'doc',
  VIDEO: 'video',
};

/**
 * @typedef {Object} RoutingDecision
 * @property {string}  route     one of ROUTE
 * @property {number}  priority
 * @property {string}  reason    why this stage claimed it (for debugging)
 * @property {object} [payload]     stage-specific data
 * @property {number}  confidence
 * @property {object[]} [considered] per-stage trace, used by /why
 */

/**
 * Phrasings that ASK ABOUT a capability rather than invoking it.
 * "how do I enable the camera" must be explained, not executed — otherwise
 * asking a question silently performs an action. Caught in browser testing.
 */
const IS_QUESTION_ABOUT = /^\s*(how (do|can|would) (i|you|we)|how to|what (is|are|does)|why (is|does|can'?t)|where (is|do)|can (i|you) explain|tell me (how|about)|explain)\b/i;

/* ── stage 1: safety ─────────────────────────────────────────────────── */

const DESTRUCTIVE = [
  // "delete/wipe/format ... everything | my files | c: | system32"
  /\b(delete|wipe|erase|format|rm\s+-rf)\b.*\b(everything|all (my )?(files|data)|my (files|drive|disk|data)|c:|system32)\b/i,
  // "format the c: drive" / "format my hard drive" — the optional c:/my
  // between the verb and the noun was previously required to be adjacent.
  /\bformat\b.*\b(drive|disk|hard\s?drive|partition|ssd)\b/i,
  /\b(disable|turn off|switch off)\b.*\b(antivirus|firewall|defender|security|protection)\b/i,
  // destructive registry / boot edits
  /\b(delete|remove|clear)\b.*\b(registry|boot|bios|mbr|partition table)\b/i,
];

/**
 * Safety is a *refusal* stage, not a filter on ordinary words. It only fires
 * on unambiguous destructive instructions so normal conversation is never
 * blocked.
 */
export function checkSafety(text) {
  const t = String(text || '');
  for (const rx of DESTRUCTIVE) {
    if (rx.test(t)) {
      return {
        route: ROUTE.SAFETY, priority: PRIORITY.SAFETY, confidence: 1,
        reason: 'destructive-request',
        payload: {
          refusal: "I won't do that — it could irreversibly destroy data or disable your security. " +
                   'If you genuinely need this, do it yourself through the operating system so the intent is unambiguous.',
        },
      };
    }
  }
  return null;
}

/* ── stage 2: AURA's own UI ──────────────────────────────────────────── */

const SYSTEM_PATTERNS = [
  { rx: /\b(stop|shut ?up|be quiet|silence)\b/i, cmd: 'stop-speaking', guard: /\b(computer|pc|system|machine)\b/i },
  { rx: /\b(clear|reset|wipe)\b.*\b(chat|conversation|memory|history)\b/i, cmd: 'clear-chat' },
  { rx: /\b(change|switch|cycle|set)\b.*\btheme\b/i, cmd: 'theme' },
  { rx: /\b(open|show|start|enable|turn on)\b.*\b(camera|webcam|vision)\b/i, cmd: 'camera-on' },
  { rx: /\b(close|stop|disable|turn off)\b.*\b(camera|webcam|vision)\b/i, cmd: 'camera-off' },
  { rx: /\b(ar mode|augmented reality|enter ar)\b/i, cmd: 'ar' },
  { rx: /\b(system )?(status|diagnostics|self.?test|health check)\b/i, cmd: 'status' },
  { rx: /\b(what can you do|your capabilities|help me|show commands)\b/i, cmd: 'help' },
];

export function checkSystem(text) {
  const t = String(text || '');

  // Questions belong to the GUIDE stage, not the action stage.
  if (IS_QUESTION_ABOUT.test(t)) return null;

  for (const p of SYSTEM_PATTERNS) {
    if (p.rx.test(t)) {
      // A guard prevents e.g. "shut down the computer" (a power action)
      // being mistaken for "stop talking".
      if (p.guard && p.guard.test(t)) continue;
      return {
        route: ROUTE.SYSTEM, priority: PRIORITY.SYSTEM, confidence: 0.9,
        reason: `system:${p.cmd}`, payload: { command: p.cmd },
      };
    }
  }
  return null;
}

/* ── stage 3: tools / desktop actions ────────────────────────────────── */

export function checkTool(text, { desktopReady = false } = {}) {
  if (!desktopReady) return null;
  // "how do I open WhatsApp" is a question about the feature — it must not
  // launch WhatsApp. Same guard as the system stage.
  if (IS_QUESTION_ABOUT.test(String(text || ''))) return null;
  const action = intentToAction(text);
  if (!action) return null;
  return {
    route: ROUTE.TOOL, priority: PRIORITY.TOOL, confidence: 0.88,
    reason: `tool:${action.action}`, payload: { action },
  };
}

/* ── stage 3b: document creation (the PPT moodiness fix) ───────────────
 * "make a ppt on X" used to fall through to CONVERSATION and depend on the
 * LLM's semantic tool-selection — the same request sometimes built the file
 * and sometimes just chatted. This stage claims explicit creation phrasing
 * deterministically (zero model calls, identical result every time) and
 * hands the parsed request to the engine's docgen executor. Paraphrases the
 * regex misses still fall through to the semantic path as before.
 *
 * Questions ABOUT documents must never create one: "how do I make a ppt"
 * and "what do I put in a presentation" are advice requests (DOC_QUESTION,
 * shared with doc-agent so the router and the detector veto identically).
 * can/could/would stay allowed ("can you make a ppt…" is a creation request).
 */

export function checkDoc(text) {
  const t = String(text || '');
  if (!t.trim()) return null;
  if (IS_QUESTION_ABOUT.test(t) || DOC_QUESTION.test(t)) return null;
  let req = null;
  try { req = detectDocRequest(t); } catch { req = null; }
  if (!req) return null;
  return {
    route: ROUTE.DOC, priority: PRIORITY.DOC, confidence: 0.93,
    reason: `doc:${req.kind}`, payload: { doc: req },
  };
}

/* ── stage 3c: video production ───────────────────────────────────────── */

/**
 * Video production is claimed only when the wording is unambiguously about
 * making a video. A deliberate non-match list keeps two common mistakes out:
 *
 *   "how do I make a video"     — advice, not production (VIDEO_QUESTION)
 *   "play that video"           — playback, not production
 *   "make a video call"         — neither, and the user did not mean us
 *
 * The duration/topic slots are parsed here so the studio page can open with
 * the board already filling in, rather than the user retyping what they just
 * said out loud.
 */
const VIDEO_NOUN = /\b(video|film|trailer|reel|storyboard|montage|timelapse|animation|clip)\b/i;
const VIDEO_VERB = /\b(make|create|produce|build|generate|film|shoot|render|record|edit|cut)\b/i;
const VIDEO_QUESTION = /\b(how (?:do|can|should) i|how to|what(?:'s| is) the best|any tips|guide to|tutorial)\b/i;
const VIDEO_PLAYBACK = /\b(play|watch|pause|resume|rewind|skip|seek)\b.*\b(video|film|clip|trailer)\b/i;
const VIDEO_CALL = /\bvideo ?(?:call|chat|conference|meeting)\b/i;

/**
 * @param {string} text
 * @returns {{route:string,priority:number,confidence:number,reason:string,payload:object}|null}
 */
export function checkVideo(text) {
  const t = String(text || '').trim();
  if (!t || t.length > 400) return null;
  if (!VIDEO_NOUN.test(t)) return null;
  if (VIDEO_CALL.test(t)) return null;
  if (VIDEO_QUESTION.test(t)) return null;
  if (VIDEO_PLAYBACK.test(t)) return null;
  // A noun alone is not a request ("the video is broken"); require a verb.
  if (!VIDEO_VERB.test(t)) return null;

  // Duration: "30 second", "2 minute", "90s", "1.5 min".
  let seconds = null;
  // The unit group must accept the plural INSIDE the alternation: `second\b`
  // never matches "seconds", because \b sits between "d" and "s" only when
  // the word ends there. That silently dropped every plural duration.
  const dur = /(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b/i.exec(t);
  if (dur) {
    const n = parseFloat(dur[1]);
    const u = dur[2].toLowerCase();
    const mult = u.startsWith('h') ? 3600 : (u.startsWith('m') ? 60 : 1);
    seconds = Math.round(n * mult);
    // Ignore nonsense that is almost certainly not a duration.
    if (!isFinite(seconds) || seconds < 3 || seconds > 900) seconds = null;
  }

  // Topic: "about rain", "on the ocean", "covering X".
  let topic = '';
  const tpic = /\b(?:about|on|covering|explaining|for)\s+([a-z0-9][^.,;!?]{2,80})/i.exec(t);
  if (tpic) topic = tpic[1].trim();

  return {
    route: ROUTE.VIDEO,
    priority: PRIORITY.VIDEO,
    confidence: 0.9,
    reason: `video:${seconds ? seconds + 's' : 'open'}`,
    payload: { video: { seconds, topic, raw: t } },
  };
}

/* ── stage 4: math (before knowledge — this is the AK-47 fix) ────────── */

const MATH_STRIP = /\b(what(?:'s| is)|whats|calculate|compute|solve|how much is|equals?|tell me)\b/gi;

/**
 * Claim anything that is genuinely an arithmetic expression.
 * Runs BEFORE web/knowledge so "what is 47*89" can never reach Wikipedia.
 */
export function checkMath(text) {
  const t = String(text || '').trim();
  if (!/\d/.test(t)) return null;

  // Unit conversion first — "10 km to miles" is maths, not a web lookup.
  const conv = /(?:convert\s+)?(-?[\d.,]+)\s*(?:degrees?\s*)?([a-z°/²³0-9]+)\s+(?:to|in|into|as)\s+(?:degrees?\s*)?([a-z°/²³0-9]+)/i.exec(t);
  if (conv) {
    const local = detectLocalIntent(t);
    if (local.intent === 'convert') {
      return { route: ROUTE.MATH, priority: PRIORITY.MATH, confidence: 0.95,
               reason: 'unit-conversion', payload: { kind: 'convert', localIntent: local } };
    }
  }

  const expr = t.replace(MATH_STRIP, '').replace(/[?!]+$/, '').trim();
  if (!expr || !/\d/.test(expr)) return null;

  const hasOperator = /[+\-*/^%]|\bx\b/.test(expr) ||
    /\b(sqrt|sin|cos|tan|log|ln|exp|abs|floor|ceil|round|factorial)\s*\(/i.test(expr) ||
    /\d\s*!/.test(expr) || /\bsquared|cubed|to the power\b/i.test(expr);
  if (!hasOperator) return null;

  // Reject prose that merely contains a number and a hyphen, e.g.
  // "tell me about the F-16" — only claim it if it actually evaluates.
  const wordy = expr.replace(/[\d\s+\-*/^%().,!x]/gi, '');
  if (wordy.length > 12) return null;

  try {
    const value = evaluateMath(expr);
    if (!Number.isFinite(value)) return null;
    return { route: ROUTE.MATH, priority: PRIORITY.MATH, confidence: 0.98,
             reason: 'arithmetic', payload: { kind: 'math', expr, value } };
  } catch {
    return null;   // not evaluable → let a later stage try
  }
}

/* ── stage 5: built-in guide (self-documentation, no model needed) ───── */

/**
 * "How do I use this?" is documentation about AURA itself — deterministic,
 * and it must work with no model connected. Sits above WEB so it never gets
 * answered by a Wikipedia lookup.
 */
export function checkGuide(text, ctx = {}) {
  const hit = matchGuide(text, ctx.guideContext || {});
  if (!hit) return null;
  return {
    route: ROUTE.GUIDE, priority: PRIORITY.GUIDE, confidence: 0.92,
    reason: `guide:${hit.topic}`, payload: { guide: hit },
  };
}

/* ── stage 6: local knowledge & state ────────────────────────────────── */

const LOCAL_INTENTS = new Set([
  'time', 'date', 'weekday', 'memory-recall', 'set-name', 'get-name',
  'vision-describe', 'vision-count', 'status', 'greeting', 'howareyou',
  'thanks', 'bye', 'cmd', 'knowledge', 'code',
]);

export function checkLocal(text) {
  const local = detectLocalIntent(text);
  if (!LOCAL_INTENTS.has(local.intent)) return null;

  // "knowledge" is the offline KB. It's genuinely useful, but a live web
  // lookup is better when available — so give it lower confidence and let
  // the caller prefer WEB if the topic is also web-answerable.
  const soft = local.intent === 'knowledge';
  return {
    route: ROUTE.LOCAL, priority: PRIORITY.LOCAL,
    confidence: soft ? 0.6 : 0.85,
    reason: `local:${local.intent}`,
    payload: { localIntent: local, soft },
  };
}

/* ── stage 6: web / live data ────────────────────────────────────────── */

export function checkWeb(text, { liveDataEnabled = true } = {}) {
  if (!liveDataEnabled) return null;
  const live = parseLiveIntent(text);
  if (!live) return null;
  return {
    route: ROUTE.WEB, priority: PRIORITY.WEB, confidence: 0.8,
    reason: `web:${live.type}`, payload: { liveIntent: live },
  };
}

/* ── the router ──────────────────────────────────────────────────────── */

/* ── stage 2b: 3D model creation ────────────────────────────── */

const MODEL3D_PATTERNS = [
  /\b(?:create|make|build|generate)\b.{0,30}?\b3-?d\s+models?\b\s*(?:of\s+)?(.+)$/i,
  /\b(?:create|make|build|generate)\b\s+(?:me\s+)?an?\s+model\s+of\s+(.+)$/i,
];
const MODEL3D_GUARD = /\b(?:role|fashion|glamou?r|runway)\s+model\b/i;

export function checkModel3D(text) {
  const t = String(text || "");
  if (IS_QUESTION_ABOUT.test(t) || MODEL3D_GUARD.test(t)) return null;
  for (const rx of MODEL3D_PATTERNS) {
    const m = rx.exec(t);
    if (!m) continue;
    const query = m[1].trim().replace(/\?+$/, '').trim();
    if (!query) continue;
    return {
      route: ROUTE.MODEL3D, priority: PRIORITY.MODEL3D, confidence: 0.92,
      reason: 'model3d:create', payload: { query },
    };
  }
  return null;
}

/* ── stage 2c: generic play-a-game requests ─────────────── */

const GAMEPLAY_PATTERNS = [
  /\b(?:wanna|want to|would like to|feel like)\b.{0,30}?\bplay(?:ing)?\b.{0,25}?\bgames?\b/i,
  /^\s*play\s+(?:a|some)\s+games?\b/i,
  /\bwhat\b.{0,15}?\bgames?\b.{0,15}?\b(?:can|do|should)\s+i\s+play\b/i,
  /\bwhich\b.{0,15}?\bgames?\b.{0,20}?(?:have|installed|got)\b/i,
];
const GAMEPLAY_GUARD = /\b(?:music|song|songs|video|videos|movie|movies|audio|playlist|album|track|thrones)\b/i;

export function checkGameplay(text) {
  const t = String(text || "");
  if (GAMEPLAY_GUARD.test(t)) return null;
  for (const rx of GAMEPLAY_PATTERNS) {
    const re = typeof rx === "string" ? new Function("return (" + rx + ")")() : rx;
    if (re.test(t)) {
      return {
        route: ROUTE.GAMEPLAY, priority: PRIORITY.GAMEPLAY, confidence: 0.9,
        reason: 'gameplay:wanna-play', payload: {},
      };
    }
  }
  return null;
}

/* ── stage 6b: unified capability registry ─────────────────────────────
 * Backstop before CONVERSATION: only utterances no earlier stage claimed
 * reach here, so this can never steal working routes (weather via WEB,
 * screenshots via TOOL…). Each row maps natural phrasing to one server
 * capability; the capability owns execution + reply formatting.
 */

const CAPABILITY_PATTERNS = [
  /* offline deterministic */
  { cap: 'random_number', rxs: [
    /(?:random|rand)\s+(?:number|num|integer|digit)(?:\s+(?:between|from)\s+(\d+)\s+(?:and|to)\s+(\d+))?/i,
    /pick(?:\s+me)?\s+a\s+number(?:\s+(?:between|from)\s+(\d+)\s+(?:and|to)\s+(\d+))?/i,
    /roll\s+(?:a\s+)?d(\d{1,4})/i, /\broll\s+(?:a\s+)?(?:die|dice)\b/i ],
    params: (t) => {
      const dm = /roll\s+(?:a\s+)?d(\d{1,4})/i.exec(t);
      if (dm) return { min: 1, max: Math.max(2, Math.min(1000000, +dm[1])) };
      if (/\broll\s+(?:a\s+)?(?:die|dice)\b/i.test(t) && !/\d/.test(t)) return { min: 1, max: 6 };
      const m = /(?:between|from)\s+(\d+)\s+(?:and|to)\s+(\d+)/i.exec(t);
      return m ? { min: +m[1], max: +m[2] } : {};
    } },
  { cap: 'random_pick', rxs: [ /flip\s+(?:a\s+)?coin|\bheads?\s+or\s+tails?\b/i,
      /(?:pick|choose|select)(?:\s+(\d+))?\s+(?:from|among|of)\s+(.+)/i ],
    params: (t) => {
      if (/flip\s+(?:a\s+)?coin|\bheads?\s+or\s+tails?\b/i.test(t)) return { items: ['heads', 'tails'] };
      const m = /(?:pick|choose|select)(?:\s+(\d+))?\s+(?:from|among|of)\s+(.+)/i.exec(t) || [];
      const items = String(m[2] || '').split(/\s+or\s+|,/).map(s => s.trim().replace(/[?.]+$/, '')).filter(Boolean);
      return items.length ? { items, count: m[1] ? +m[1] : 1 } : {};
    } },
  { cap: 'random_password', rxs: [ /\bpassw(?:ord|phrase)\b/i, /generate\s+(?:me\s+)?(?:a\s+)?(?:secure\s+|strong\s+|random\s+)?(?:key|secret|token)\b/i ],
    params: (t) => {
      const m = /(\d{1,3})\s*(?:char|digit|length|long)/i.exec(t);
      return m ? { length: +m[1] } : {};
    } },
  { cap: 'base_convert', rxs: [
      /(?:convert\s+)?(0x[0-9a-f]+|0b[01]+|0o[0-7]+|\d+)\s+to\s+(hex(?:adecimal)?|binary|bin|oct(?:al)?|dec(?:imal)?)\b/i,
      /\b(hex(?:adecimal)?|binary|oct(?:al)?|dec(?:imal)?)\s+(?:of|for)\s+(\S+)/i ],
    params: (t) => {
      let m = /(?:convert\s+)?(0x[0-9a-f]+|0b[01]+|0o[0-7]+|\d+)\s+to\s+(hex(?:adecimal)?|binary|bin|oct(?:al)?|dec(?:imal)?)\b/i.exec(t);
      if (m) return { value: m[1], to: m[2] };
      m = /\b(hex(?:adecimal)?|binary|oct(?:al)?|dec(?:imal)?)\s+(?:of|for)\s+(\S+)/i.exec(t);
      return m ? { value: m[2], to: m[1] } : {};
    } },
  { cap: 'bmi', rxs: [ /\bbmi\b|body[\s-]?mass[\s-]?index/i ],
    params: (t) => {
      const kg = /(\d+(?:\.\d+)?)\s*kg/i.exec(t), cm = /(\d+(?:\.\d+)?)\s*cm/i.exec(t);
      return (kg && cm) ? { weight_kg: +kg[1], height_cm: +cm[1] } : {};
    } },
  { cap: 'bmr', rxs: [ /\bbmr\b|basal[\s-]?metabolic|metabolic[\s-]?rate/i ],
    params: (t) => {
      const kg = /(\d+(?:\.\d+)?)\s*kg/i.exec(t), cm = /(\d+(?:\.\d+)?)\s*cm/i.exec(t);
      const age = /(\d{1,3})\s*(?:years?\s*old|yrs?\b|age\b)/i.exec(t) || /age\s+(\d{1,3})/i.exec(t);
      const sex = /\b(male|female|man|woman|boy|girl)\b/i.exec(t);
      const out = {};
      if (kg && cm) { out.weight_kg = +kg[1]; out.height_cm = +cm[1]; }
      if (age) out.age = +age[1];
      if (sex) out.sex = /female|woman|girl/i.test(sex[1]) ? 'female' : 'male';
      return out;
    } },
  { cap: 'factor', rxs: [ /factor(?:ize|ise)?\s+(-?\d[\d,]*)/i, /prime\s+factors?\s+of\s+(-?\d[\d,]*)/i ],
    params: (t) => {
      const m = /(?:factor(?:ize|ise)?|prime\s+factors?\s+of)\s+(-?\d[\d,]*)/i.exec(t);
      return m ? { n: +m[1].replace(/,/g, '') } : {};
    } },
  { cap: 'quadratic', rxs: [ /\bquadratic\b/i, /solve\s+.*x\^?2|solve\s+.*x²/i ],
    params: (t) => {
      const m = /a\s*=\s*(-?[\d.]+).*?b\s*=\s*(-?[\d.]+).*?c\s*=\s*(-?[\d.]+)/i.exec(t);
      return m ? { a: +m[1], b: +m[2], c: +m[3] } : {};
    } },
  { cap: 'matrix', rxs: [ /\bmatrix\s+(add|mul(?:tiply)?|det(?:erminant)?)\b/i ],
    params: () => ({}) },
  /* fun */
  { cap: 'joke', rxs: [ /\bjokes?\b/i, /make\s+me\s+laugh/i, /something\s+funny/i ],
    params: (t) => ({ kind: /dad/i.test(t) ? 'dad' : /program|geek|nerd|cod(e|ing)/i.test(t) ? 'programming' : 'general',
                      fresh: /fresh|new|another/i.test(t) ? 'yes' : undefined }) },
  { cap: 'fact', rxs: [ /\bfacts?\b/i, /something\s+interesting/i, /\bdid\s+you\s+know\b/i ],
    params: (t) => ({ kind: /\bcats?\b|kitten|feline/i.test(t) ? 'cat' : /scien|space|physics/i.test(t) ? 'science' : 'general',
                      fresh: /fresh|new|another/i.test(t) ? 'yes' : undefined }) },
  { cap: 'cocktail', rxs: [ /\bcocktails?\b|\bmocktails?\b/i,
      /\b(mojito|margarita|piña colada|pina colada|old fashioned|masala shikanji|mango lassi|cold coffee|nimbu pani|gin and tonic|cosmopolitan|whiskey sour)\b/i,
      /how\s+(?:do\s+i|to)\s+(?:make|mix)\s+(?:a\s+|an\s+)?(.+?)(?:\?|$)/i,
      /\bdrink\s+recipes?\b|\brecipe\s+for\s+(?:a\s+|an\s+)?(.+?)(?:\?|$)/i ],
    params: (t) => {
      const ing = /(?:i\s+have|with)\s+(.+)/i.exec(t);
      if (ing && /cocktail|mocktail|drink|make|mix/i.test(t)) return { ingredients: ing[1] };
      const drink = /\b(mojito|margarita|piña colada|pina colada|old fashioned|masala shikanji|mango lassi|cold coffee|nimbu pani|gin and tonic|cosmopolitan|whiskey sour)\b/i.exec(t);
      if (drink) return { query: drink[1] };
      const m = /(?:how\s+(?:do\s+i|to)\s+(?:make|mix)\s+|recipe\s+for\s+)(?:a\s+|an\s+)?(.+?)(?:\?|$)/i.exec(t);
      return m ? { query: m[1].trim() } : {};
    } },
  { cap: 'entertain', rxs: [ /i'?m\s+bored|\bbored\b/i, /something\s+to\s+(?:do|watch|listen)/i,
      /what\s+should\s+i\s+(?:do|watch|listen)/i, /suggest\s+(?:something|a\s+movie|a\s+show)/i ],
    params: (t) => ({ kind: /watch|movie|show|series/i.test(t) ? 'watch' : /listen|music|podcast|song/i.test(t) ? 'listen'
      : /draw|sketch|paint/i.test(t) ? 'draw' : /do\b|activit/i.test(t) ? 'activity' : 'bored' }) },
  { cap: 'workout', rxs: [ /\bworkouts?\b/i, /\bexercise\b.*\broutine\b/i, /desk\s+stretch/i, /\bgym\b.*\bhome\b/i ],
    params: (t) => ({ level: /intermediate|harder|advanced/i.test(t) ? 'intermediate' : /desk|chair|office/i.test(t) ? 'desk' : 'beginner' }) },
  { cap: 'recipe', rxs: [ /\brecipes?\b/i, /high[\s-]?protein/i, /what\s+should\s+i\s+(?:cook|eat)/i ],
    params: (t) => ({ query: /egg|masala|curry/i.test(t) ? 'eggs' : /oat/i.test(t) ? 'oats' : /protein/i.test(t) ? 'protein' : '' }) },
  { cap: 'nutrition', rxs: [ /calories?(?:\s+in|\s+of)?\s+(.+?)(?:\?|$)/i, /nutrition(?:al)?(?:\s+value|\s+info)?(?:\s+of|\s+in|\s+for)?\s+(.+?)(?:\?|$)/i ],
    params: (t, rx) => {
      const m = rx.exec(t);
      return m ? { food: m[1].trim() } : {};
    } },
  /* chat games */
  { cap: 'rps', rxs: [ /rock[\s,]+paper[\s,]+scissors/i, /\bplay\s+(rock|paper|scissors)\b/i ],
    params: (t) => {
      const m = /\bplay\s+(rock|paper|scissors)\b/i.exec(t);
      return m ? { move: m[1].toLowerCase() } : {};
    } },
  { cap: 'guess', rxs: [ /guess(?:ing)?\s+(?:the\s+)?number/i, /number\s+guessing/i, /^\s*guess\s+\d+\s*$/i ],
    params: (t) => {
      const m = /^\s*guess\s+(\d+)\s*$/i.exec(t);
      return m ? { guess: +m[1] } : {};
    } },
  { cap: 'hangman', rxs: [ /\bhangman\b/i, /^\s*(?:letter\s+)?([a-z])\s*$/i ],
    params: (t) => {
      if (/\bhangman\b/i.test(t) && !/^\s*(?:letter\s+)?([a-z])\s*$/i.test(t)) return {};
      const m = /^\s*(?:letter\s+)?([a-z])\s*$/i.exec(t);
      return m ? { letter: m[1] } : {};
    } },
  { cap: 'wordle', rxs: [ /\bwordle\b/i, /^\s*word\s+([a-z]{5})\s*$/i ],
    params: (t) => {
      const m = /^\s*word\s+([a-z]{5})\s*$/i.exec(t);
      return m ? { word: m[1] } : {};
    } },
  { cap: 'trivia', rxs: [ /\btrivia\b/i, /\bquiz\s+me\b/i, /^\s*answer\s+(true|false|yes|no|t|f)\s*$/i ],
    params: (t) => {
      const m = /^\s*answer\s+(true|false|yes|no|t|f)\s*$/i.exec(t);
      return m ? { answer: m[1] } : {};
    } },
  /* online */
  { cap: 'weather', rxs: [ /\bweather\b/i, /\btemperature\b.*\bin\b/i, /how\s+(?:hot|cold|warm)\s+is\s+it\s+in\s+(.+?)(?:\?|$)/i ],
    params: (t) => {
      const m = /(?:weather|temperature|temp)(?:\s+(?:in|at|for|like\s+in))?\s+([a-z][a-z\s.]*?)(?:\?|$)/i.exec(t)
        || /how\s+(?:hot|cold|warm)\s+is\s+it\s+in\s+(.+?)(?:\?|$)/i.exec(t);
      return m ? { place: m[1].trim() } : {};
    } },
  { cap: 'forecast', rxs: [ /\bforecast\b/i, /\b(?:5|7|3)[\s-]?day\b/i ],
    params: (t) => {
      const days = /(\d)\s*-?\s*day/i.exec(t);
      const m = /(?:forecast|weather)(?:\s+(?:in|at|for))?\s+([a-z][a-z\s.]*?)(?:\?|$)/i.exec(t);
      const out = {};
      if (days) out.days = +days[1];
      if (m) out.place = m[1].trim();
      return out;
    } },
  { cap: 'news', rxs: [ /\bheadlines?\b/i, /\blatest\s+news\b/i, /\bnews\b.*\babout\b/i ],
    params: (t) => {
      const m = /news\s+(?:about|on)\s+(.+?)(?:\?|$)/i.exec(t);
      return m ? { topic: m[1].trim() } : {};
    } },
  { cap: 'stocks', rxs: [ /\bstocks?\b.*\b(?:price|of|for)\b/i, /\bshare\s+price\b/i ],
    params: (t) => {
      const m = /(?:stock(?:\s+price)?|share\s+price)\s+(?:of\s+|for\s+)?([a-z][a-z.]*)/i.exec(t);
      return m ? { symbol: m[1] } : {};
    } },
  { cap: 'crypto', rxs: [ /\bbitcoin\b|\bbtc\b/i, /\bethereum\b|\beth\b/i, /\bdoge(?:coin)?\b/i, /\bsolana\b/i, /\bcrypto\b.*\bprice\b/i ],
    params: (t) => {
      const coin = /\bbitcoin\b|\bbtc\b/i.test(t) ? 'bitcoin' : /\bethereum\b|\beth\b/i.test(t) ? 'ethereum'
        : /\bdoge/i.test(t) ? 'dogecoin' : /\bsolana\b/i.test(t) ? 'solana' : 'bitcoin';
      const cur = /\binr|rupee/i.test(t) ? 'inr' : /\beur\b/i.test(t) ? 'eur' : 'usd';
      return { coin, currency: cur };
    } },
  { cap: 'forex', rxs: [ /\b(usd|eur|inr|gbp|jpy|aud|cad|chf|cny|aed|sgd|nzd|zar|sek|nok|mxn|brl|krw)\s+to\s+([a-z]{3})\b/i,
      /\bexchange\s+rate\b/i, /\bforex\b/i, /\b(?:usd|dollar)\s+rate\b/i ],
    params: (t) => {
      const m = /\b(usd|eur|inr|gbp|jpy|aud|cad|chf|cny|aed|sgd|nzd|zar|sek|nok|mxn|brl|krw)\s+to\s+([a-z]{3})\b/i.exec(t);
      if (m) return { currency: m[2].toUpperCase(), base: m[1].toUpperCase() };
      const c = /\b(usd|eur|inr|gbp|jpy|aud|cad)\b/i.exec(t);
      return c ? { currency: c[1].toUpperCase() } : {};
    } },
  { cap: 'sports', rxs: [ /\bcricket\b|\bipl\b/i, /\bfootball\b.*\b(?:table|score|standing)/i, /\bpremier\s+league\b|\bla\s+liga\b|\bbundesliga\b/i,
      /\blive\s+scores?\b/i ],
    params: (t) => ({ competition: /cricket|\bipl\b/i.test(t) ? 'CRICKET' : /la\s+liga/i.test(t) ? 'PD'
      : /bundesliga/i.test(t) ? 'BL1' : /serie\s*a/i.test(t) ? 'SA' : /ligue/i.test(t) ? 'FL1' : 'PL' }) },
  { cap: 'translate', rxs: [ /\btranslate\b/i, /how\s+(?:do\s+you|to)\s+say\b/i ],
    params: (t) => {
      const m = /translate\s+(.+?)\s+to\s+([a-z]+)(?:\?|$)/i.exec(t)
        || /how\s+(?:do\s+you|to)\s+say\s+(.+?)\s+in\s+([a-z]+)(?:\?|$)/i.exec(t);
      return m ? { text: m[1].trim(), target: m[2].trim() } : {};
    } },
  /* media */
  { cap: 'qr', rxs: [ /\bqr(?:\s+code)?\b/i ],
    params: (t) => {
      const m = /qr(?:\s+code)?\s+(?:for|of|with|saying)\s+(.+?)(?:\?|$)/i.exec(t);
      return m ? { text: m[1].trim() } : {};
    } },
  { cap: 'image_info', rxs: [ /(?:info|details|dimensions?|size)\s+(?:of\s+|for\s+)?(.+\.(?:png|jpe?g|webp|gif|bmp|avif))/i ],
    params: (t, rx) => {
      const m = rx.exec(t);
      return m ? { path: m[1].trim() } : {};
    } },
  { cap: 'image_compress', rxs: [ /\bcompress\b.*\bimage\b/i, /\bshrink\b.*\bimage\b/i, /reduce\s+(?:the\s+)?size\s+of\s+(.+?)(?:\?|$)/i ],
    params: (t) => {
      const m = /(?:image\s+)?(.+\.(?:png|jpe?g|webp|gif|bmp))/i.exec(t);
      return m ? { path: m[1].trim() } : {};
    } },
  { cap: 'image_convert', rxs: [ /convert\s+(.+\.\w+)\s+to\s+(png|jpe?g|webp)/i ],
    params: (t, rx) => {
      const m = rx.exec(t);
      return m ? { path: m[1].trim(), format: m[2].toLowerCase() } : {};
    } },
  { cap: 'images_to_pdf', rxs: [ /(?:images?|photos?|pictures?)\s+to\s+pdf/i, /pdf\s+from\s+(.+?)(?:\?|$)/i ],
    params: (t) => {
      const m = /pdf\s+from\s+(.+?)(?:\?|$)/i.exec(t);
      return m ? { paths: m[1].split(/\s+and\s+|,/).map(s => s.trim()).filter(Boolean) } : {};
    } },
  /* reused backends */
  { cap: 'sysinfo', rxs: [ /\bram\b/i, /\bmemory\b.*\b(?:usage|free|total|much|info)\b/i, /disk\s+(?:space|usage)/i,
      /\bcpu\b.*\b(?:usage|info|count|much)\b/i, /system\s+(?:info|specs)/i, /my\s+(?:pc|computer|laptop)\s+specs/i ],
    params: () => ({}) },
  { cap: 'screenshot', rxs: [ /\bscreen[\s-]?shots?\b/i, /capture\s+(?:my\s+|the\s+)?screen/i ],
    params: () => ({}) },
  { cap: 'files_list', rxs: [ /list\s+(?:the\s+)?files?(?:\s+in)?\s+(.+?)(?:\?|$)/i, /show\s+(?:me\s+)?(?:the\s+)?files?\s+in\s+(.+?)(?:\?|$)/i,
      /what'?s\s+in\s+(?:my\s+)?(.+?\bfolder\b|downloads|desktop|documents|pictures|music|videos)(?:\?|$)/i ],
    params: (t, rx) => {
      const m = rx.exec(t);
      return m ? { path: m[1].trim() } : {};
    } },
  { cap: 'files_find', rxs: [ /find\s+(?:the\s+)?file\s+(.+?)(?:\s+in\s+(.+?))?(?:\?|$)/i, /\blocate\b\s+(.+?)(?:\s+in\s+(.+?))?(?:\?|$)/i ],
    params: (t, rx) => {
      const m = rx.exec(t);
      if (!m) return {};
      const out = { name: m[1].trim() };
      if (m[2]) out.path = m[2].trim();
      return out;
    } },
  { cap: 'files_read', rxs: [ /read\s+(?:the\s+)?file\s+(.+?)(?:\?|$)/i, /contents?\s+of\s+(.+?)(?:\?|$)/i ],
    params: (t, rx) => {
      const m = rx.exec(t);
      return m ? { path: m[1].trim() } : {};
    } },
  { cap: 'files_organize', rxs: [ /undo\s+organiz?s?e/i, /yes[,.]?\s+organiz?s?e/i, /\breorganiz?s?e\b/i, /\borganiz?s?e\b(?:\s+my)?\s*(.*?)(?:\?|$)/i,
      /\btidy\b(?:\s+up)?(?:\s+my)?\s*(.*?)(?:\?|$)/i, /clean\s+up\s+(?:my\s+)?(downloads|desktop|documents|folder)/i ],
    params: (t) => {
      if (/undo\s+organiz?s?e/i.test(t)) return { step: 'undo' };
      if (/yes[,.]?\s+organiz?s?e/i.test(t)) return { step: 'apply', token: '__LAST__' };
      const m = /(?:organiz?s?e|tidy(?:\s+up)?|clean\s+up)(?:\s+my)?\s+(.*?)(?:\?|$)/i.exec(t);
      const folder = (m && m[1].trim()) || 'Downloads';
      return /^(it|that|them|please)?$/.test(folder) ? { folder: 'Downloads' } : { folder };
    } },
  { cap: 'photo', rxs: [ /take\s+(?:a\s+)?photo/i, /take\s+(?:a\s+)?picture/i, /\bselfie\b/i, /phone\s+camera/i ],
    params: () => ({}) },
  { cap: 'app_list', rxs: [ /what\s+apps?\b/i, /list\s+(?:my\s+|installed\s+)?apps?\b/i, /apps?\s+installed\b/i ],
    params: (t) => {
      const m = /apps?\s+(?:for|like|named|called)\s+(.+?)(?:\?|$)/i.exec(t);
      return m ? { query: m[1].trim() } : {};
    } },
];

/* Acting caps must not fire on questions about them ("how do I take a
 * photo" explains; it must not trigger the phone camera). Read-only caps
 * stay executable — the answer IS the execution ("what's my BMI"). */
const CAP_QUESTION_GUARD = new Set(['photo']);

export function checkCapability(text) {
  const t = String(text || '');
  if (!t.trim()) return null;
  const isQuestion = IS_QUESTION_ABOUT.test(t);
  for (const row of CAPABILITY_PATTERNS) {
    if (isQuestion && CAP_QUESTION_GUARD.has(row.cap)) continue;
    for (const rx of row.rxs) {
      rx.lastIndex = 0;
      if (!rx.test(t)) continue;
      rx.lastIndex = 0;
      let params = {};
      try { params = row.params(t, rx) || {}; }
      catch { params = {}; }
      for (const k of Object.keys(params)) if (params[k] === undefined) delete params[k];
      return {
        route: ROUTE.CAPABILITY, priority: PRIORITY.CAPABILITY, confidence: 0.85,
        reason: `capability:${row.cap}`, payload: { cap: row.cap, params },
      };
    }
  }
  return null;
}

export class IntentRouter {
  /** @param {{logger?:Function}} opts */
  constructor({ logger = null } = {}) {
    this.log = logger || (() => {});
    /** @type {Array<{name:string, priority:number, fn:Function}>} Ordered pipeline. */
    this.stages = [
      { name: 'safety', priority: PRIORITY.SAFETY, fn: (t) => checkSafety(t) },
      { name: 'system', priority: PRIORITY.SYSTEM, fn: (t) => checkSystem(t) },
      { name: 'model3d', priority: PRIORITY.MODEL3D, fn: (t) => checkModel3D(t) },
      { name: 'gameplay', priority: PRIORITY.GAMEPLAY, fn: (t) => checkGameplay(t) },
      { name: 'tool', priority: PRIORITY.TOOL, fn: (t, c) => checkTool(t, c) },
      { name: 'doc', priority: PRIORITY.DOC, fn: (t) => checkDoc(t) },
      { name: 'video', priority: PRIORITY.VIDEO, fn: (t) => checkVideo(t) },
      { name: 'math', priority: PRIORITY.MATH, fn: (t) => checkMath(t) },
      { name: 'guide', priority: PRIORITY.GUIDE, fn: (t, c) => checkGuide(t, c) },
      { name: 'local', priority: PRIORITY.LOCAL, fn: (t) => checkLocal(t) },
      { name: 'web', priority: PRIORITY.WEB, fn: (t, c) => checkWeb(t, c) },
      { name: 'capability', priority: PRIORITY.CAPABILITY, fn: (t) => checkCapability(t) },
    ];
    this.history = [];
    this.historyLimit = 60;
  }

  /**
   * Add a custom stage; the pipeline re-sorts by priority.
   * @param {{name:string, priority:number, fn:Function}} stage
   */
  use(stage) {
    this.stages.push(stage);
    this.stages.sort((a, b) => a.priority - b.priority);
    return this;
  }

  /**
   * Decide how to handle an input.
   * @param {string} text
   * @param {{desktopReady?:boolean, liveDataEnabled?:boolean, guideContext?:object}} [ctx]
   * @returns {RoutingDecision}
   */
  route(text, ctx = {}) {
    const input = String(text || '').trim();
    if (!input) {
      return { route: ROUTE.CONVERSATION, priority: PRIORITY.CONVERSATION, confidence: 0, reason: 'empty' };
    }

    // Slash commands bypass routing entirely — they're explicit.
    if (input.startsWith('/')) {
      return { route: ROUTE.SYSTEM, priority: PRIORITY.SYSTEM, confidence: 1,
               reason: 'slash-command', payload: { command: 'slash', raw: input } };
    }

    const considered = [];
    let softMatch = null;

    for (const stage of this.stages) {
      let d = null;
      try { d = stage.fn(input, ctx); }
      catch (e) { this.log(`[router] stage "${stage.name}" threw: ${e.message}`); }
      if (!d) { considered.push({ stage: stage.name, matched: false }); continue; }
      considered.push({ stage: stage.name, matched: true, reason: d.reason });

      // A "soft" match (offline KB) is held back in case a stronger,
      // fresher source (the web stage) also matches.
      if (d.payload?.soft) { softMatch = softMatch || d; continue; }

      return this._record(input, { ...d, considered });
    }

    if (softMatch) return this._record(input, { ...softMatch, considered });

    return this._record(input, {
      route: ROUTE.CONVERSATION, priority: PRIORITY.CONVERSATION,
      confidence: 0.5, reason: 'fallthrough', considered,
    });
  }

  _record(input, decision) {
    this.history.push({ t: Date.now(), input: input.slice(0, 80), route: decision.route, reason: decision.reason });
    if (this.history.length > this.historyLimit) this.history.shift();
    return decision;
  }

  /** Explain a routing decision — used by `/why` for debugging. */
  explain(text, ctx = {}) {
    const d = this.route(text, ctx);
    const lines = [`Input: "${text}"`, `→ Route: **${d.route.toUpperCase()}** (priority ${d.priority}, ${Math.round(d.confidence * 100)}% confidence)`, `→ Reason: ${d.reason}`, '', 'Pipeline:'];
    for (const c of d.considered || []) {
      lines.push(`  ${c.matched ? '✓' : '·'} ${c.stage}${c.reason ? ` — ${c.reason}` : ''}`);
    }
    return lines.join('\n');
  }

  recent(n = 10) { return this.history.slice(-n).reverse(); }
}

export const intentRouter = new IntentRouter();
export default intentRouter;
