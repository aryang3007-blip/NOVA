/**
 * NOVA :: chat session tests
 * ==========================
 * New session = new chat. Each chat keeps its own messages, trivial chats
 * auto-prune, and the legacy `messages` key always mirrors the active chat
 * so old clients keep working.
 *
 *   node tests/test-chats.mjs
 */
import { ConversationMemory } from '../js/memory/memory-manager.js';
import { InMemoryStorage } from '../js/memory/storage.js';

let P = 0, F = 0;
const ok = (cond, name) => { if (cond) { P++; } else { F++; console.error('FAIL:', name); } };
const fresh = (n) => new InMemoryStorage({ namespace: `test-chats-${n}` });
// Trivial = ≤2 msgs and < 120 chars combined, so "solid" content pads past it.
const solid = (t) => `${t} — with plenty of extra words so this chat is genuinely non-trivial`;

// 1. newSession starts an empty chat, keeps the store namespaced
{
  const m = new ConversationMemory({ storage: fresh(1) });
  await m.load();
  m.add('user', solid('hello there, this is chat one'));
  m.add('assistant', solid('hi, this is the answer'));
  const id = await m.newSession();
  ok(typeof id === 'string' && id.length > 0, 'newSession returns an id');
  ok(m.messages.length === 0, 'new session starts empty');
  ok(m.sessionId === id, 'sessionId tracks the new chat');
  const idx = await m.storage.get('chats-index');
  ok(idx && idx.chats && idx.chats[id] && idx.activeId === id, 'index tracks the new chat');
  const legacy = await m.storage.get('messages');
  ok(Array.isArray(legacy) && legacy.length === 0, 'legacy messages key mirrors active (empty) chat');
}

// 2. switching preserves both sides
{
  const m = new ConversationMemory({ storage: fresh(2) });
  await m.load();
  m.add('user', solid('alpha topic here please'));
  m.add('assistant', solid('alpha answer'));
  const second = await m.newSession();
  m.add('user', solid('beta topic here please'));
  const first = (await m.sessions()).find(c => c.id !== second).id;
  await m.switchSession(first);
  ok(m.messages.length === 2 && m.messages[0].content.includes('alpha'), 'switch restores first chat');
  await m.switchSession(second);
  ok(m.messages.length === 1 && m.messages[0].content.includes('beta'), 'switch restores second chat');
  const legacy = await m.storage.get('messages');
  ok(legacy.length === 1 && legacy[0].content.includes('beta'), 'legacy key follows the active chat');
}

// 3. legacy data (no index) adopts into a chat instead of vanishing
{
  const s = fresh(3);
  await s.set('messages', [{ role: 'user', content: 'old surviving message here', t: Date.now() }]);
  const m = new ConversationMemory({ storage: s });
  await m.load();
  ok(m.messages.length === 1, 'legacy messages still load');
  const list = await m.sessions();
  ok(list.length === 1 && list[0].count === 1, 'legacy messages adopted as a chat');
}

// 4. trivial chats auto-prune on newSession
{
  const m = new ConversationMemory({ storage: fresh(4) });
  await m.load();
  m.add('user', 'hi');
  await m.newSession();
  m.add('user', solid('a real question with enough words'));
  m.add('assistant', solid('a real answer with enough words'));
  const list = await m.sessions();
  ok(list.length === 1 && list[0].count === 2, 'trivial chat pruned when starting new one');
}

// 5. pruneTrivial keeps the active chat even when trivial
{
  const m = new ConversationMemory({ storage: fresh(5) });
  await m.load();
  m.add('user', solid('a solid first chat that must survive'));
  m.add('assistant', solid('solid answer that must survive too'));
  await m.newSession();
  m.add('user', 'ok');
  const removed = await m.pruneTrivial();
  ok(removed.length === 0, 'nothing prunable (other chat is solid, active is exempt)');
  ok((await m.sessions()).length === 2, 'both chats remain');
}

// 6. deleteSession removes the chat and its messages
{
  const m = new ConversationMemory({ storage: fresh(6) });
  await m.load();
  m.add('user', solid('doomed chat with content'));
  m.add('assistant', solid('doomed answer with content'));
  const doomed = m.sessionId;
  await m.newSession();
  m.add('user', solid('keeper chat with content'));
  m.add('assistant', solid('keeper answer with content'));
  ok(await m.deleteSession(doomed), 'deleteSession returns true');
  ok(!(await m.sessions()).some(c => c.id === doomed), 'deleted chat gone from index');
  ok((await m.storage.get(`chat:${doomed}`)) === null, 'deleted chat messages removed');
  ok(m.sessionId !== doomed && m.messages.length === 2, 'active chat untouched');
}

// 7. deleting the active chat lands on a fresh empty chat
{
  const m = new ConversationMemory({ storage: fresh(7) });
  await m.load();
  m.add('user', solid('only chat with content'));
  m.add('assistant', solid('only answer with content'));
  await m.deleteSession(m.sessionId);
  ok(m.messages.length === 0, 'fresh chat after deleting active');
  ok((await m.sessions()).length === 1, 'exactly one chat remains');
}

// 8. rename + title derivation
{
  const m = new ConversationMemory({ storage: fresh(8) });
  await m.load();
  m.add('user', 'how do i bake sourdough at home?');
  let list = await m.sessions();
  ok(list[0].title.toLowerCase().includes('sourdough'), 'title derives from first user message');
  ok(await m.renameSession(m.sessionId, '  Bread  '), 'rename returns true');
  list = await m.sessions();
  ok(list[0].title === 'Bread', 'rename trims and applies');
}

// 9. clear() stays nuclear across chats
{
  const m = new ConversationMemory({ storage: fresh(9) });
  await m.load();
  m.add('user', solid('chat a with content'));
  m.add('assistant', solid('answer a with content'));
  await m.newSession();
  m.add('user', solid('chat b with content'));
  m.add('assistant', solid('answer b with content'));
  await m.clear();
  ok(m.messages.length === 0, 'clear empties active messages');
  const after = await m.sessions();
  ok(after.length === 1 && after[0].count === 0, 'clear leaves only the fresh empty active chat');
  ok((await m.storage.keys('chat:')).length === 0, 'clear removes every chat payload');
}

// 10. stats counts chats
{
  const m = new ConversationMemory({ storage: fresh(10) });
  await m.load();
  m.add('user', solid('stats chat with content'));
  m.add('assistant', solid('stats answer with content'));
  await m.newSession();
  ok(m.stats().chats === 2, 'stats reports the chat count');
}

// 11. reload persistence: index + active chat survive a fresh instance
{
  const s = fresh(11);
  const a = new ConversationMemory({ storage: s });
  await a.load();
  a.add('user', solid('persistent chat with content'));
  a.add('assistant', solid('persistent answer with content'));
  const b = new ConversationMemory({ storage: s });
  await b.load();
  ok(b.sessionId === a.sessionId, 'active session id persists');
  ok(b.messages.length === 2, 'active messages persist');
  ok((await b.sessions()).length === 1, 'index persists');
}

// 12. switchSession to an unknown id is a no-op
{
  const m = new ConversationMemory({ storage: fresh(12) });
  await m.load();
  m.add('user', solid('lone chat with content'));
  ok((await m.switchSession('nope')) === null, 'unknown switch returns null');
  ok(m.messages.length === 1, 'unknown switch keeps messages');
}

console.log(`test-chats: ${P} passed, ${F} failed`);
process.exit(F ? 1 : 0);
