/**
 * AURA :: pure intent keywords (layer 1)
 * --------------------------------------
 * Keyword matchers shared by the voice interpreter (layer 6) and the plugin
 * registry (layer 5). They are pure string functions with no imports, so
 * living in core keeps the dependency direction pointing DOWN: plugins and
 * voice both import core, never each other.
 */

/* ── Game Studio template recognition ("snake" → snake, instantly) ────
 * Pure keyword map over the built-in templates (snake, pong, breakout,
 * flap, memory, tictactoe, mines). /play and /gamegen call this: a KNOWN
 * template builds instantly via game_create (no LLM wait); anything else
 * ("tetris", "a zombie racing game") goes to AI generation. Unknown words
 * MUST return null — never guess a template.
 */
const GAME_TEMPLATE_RX = [
  { id: 'snake', rx: /\bsnakes?\b/i },
  { id: 'pong', rx: /\bpongs?\b/i },
  { id: 'breakout', rx: /\bbreak[\s-]?out\b|\bbricks?\b/i },
  { id: 'flap', rx: /\bflappy\b|\bflap\b|\bbird\b/i },
  { id: 'memory', rx: /\bmemory\b|\bmatch(?:ing|ed)?\s+pairs\b|\bpairs\b/i },
  { id: 'tictactoe', rx: /\btic[\s-]?tac(?:[\s-]?toe)?\b|\bnoughts\b|\bnaughts\b/i },
  { id: 'mines', rx: /\bmines?weeper\b|\bmines\b/i },
];

/**
 * @param {string} text
 * @returns {string|null} template id or null
 */
export function matchGameTemplate(text) {
  const t = String(text || '');
  if (!t.trim()) return null;
  for (const { id, rx } of GAME_TEMPLATE_RX) {
    if (rx.test(t)) return id;
  }
  return null;
}

/**
 * Pull the game idea out of a create/make/build/generate utterance.
 * "create me a snake game" → "snake"; "create a game about racing" →
 * "racing"; "create a game" → "". Pure.
 * @param {string} text lowercased utterance
 * @returns {string} the idea (may be '')
 */
export function extractGameIdea(text) {
  let rest = String(text || '').toLowerCase().replace(/\s+/g, ' ').trim()
    .replace(/^(please\s+)?(can you\s+|could you\s+)?(create|make|build|generate)\s+/, '')
    .replace(/^(me\s+|us\s+|a\s+|an\s+|another\s+|new\s+|my\s+|the\s+)+/, '');
  if (/^games?$/.test(rest)) return '';
  let m = /^(.*\S)\s+games?$/.exec(rest);
  if (m) return m[1].trim();
  m = /^games?\s+(.*\S)$/.exec(rest);
  if (m) return m[1].replace(/^(about|of|like|called|named|where|with)\s+/, '').trim();
  return rest;
}

/* ── OSINT target inference ("investigate X" → class + type) ──────────
 * Pure sorter for voice targets. Single tokens sort by shape (email, IP,
 * URL, domain, else handle); multi-word text is a CLAIM for claim_verify.
 * The server scope gate still rules (refusals, ownership, attestation) —
 * this only picks the bucket; /osint passes the verdict through honestly.
 */
/**
 * @param {string} text
 * @returns {{targetClass:string, targetType:string, target:string} | null}
 */
export function inferOsintTarget(text) {
  const t = String(text || '').trim();
  if (!t) return null;
  if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(t)) {
    return { targetClass: 'self_audit', targetType: 'email', target: t };
  }
  if (/^(?:\d{1,3}\.){3}\d{1,3}$/.test(t)) {
    return { targetClass: 'entity_infra', targetType: 'ip', target: t };
  }
  if (/^https?:\/\//i.test(t)) {
    return { targetClass: 'entity_infra', targetType: 'url', target: t };
  }
  if (/^(?:[a-z0-9-]+\.)+[a-z]{2,}$/i.test(t)) {
    return { targetClass: 'entity_infra', targetType: 'domain', target: t };
  }
  if (/^\S+$/.test(t)) {
    return { targetClass: 'entity_infra', targetType: 'handle', target: t };
  }
  return { targetClass: 'claim_verify', targetType: 'claim_text', target: t };
}
