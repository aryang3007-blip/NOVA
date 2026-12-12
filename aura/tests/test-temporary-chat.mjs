/**
 * AURA :: Temporary Chat
 * ----------------------
 * NOVA is a voice assistant, not a chatbot. The running conversation is
 * scratch space: it should live in RAM and never reach the database — while
 * long-term memory keeps working, so a name or a preference is not lost just
 * because the transcript was.
 *
 * The risk these assertions guard against is the quiet one: a code path that
 * forgets to check `temporary` and writes anyway. A silent write is invisible
 * in the UI and only shows up later as "why is this chat here?".
 */

import assert from 'node:assert/strict';
import { ConversationMemory, MemoryManager } from '../js/memory/memory-manager.js';

let pass = 0, fail = 0;
const ok = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`  \x1b[32m✓\x1b[0m ${name}`); }
  else { fail++; console.log(`  \x1b[31m✗\x1b[0m ${name} ${extra}`); }
};
const section = (t) => console.log(`\n\x1b[36m▸ ${t}\x1b[0m`);

/** Storage that records every write so "did it persist?" is answerable. */
function spyStorage() {
  const data = new Map();
  const writes = [];
  return {
    kind: 'spy',
    writes,
    data,
    async get(k) { return data.get(k); },
    async set(k, v) { writes.push(k); data.set(k, v); return true; },
    async remove(k) { writes.push('rm:' + k); data.delete(k); return true; },
    async keys() { return [...data.keys()]; },
    async clear() { data.clear(); return true; },
    setSession() {},
  };
}

/* ── 1. a temporary chat writes nothing ──────────────────────────────── */
section('a temporary chat never reaches storage');
{
  const st = spyStorage();
  const conv = new ConversationMemory({ storage: st, persist: true });
  await conv.load();
  await conv.setTemporary(true);
  st.writes.length = 0;                       // ignore the load's own bookkeeping

  conv.addUser('hello there');
  conv.addAssistant('Good evening, Commander.');
  await new Promise(r => setTimeout(r, 10));

  ok('the transcript kept both messages', conv.all().length === 2, `${conv.all().length}`);
  ok('nothing was written to storage', st.writes.length === 0, st.writes.join(', '));
  ok('the chat index was not touched', !st.writes.includes('chats-index'));
  ok('the message key was not touched', !st.writes.includes('messages'));
  ok('isTemporary() reports true', conv.isTemporary());
}

/* ── 2. the model still sees context ─────────────────────────────────── */
section('a temporary chat still gives the model context');
{
  const conv = new ConversationMemory({ storage: spyStorage(), persist: true });
  await conv.load();
  await conv.setTemporary(true);
  conv.addUser('my name is Arjun');
  conv.addAssistant('Noted.');
  conv.addUser('what is my name?');

  const win = conv.window();
  ok('window() includes the earlier turns', win.length >= 3, `${win.length} messages`);
  ok('window() still carries the user\'s name',
     JSON.stringify(win).includes('Arjun'));
}

/* ── 3. leaving temporary mode restores persistence ──────────────────── */
section('turning it off restores saving');
{
  const st = spyStorage();
  const conv = new ConversationMemory({ storage: st, persist: true });
  await conv.load();
  await conv.setTemporary(true);
  conv.addUser('throwaway');
  await conv.setTemporary(false);
  st.writes.length = 0;

  conv.addUser('this one should be saved');
  await new Promise(r => setTimeout(r, 10));

  ok('storage is written again', st.writes.length > 0, st.writes.join(', '));
  ok('the temporary transcript was discarded, not smuggled in',
     !JSON.stringify([...st.data.values()]).includes('throwaway'));
}

/* ── 4. switching starts a clean transcript in both directions ───────── */
section('switching mode starts a clean transcript');
{
  const conv = new ConversationMemory({ storage: spyStorage(), persist: true });
  await conv.load();
  conv.addUser('before');
  await conv.setTemporary(true);
  ok('entering temporary clears the transcript', conv.all().length === 0);

  conv.addUser('temporary thing');
  await conv.setTemporary(false);
  ok('leaving temporary clears the transcript', conv.all().length === 0);
}

/* ── 5. the saved chat survives the switch ───────────────────────────── */
section('the chat you were in is not destroyed by going temporary');
{
  const st = spyStorage();
  const conv = new ConversationMemory({ storage: st, persist: true });
  await conv.load();
  conv.addUser('a conversation worth keeping');
  conv.addAssistant('Understood.');
  await conv._touchIndex();
  const savedId = conv.sessionId;

  await conv.setTemporary(true);
  ok('temporary mode uses a NEW session id', conv.sessionId !== savedId);

  // The old chat must still be in the index so the picker can offer it.
  const idx = st.data.get('chats-index');
  ok('the saved chat is still in the index', !!(idx && idx.chats[savedId]),
     JSON.stringify(Object.keys(idx?.chats || {})));
}

/* ── 6. importance-gated capture is independent of transcript storage ── */
section('important facts are still captured in a temporary chat');
{
  const st = spyStorage();
  const mm = new MemoryManager({ persist: true, storageFactory: () => st });
  await mm.initialize();
  await mm.conversation.setTemporary(true);

  ok('shouldRemember() recognises a durable fact',
     mm.shouldRemember('my name is Arjun'));
  ok('shouldRemember() recognises a preference',
     mm.shouldRemember('I prefer 24-hour time'));
  ok('shouldRemember() ignores small talk',
     !mm.shouldRemember('what is the weather like'));
  ok('shouldRemember() ignores a bare question',
     !mm.shouldRemember('can you open the browser'));

  // The capture path itself (what engine.js calls).
  await mm.preferences.set('note.test', 'my name is Arjun', { source: 'chat' });
  ok('the fact is readable from preferences', mm.preferences.get('note.test') === 'my name is Arjun');
  ok('it survives while the transcript does not',
     mm.conversation.all().length === 0);
}

/* ── 7. preferences are durable even from a temporary chat ───────────── */
section('captured facts outlive the temporary transcript');
{
  const st = spyStorage();
  const mm = new MemoryManager({ persist: true, storageFactory: () => st });
  await mm.initialize();
  await mm.conversation.setTemporary(true);
  await mm.preferences.set('name', 'Arjun');

  const st2 = spyStorage();
  for (const [k, v] of st.data) st2.data.set(k, v);
  const mm2 = new MemoryManager({ persist: true, storageFactory: () => st2 });
  await mm2.initialize();

  ok('the fact is there after a reload', mm2.preferences.get('name') === 'Arjun');
  ok('the temporary transcript is NOT resurrected',
     mm2.conversation.all().length === 0,
     `${mm2.conversation.all().length} messages`);
}

/* ── 8. persisted mode still behaves exactly as before ──────────────── */
section('non-temporary chats are unchanged');
{
  const st = spyStorage();
  const conv = new ConversationMemory({ storage: st, persist: true });
  await conv.load();
  ok('a fresh instance is NOT temporary by default', conv.isTemporary() === false);

  conv.addUser('saved normally');
  await new Promise(r => setTimeout(r, 10));
  ok('messages are still written', st.writes.includes('messages'), st.writes.join(', '));
  ok('the index is still written', st.writes.includes('chats-index'), st.writes.join(', '));
}

/* ── 9. persist:false (storage unavailable) still not temporary ─────── */
section('storage-off and temporary are different things');
{
  const conv = new ConversationMemory({ storage: spyStorage(), persist: false });
  await conv.load();
  ok('persist:false does not imply temporary', conv.isTemporary() === false);
  ok('but turning it on still reports temporary',
     (await conv.setTemporary(true)) === true);
}

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail ? 1 : 0);
