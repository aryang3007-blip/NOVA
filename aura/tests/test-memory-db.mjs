/**
 * NOVA :: DB-backed chat sessions, end to end
 * ===========================================
 * Drives the real ConversationMemory + DatabaseStorageProvider against a
 * fake /api/db server: every chat's messages must live under its own
 * session, deletes must reach the server (no resurrection in a new tab),
 * and the index must round-trip.
 *
 *   node tests/test-memory-db.mjs
 */
import { ConversationMemory } from '../js/memory/memory-manager.js';
import { DatabaseStorageProvider } from '../js/memory/storage.js';
import { persistenceClient } from '../js/core/persistence-client.js';

let P = 0, F = 0;
const ok = (cond, name, detail = '') => {
  if (cond) { P++; } else { F++; console.error('FAIL:', name, detail); }
};

// ── fake /api/db server ──
const server = { sessions: {}, index: null, down: false };
let msgSeq = 0;
const res = (body, okFlag = true) => ({ ok: okFlag, json: async () => body });
async function fakeFetch(url, opts = {}) {
  const u = new URL(String(url), 'http://x');
  if (server.down) return res({}, false);
  const method = (opts.method || 'GET').toUpperCase();
  const body = opts.body ? JSON.parse(opts.body) : {};
  if (u.pathname === '/api/db/status') return res({ ok: true });
  if (u.pathname === '/api/db/memory/conversation') {
    const session = u.searchParams.get('session') || body.sessionId || 'default';
    server.sessions[session] = server.sessions[session] || [];
    if (method === 'GET') return res({ messages: server.sessions[session].slice(-160) });
    if (method === 'POST') {
      const id = body.id || `srv_${++msgSeq}`;
      const row = { id, sessionId: session, role: body.role, content: body.content,
                    pinned: !!body.pinned, t: Date.now() };
      const i = server.sessions[session].findIndex((m) => m.id === id);
      if (i >= 0) server.sessions[session][i] = { ...server.sessions[session][i], ...row };
      else server.sessions[session].push(row);
      return res({ ok: true, message: row });
    }
    if (method === 'DELETE') { server.sessions[session] = []; return res({ ok: true }); }
  }
  if (u.pathname === '/api/db/memory/sessions') {
    if (method === 'GET') return res({ ok: true, index: server.index });
    if (method === 'POST') {
      if (!body.index || typeof body.index !== 'object' || !body.index.chats) {
        return res({ ok: false }, false);
      }
      server.index = body.index;
      return res({ ok: true });
    }
    if (method === 'DELETE') { server.index = null; return res({ ok: true }); }
  }
  return res({}, false);
}

const realFetch = persistenceClient._fetch;
persistenceClient._fetch = fakeFetch;
persistenceClient._available = null;
const conv = () => new ConversationMemory({
  storage: new DatabaseStorageProvider({ namespace: 'aura.mem.conv' }),
});
const solid = (t) => `${t} — with plenty of extra words so this chat is genuinely non-trivial`;

try {
  // 1. fresh boot adopts the legacy 'default' session
  const m = conv();
  await m.load();
  ok(m.sessionId === 'default', 'fresh boot adopts the default session', m.sessionId);
  m.add('user', solid('first chat stays'));
  m.add('assistant', solid('first answer stays'));
  await new Promise((r) => setTimeout(r, 20)); // add() syncs in the background
  ok((server.sessions.default || []).length === 2, 'messages land in the default session');
  ok((server.sessions.default || []).every((x) => x.id), 'synced rows carry ids');

  // 2. a second chat lives under its own session
  const second = await m.newSession();
  m.add('user', solid('second chat here'));
  await new Promise((r) => setTimeout(r, 20));
  ok((server.sessions.default || []).length === 2, 'default untouched by the new chat');
  ok((server.sessions[second] || []).length === 1, 'second chat under its own session');
  ok(server.index && server.index.chats[second] && server.index.chats.default,
    'index on the server tracks both chats');

  // 3. switching restores from the server
  await m.switchSession('default');
  ok(m.messages.length === 2 && m.messages[0].content.includes('first chat'),
    'switch restores the default chat');

  // 4. deleting a chat deletes its server rows (the reported bug)
  ok(await m.deleteSession(second), 'delete returns true');
  ok(!(server.sessions[second] || []).length, 'deleted session rows gone from the server');
  ok(!server.index.chats[second], 'deleted chat gone from the server index');

  // 5. a new tab/instance never resurrects the deleted chat
  const m2 = conv();
  await m2.load();
  ok(m2.sessionId === 'default', 'reload lands on the surviving chat', m2.sessionId);
  ok(m2.messages.length === 2, 'reload reads surviving messages from the server');
  ok((await m2.sessions()).length === 1, 'reload index has one chat');

  // 6. assistant streaming edits upsert, never duplicate
  m2.updateLastAssistant(solid('edited answer'));
  await new Promise((r) => setTimeout(r, 20));
  ok(server.sessions.default.length === 2, 'edit does not duplicate rows');
  ok(server.sessions.default[1].content.includes('edited'), 'edit reaches the server');

  // 7. nuclear clear empties the server
  await m2.clear();
  const remaining = Object.values(server.sessions).flat();
  ok(remaining.length === 0, 'clear removes every server row');
  const idxEmpty = !server.index || Object.keys(server.index.chats || {}).length <= 1;
  ok(idxEmpty, 'clear leaves at most the fresh empty chat in the index');

  // 8. offline: API down, app keeps working on the fallback
  server.down = true;
  persistenceClient._available = null;
  const m3 = conv();
  await m3.load();
  m3.add('user', 'offline note');
  ok(m3.messages.length === 1, 'offline add works');
  server.down = false;
  persistenceClient._available = null;
} finally {
  persistenceClient._fetch = realFetch;
  persistenceClient._available = null;
}

console.log(`test-memory-db: ${P} passed, ${F} failed`);
process.exit(F ? 1 : 0);
