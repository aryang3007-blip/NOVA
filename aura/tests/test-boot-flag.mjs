/**
 * AURA :: boot-once flag tests (js/boot-flag.js)
 * ==============================================
 * The boot screen + INITIALIZE gate must appear only on the first visit
 * per tab session. Return visits and Developer Fast Boot take the fast
 * path. Storage failures (private mode, blocked cookies) must degrade to
 * the normal boot — never throw, never strand the user.
 *
 *   node tests/test-boot-flag.mjs
 */
import { BOOT_FLAG_KEY, CONFIG_KEY, readBootFlag, writeBootFlag,
  readDevSkip, shouldFastBoot, selectHistoryTail } from '../js/boot-flag.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (n) => console.log(`\n── ${n} ──`);

/** Minimal in-memory Storage stand-in. */
const memStore = (initial = {}) => {
  const m = new Map(Object.entries(initial));
  return {
    getItem: (k) => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => { m.set(k, String(v)); },
  };
};
const throwingStore = () => ({
  getItem: () => { throw new Error('denied'); },
  setItem: () => { throw new Error('denied'); },
});

sec('keys');
{
  ok('boot flag key stable', BOOT_FLAG_KEY === 'aura.booted.v1', BOOT_FLAG_KEY);
  ok('config key matches config.js', CONFIG_KEY === 'aura.config.v1', CONFIG_KEY);
}

sec('flag round-trip');
{
  const s = memStore();
  ok('fresh tab: not booted', readBootFlag(s) === false);
  ok('write returns true', writeBootFlag(s) === true);
  ok('return visit: booted', readBootFlag(s) === true);
  ok('unrelated keys ignored', readBootFlag(memStore({ other: '1' })) === false);
  ok('wrong value ignored', readBootFlag(memStore({ [BOOT_FLAG_KEY]: 'yes' })) === false);
}

sec('hostile storage never throws');
{
  ok('null storage reads false', readBootFlag(null) === false);
  ok('undefined storage reads false', readBootFlag(undefined) === false);
  ok('throwing storage reads false', readBootFlag(throwingStore()) === false);
  ok('write to null storage safe', writeBootFlag(null) === true);
  ok('write to throwing storage safe', writeBootFlag(throwingStore()) === false);
  ok('devSkip on null storage false', readDevSkip(null) === false);
  ok('devSkip on throwing storage false', readDevSkip(throwingStore()) === false);
  ok('devSkip on corrupt JSON false',
    readDevSkip(memStore({ [CONFIG_KEY]: '{oops' })) === false);
  ok('devSkip on missing key false', readDevSkip(memStore()) === false);
}

sec('dev toggle parsing');
{
  const on = memStore({ [CONFIG_KEY]: JSON.stringify({ devSkipBoot: true }) });
  const off = memStore({ [CONFIG_KEY]: JSON.stringify({ devSkipBoot: false }) });
  const missing = memStore({ [CONFIG_KEY]: JSON.stringify({ theme: 'dark' }) });
  const truthy = memStore({ [CONFIG_KEY]: JSON.stringify({ devSkipBoot: 1 }) });
  ok('devSkipBoot:true → true', readDevSkip(on) === true);
  ok('devSkipBoot:false → false', readDevSkip(off) === false);
  ok('key absent → false', readDevSkip(missing) === false);
  ok('truthy non-true → false (strict)', readDevSkip(truthy) === false);
}

sec('fast-boot decision matrix');
{
  ok('first visit, toggle off → cinematic',
    shouldFastBoot({ sessionBooted: false, devSkipBoot: false }) === false);
  ok('return visit → fast',
    shouldFastBoot({ sessionBooted: true, devSkipBoot: false }) === true);
  ok('dev toggle → fast even on first visit',
    shouldFastBoot({ sessionBooted: false, devSkipBoot: true }) === true);
  ok('both → fast',
    shouldFastBoot({ sessionBooted: true, devSkipBoot: true }) === true);
  ok('no args → cinematic (safe default)', shouldFastBoot() === false);
  ok('empty object → cinematic', shouldFastBoot({}) === false);
}

sec('history-tail selection');
{
  const mk = (n, role = 'user') =>
    Array.from({ length: n }, (_, i) => ({ role: i % 2 ? 'assistant' : role, content: `m${i}`, t: i }));
  ok('short history passes through', selectHistoryTail(mk(4)).length === 4);
  ok('tail capped at limit', selectHistoryTail(mk(50), 30).length === 30);
  ok('tail keeps chronological order',
    selectHistoryTail(mk(50), 3).map(m => m.content).join(',') === 'm47,m48,m49');
  ok('default limit is 30', selectHistoryTail(mk(60)).length === 30);
  ok('system rows skipped',
    selectHistoryTail([{ role: 'system', content: 'x' }, ...mk(2)]).length === 2);
  ok('corrupt entries skipped', selectHistoryTail(
    [null, undefined, 'nope', { role: 'user' }, { role: 'user', content: 42 },
     { role: 'user', content: '' }, { role: 'user', content: 'ok' }]).length === 1);
  ok('non-array → []', selectHistoryTail(null).length === 0 && selectHistoryTail('x').length === 0);
  ok('limit clamped to transcript cap', selectHistoryTail(mk(300), 9999).length === 220);
  ok('limit 0 → default 30', selectHistoryTail(mk(60), 0).length === 30);
}

console.log(`\n\x1b[36mPASS ${P}\x1b[0m \x1b[31mFAIL ${F}\x1b[0m`);
process.exit(F ? 1 : 0);
