/**
 * AURA :: boot-once flag
 * ----------------------
 * The cinematic boot screen (checklist + INITIALIZE gate) must appear only
 * on the FIRST visit per tab session. Return visits — back-button, in-app
 * navigation, retyping localhost — skip the theater: modules still
 * initialise (fresh JS context), but there are no staged delays and no gate.
 *
 * Pure functions over injected storage so the decision is unit-testable;
 * main.js passes the real sessionStorage/localStorage, index.html's
 * pre-paint snippet mirrors the same keys inline.
 *
 * @module boot-flag
 */

export const BOOT_FLAG_KEY = 'aura.booted.v1';
export const CONFIG_KEY = 'aura.config.v1';

/** Real storages, or null when unavailable (private mode, blocked cookies). */
export function safeSession() {
  try {
    return typeof sessionStorage === 'undefined' ? null : sessionStorage;
  } catch {
    return null;
  }
}

export function safeLocal() {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage;
  } catch {
    return null;
  }
}

/** Has this tab session already booted once? Never throws. */
export function readBootFlag(storage) {
  try {
    return !!storage && storage.getItem(BOOT_FLAG_KEY) === '1';
  } catch {
    return false;
  }
}

/** Mark this tab session booted. Never throws. */
export function writeBootFlag(storage) {
  try {
    if (storage) storage.setItem(BOOT_FLAG_KEY, '1');
    return true;
  } catch {
    return false;
  }
}

/** Developer Fast Boot toggle, read raw (pre-config-module, for parity). */
export function readDevSkip(storage) {
  try {
    const raw = storage ? storage.getItem(CONFIG_KEY) : null;
    if (!raw) return false;
    return JSON.parse(raw)?.devSkipBoot === true;
  } catch {
    return false;
  }
}

/**
 * Fast path when EITHER is true: return visit, or the dev toggle.
 * @param {{sessionBooted?:boolean, devSkipBoot?:boolean}} opts
 */
export function shouldFastBoot({ sessionBooted = false, devSkipBoot = false } = {}) {
  return !!(sessionBooted || devSkipBoot);
}

/**
 * Pick the messages worth re-rendering into a fresh transcript: the last
 * `limit` user/assistant turns with string content. Anything else (system
 * rows, corrupt entries) is skipped — a reload must never crash on old data.
 * Pure, so the boot path can trust it blind.
 * @param {Array} messages
 * @param {number} [limit]
 * @returns {Array<{role:string, content:string}>}
 */
export function selectHistoryTail(messages, limit = 30) {
  if (!Array.isArray(messages)) return [];
  const n = Math.max(1, Math.min(220, Math.floor(limit) || 30));
  return messages
    .slice(-n)
    .filter(m => m && (m.role === 'user' || m.role === 'assistant')
      && typeof m.content === 'string' && m.content.length > 0);
}

export default { BOOT_FLAG_KEY, CONFIG_KEY, safeSession, safeLocal,
  readBootFlag, writeBootFlag, readDevSkip, shouldFastBoot, selectHistoryTail };
