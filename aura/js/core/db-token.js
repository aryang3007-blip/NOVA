/**
 * AURA :: Database token helper
 * -----------------------------
 * /api/db/* requires the local host token. The server hands it out only on
 * loopback (via /api/db/token), so a LAN client can never obtain one.
 *
 * One shared, de-duplicated fetch: the shell, the OSINT page and the dev
 * tools all ask for the same credential at startup, and we do not want three
 * concurrent requests racing to rotate it. Cached until a caller forgets it
 * after a 401 (a server restart rotates every token).
 */

let _token = null;
let _pending = null;

/**
 * Resolve the DB token. Returns null when it cannot be obtained (for example
 * the user is on a LAN address and is therefore not allowed to have one).
 */
export async function getDbToken({ force = false, fetchImpl = null } = {}) {
  if (force) { _token = null; _pending = null; }
  if (_token) return _token;
  if (_pending) return _pending;
  const doFetch = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  if (!doFetch) return null;
  _pending = (async () => {
    try {
      const res = await doFetch('/api/db/token', { cache: 'no-store' });
      if (!res.ok) return null;
      const data = await res.json();
      _token = (data && data.token) || null;
      return _token;
    } catch {
      return null;
    } finally {
      _pending = null;
    }
  })();
  return _pending;
}

/** Forget the cached token (call after a 401 — the server restarted). */
export function forgetDbToken() { _token = null; _pending = null; }

/**
 * fetch() for /api/db/* routes: attaches the token and retries once with a
 * fresh one if the server rejects it.
 */
export async function dbFetch(url, options = {}, { fetchImpl = null, _retried = false } = {}) {
  const doFetch = fetchImpl || (typeof fetch === 'function' ? fetch.bind(globalThis) : null);
  if (!doFetch) throw new Error('fetch unavailable');
  const token = await getDbToken({ force: _retried, fetchImpl: doFetch });
  const opts = { ...options };
  // No token (actions off, or a non-local page)? Still send the request and let
  // the SERVER refuse it. Throwing here would turn a 401 into an exception and
  // break the callers' documented fail-open behaviour.
  if (token) opts.headers = { ...(options.headers || {}), 'X-AURA-Token': token };
  const res = await doFetch(url, opts);
  if (res && res.status === 401 && !_retried && token) {
    // A server restart rotates the token: refetch once and retry.
    return dbFetch(url, options, { fetchImpl: doFetch, _retried: true });
  }
  return res;
}
