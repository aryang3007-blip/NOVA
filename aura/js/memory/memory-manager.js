/**
 * AURA :: Memory Manager
 * ----------------------
 * Four independent memory categories behind one manager:
 *
 *   A) ConversationMemory  — chat history + rolling context window
 *   B) PreferenceMemory    — user preferences, long-lived facts
 *   C) SystemStateMemory   — running apps, plugins, runtime status, devices
 *   D) KnowledgeMemory     — learned info, imported documents, vector search
 *
 * Each category owns its own storage namespace, so clearing chat history
 * cannot wipe preferences, and a knowledge import cannot evict conversation.
 *
 * The existing `js/ai/memory.js` (Memory class) still works untouched —
 * ConversationMemory wraps the same contract so the AI engine keeps running
 * while gaining the richer API.
 *
 * @module memory/memory-manager
 */

import { createStorage, InMemoryStorage, VectorStore } from './storage.js';

/* ══════════════════════════════════════════════════════════════════════
   A) CONVERSATION MEMORY
   ══════════════════════════════════════════════════════════════════════ */

export class ConversationMemory {
  /** @param {{storage?:object, maxTurns?:number, persist?:boolean}} opts */
  constructor({ storage = null, maxTurns = 20, persist = true } = {}) {
    this.storage = storage || createStorage('aura.mem.conv');
    this.maxTurns = maxTurns;
    this.persist = persist;
    /**
     * @type {Array<{role:string, content:string, t:number,
     *               pinned?:boolean, edited?:number}>}
     * `pinned` survives trimming and is always included in window();
     * `edited` records a manual change made from the Memory Center.
     */
    this.messages = [];
    this.sessionId = ConversationMemory.newId();
    this._loaded = false;
    /**
     * Temporary mode: the transcript is scratch space. Messages still live in
     * RAM (so the model keeps context and the panel shows them), but nothing
     * is written to storage and the chat index is untouched. Long-term memory
     * is a separate store and is unaffected — see shouldRemember().
     */
    this.temporary = false;
    /* Multi-chat index, same storage namespace: 'messages' stays the ACTIVE
       chat (backward compatible); 'chats-index' + 'chat:<id>' hold the rest.
       null until load() so pre-load callers get a clean empty index. */
    this._chats = null;
  }

  async load() {
    if (!this.persist) { this._loaded = true; this._chats = { activeId: this.sessionId, chats: {} }; return false; }
    // Index FIRST: it decides which session's messages to read. A missing
    // index means legacy data, which always lived under the 'default'
    // session — adopting it under that same id needs no migration.
    const idx = await this.storage.get('chats-index');
    const hadIndex = !!(idx && typeof idx === 'object' && idx.chats);
    this._chats = hadIndex ? idx : { activeId: null, chats: {} };
    if (!this._chats.activeId || !this._chats.chats[this._chats.activeId]) {
      this.sessionId = hadIndex ? this.sessionId : 'default';
      this._chats.activeId = this.sessionId;
    } else {
      this.sessionId = this._chats.activeId;
    }
    this.storage.setSession?.(this.sessionId);
    const d = await this.storage.get('messages');
    if (Array.isArray(d)) this.messages = d;
    await this._touchIndex();
    this._loaded = true;
    return this.messages.length > 0;
  }

  async _save() {
    // A temporary chat never reaches storage — that is the whole point.
    if (!this.persist || this.temporary) return false;
    // Cap what we persist so storage can't grow without bound.
    return this.storage.set('messages', this.messages.slice(-160));
  }

  add(role, content) {
    if (content === undefined || content === null) return null;
    // Stable id: the DB upserts on it, so retries and re-syncs can never
    // duplicate a message. Harmless to readers that only want role/content.
    const m = { id: `m_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`,
                role, content: String(content), t: Date.now() };
    this.messages.push(m);
    this._save();
    this._touchIndex();
    return m;
  }
  addUser(c) { return this.add('user', c); }
  addAssistant(c) { return this.add('assistant', c); }

  updateLastAssistant(content) {
    for (let i = this.messages.length - 1; i >= 0; i--) {
      if (this.messages[i].role === 'assistant') {
        this.messages[i].content = content;
        this._save();
        return true;
      }
    }
    return false;
  }

  /** Rolling window suitable for a model prompt. */
  /**
   * The slice sent to the model: recent turns PLUS every pinned message,
   * in chronological order and de-duplicated.
   */
  window() {
    const recent = this.messages.slice(-this.maxTurns * 2);
    const pins = this.messages.filter(m => m.pinned && !recent.includes(m));
    // Pinned messages are prepended in chronological order so the model sees
    // them as earlier context, not as a sudden interjection.
    return [...pins, ...recent].map(({ role, content }) => ({ role, content }));
  }

  all() { return this.messages.slice(); }
  lastUser() { return [...this.messages].reverse().find(m => m.role === 'user') || null; }
  lastAssistant() { return [...this.messages].reverse().find(m => m.role === 'assistant') || null; }

  /** Topics that fell out of the window — surfaced so context isn't silently lost. */
  droppedTopics(limit = 6) {
    const dropped = this.messages.slice(0, Math.max(0, this.messages.length - this.maxTurns * 2));
    return dropped.filter(m => m.role === 'user').slice(-limit).map(m => m.content.slice(0, 60));
  }

  async clear() {
    // Nuclear by design ("Clear memory"): every chat, not just the active one.
    // Removes run BEFORE the id is regenerated, so the active session's rows
    // die too instead of leaking under the old id.
    const ids = Object.keys((this._chats && this._chats.chats) || {});
    if (!ids.includes(this.sessionId)) ids.push(this.sessionId);
    for (const id of ids) await this.storage.remove('chat:' + id);
    await this.storage.remove('chats-index');
    this.messages = [];
    this.sessionId = ConversationMemory.newId();
    this._chats = { activeId: this.sessionId, chats: {} };
    this.storage.setSession?.(this.sessionId);
    await this._save();
    await this._touchIndex();
    return true;
  }

  /* ── temporary chat ────────────────────────────────────────────────── */

  /**
   * Enter or leave temporary mode.
   *
   * Entering: the chat that was on screen is already durable, so we simply
   * start a fresh RAM-only session and never touch the index. The previous
   * chat stays in the picker, exactly where the user left it.
   *
   * Leaving: start a normal persisted session, so the user is not left
   * talking into a transcript that still refuses to save.
   *
   * @param {boolean} on
   */
  async setTemporary(on) {
    const next = !!on;
    if (next === this.temporary) return this.temporary;
    this.temporary = next;
    // Both directions start a clean transcript: mixing a throwaway chat into
    // a saved one (or vice versa) is exactly the confusion this avoids.
    this.messages = [];
    if (next) {
      this.sessionId = ConversationMemory.newId();
      this._chats = { activeId: this.sessionId, chats: { ...(this._chats?.chats || {}) } };
    } else {
      this.sessionId = ConversationMemory.newId();
      this.storage.setSession?.(this.sessionId);
      await this._touchIndex();
    }
    return this.temporary;
  }

  /** True when this chat will not be written to the database. */
  isTemporary() { return !!this.temporary; }

  /* ── chat sessions (new session = new chat) ───────────────────────── */

  /** Unique session id: ms time + random tail (no same-ms collisions). */
  static newId() {
    return `s_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
  }

  /** A chat that was never a conversation: ≤1 exchange and < 120 chars. */
  static isTrivial(messages) {
    const ms = Array.isArray(messages) ? messages : [];
    if (ms.length > 2) return false;
    return ms.reduce((n, m) => n + String(m?.content || '').length, 0) < 120;
  }

  /** Auto-title from the first thing the user said. */
  static titleFor(messages) {
    const first = (Array.isArray(messages) ? messages : []).find(m => m?.role === 'user' && m.content);
    const t = String(first?.content || '').replace(/\s+/g, ' ').trim();
    return t ? (t.length > 42 ? t.slice(0, 42) + '…' : t) : 'New chat';
  }

  _ensureIndex() {
    if (!this._chats) this._chats = { activeId: this.sessionId, chats: {} };
    if (!this._chats.activeId) this._chats.activeId = this.sessionId;
    return this._chats;
  }

  _touchIndex() {
    // Do NOT even mutate the index in temporary mode. _saveIndex() already
    // refuses to write, but the in-RAM index is shared state: recording the
    // throwaway chat here would sit in memory until the NEXT legitimate save
    // flushed it to storage, quietly resurrecting a chat the user was told
    // was never recorded.
    if (this.temporary) return Promise.resolve(false);
    const idx = this._ensureIndex();
    const id = this.sessionId;
    const prev = idx.chats[id] || {};
    idx.chats[id] = {
      id,
      title: prev.pinnedTitle || ConversationMemory.titleFor(this.messages),
      pinnedTitle: prev.pinnedTitle || '',
      updated: Date.now(),
      count: this.messages.length,
      preview: String(this.messages[this.messages.length - 1]?.content || '').slice(0, 80),
    };
    idx.activeId = id;
    // Returned so session methods can await durability; the add() hot path
    // deliberately stays fire-and-forget.
    return this._saveIndex();
  }

  async _saveIndex() {
    // No index write in temporary mode: a throwaway chat must not appear in
    // the chat picker, and must not become the resumed chat on next boot.
    if (!this.persist || this.temporary) return false;
    return this.storage.set('chats-index', this._ensureIndex());
  }

  async _archiveCurrent() {
    if (!this.persist || this.temporary || !this.messages.length) return false;
    return this.storage.set('chat:' + this.sessionId, this.messages.slice(-160));
  }

  /** All chats, newest first. The active chat is always included. */
  async sessions() {
    const idx = this._ensureIndex();
    this._touchIndex();
    return Object.values(idx.chats).sort((a, b) => b.updated - a.updated);
  }

  /** Start a new chat. A trivial outgoing chat is deleted, not archived. */
  async newSession() {
    if (this.messages.length && !ConversationMemory.isTrivial(this.messages)) {
      await this._archiveCurrent();
    } else if (this.persist) {
      await this.storage.remove('chat:' + this.sessionId);
    }
    const idx = this._ensureIndex();
    if (!this.messages.length || ConversationMemory.isTrivial(this.messages)) {
      delete idx.chats[this.sessionId];
    }
    this.messages = [];
    this.sessionId = ConversationMemory.newId();
    this.storage.setSession?.(this.sessionId);
    await this._touchIndex();
    await this._save();
    return this.sessionId;
  }

  /** Switch to another chat, archiving the current one first. */
  async switchSession(id) {
    id = String(id || '');
    const idx = this._ensureIndex();
    if (!id || id === this.sessionId) return this.sessionId;
    if (!idx.chats[id]) return null;
    if (this.messages.length) await this._archiveCurrent();
    const archived = this.persist ? await this.storage.get('chat:' + id) : null;
    this.messages = Array.isArray(archived) ? archived : [];
    this.sessionId = id;
    this.storage.setSession?.(id);
    await this._touchIndex();
    await this._save();
    return id;
  }

  async deleteSession(id) {
    id = String(id || '');
    const idx = this._ensureIndex();
    if (!idx.chats[id]) return false;
    delete idx.chats[id];
    if (this.persist) await this.storage.remove('chat:' + id);
    if (id === this.sessionId) {
      this.messages = [];
      this.sessionId = ConversationMemory.newId();
      this.storage.setSession?.(this.sessionId);
      await this._save();
    }
    await this._touchIndex();
    return true;
  }

  async renameSession(id, title) {
    id = String(id || '');
    const idx = this._ensureIndex();
    const c = idx.chats[id];
    if (!c) return false;
    c.title = String(title || '').trim().slice(0, 60) || c.title;
    c.pinnedTitle = c.title;
    await this._saveIndex();
    return true;
  }

  /** Delete every archived trivial chat. The active chat is never touched. */
  async pruneTrivial() {
    const idx = this._ensureIndex();
    const removed = [];
    for (const id of Object.keys(idx.chats)) {
      if (id === this.sessionId) continue;
      const archived = this.persist ? await this.storage.get('chat:' + id) : [];
      const msgs = Array.isArray(archived) ? archived : [];
      // Trust the message count when the archive is missing (already gone).
      if (!msgs.length && (idx.chats[id].count || 0) > 2) continue;
      if (ConversationMemory.isTrivial(msgs)) {
        delete idx.chats[id];
        if (this.persist) await this.storage.remove('chat:' + id);
        removed.push(id);
      }
    }
    await this._saveIndex();
    return removed;
  }

  stats() {
    return {
      total: this.messages.length,
      user: this.messages.filter(m => m.role === 'user').length,
      assistant: this.messages.filter(m => m.role === 'assistant').length,
      windowTurns: this.maxTurns,
      sessionId: this.sessionId,
      chats: Object.keys((this._chats && this._chats.chats) || {}).length,
    };
  }

  export() {
    return this.messages
      .map(m => `[${new Date(m.t).toLocaleTimeString()}] ${m.role.toUpperCase()}: ${m.content}`)
      .join('\n\n');
  }

  /* ── editing (used by the Memory Center UI) ───────────────────────── */

  /**
   * Stable id for a message. Messages were only ever addressed by array
   * position, which breaks the moment trimming shifts them — so the id is
   * derived from the creation timestamp plus role.
   */
  static idOf(m) { return `${m.t}-${m.role}`; }

  find(id) { return this.messages.find(m => ConversationMemory.idOf(m) === id) || null; }

  /** Remove one message. @returns {Promise<boolean>} */
  async remove(id) {
    const i = this.messages.findIndex(m => ConversationMemory.idOf(m) === id);
    if (i < 0) return false;
    this.messages.splice(i, 1);
    await this._save();
    return true;
  }

  /** Edit a message's text in place. */
  async edit(id, content) {
    const m = this.find(id);
    if (!m) return false;
    m.content = String(content);
    m.edited = Date.now();
    await this._save();
    return true;
  }

  /**
   * Pin a message so trimming never drops it and it is always sent to the
   * model. This is what makes "remember this" durable across a long session.
   */
  async pin(id, on = true) {
    const m = this.find(id);
    if (!m) return false;
    if (on) m.pinned = true; else delete m.pinned;
    await this._save();
    return true;
  }

  pinned() { return this.messages.filter(m => m.pinned); }

  /** Case-insensitive substring search across the conversation. */
  search(q, { limit = 50 } = {}) {
    const needle = String(q || '').toLowerCase().trim();
    if (!needle) return this.messages.slice(-limit).reverse();
    return this.messages
      .filter(m => m.content.toLowerCase().includes(needle))
      .slice(-limit)
      .reverse();
  }
}

/* ══════════════════════════════════════════════════════════════════════
   B) USER PREFERENCE MEMORY
   ══════════════════════════════════════════════════════════════════════ */

export class PreferenceMemory {
  constructor({ storage = null } = {}) {
    this.storage = storage || createStorage('aura.mem.pref');
    /** @type {Record<string, {value:any, at:number, source:string, confidence:number}>} */
    this.prefs = {};
    this._loaded = false;
  }

  async load() {
    const d = await this.storage.get('prefs');
    if (d && typeof d === 'object') this.prefs = d;
    this._loaded = true;
    return Object.keys(this.prefs).length;
  }

  async _save() { return this.storage.set('prefs', this.prefs); }

  /**
   * @param {string} key
   * @param {*} value
   * @param {{source?:string, confidence?:number}} [meta]
   */
  async set(key, value, { source = 'user', confidence = 1 } = {}) {
    this.prefs[key] = { value, at: Date.now(), source, confidence };
    await this._save();
    return value;
  }

  get(key, fallback = null) {
    return this.prefs[key]?.value ?? fallback;
  }

  has(key) { return key in this.prefs; }

  async remove(key) { delete this.prefs[key]; await this._save(); return true; }

  all() {
    return Object.entries(this.prefs).map(([key, v]) => ({ key, ...v }));
  }

  /**
   * Which remembered preferences does THIS message actually touch?
   * Powers the "I remember…" confirmation: AURA only claims memory it
   * demonstrably used (value or key appears in the message), never a
   * broad "I remember 12 things" boast.
   * @param {string} text
   * @param {{minConfidence?:number}} [o]
   * @returns {Array<{key:*, value:*, score:number, confidence:number}>}
   */
  relevant(text, { minConfidence = 0.5 } = {}) {
    const q = String(text || '').toLowerCase();
    const qWords = new Set(q.match(/[a-z0-9]{4,}/g) || []);
    const normVal = (v) => String(v ?? '').toLowerCase()
      .replace(/[^a-z0-9 ]/g, ' ').replace(/\s+/g, ' ').trim();
    const keyWords = (k) => String(humanKey(k)).toLowerCase()
      .split(/\s+/).filter(w => w.length >= 4);
    const out = [];
    for (const p of this.all()) {
      if ((p.confidence ?? 0) < minConfidence) continue;
      const val = normVal(p.value);
      const valHit = val.split(/\s+/).some(w => w.length >= 4 && qWords.has(w));
      const keyHit = keyWords(p.key).some(w => qWords.has(w));
      const score = valHit && keyHit ? 1 : valHit ? 0.8 : keyHit ? 0.6 : 0;
      if (score > 0) out.push({ key: p.key, value: p.value, score, confidence: p.confidence });
    }
    return out.sort((a, b) => b.score - a.score);
  }

  /**
   * Natural-language digest for the system prompt. Only high-confidence
   * entries, so a guess never becomes a stated fact.
   */
  summary({ minConfidence = 0.6 } = {}) {
    const rows = this.all()
      .filter(p => p.confidence >= minConfidence)
      .map(p => `${humanKey(p.key)}: ${formatValue(p.value)}`);
    return rows.length ? rows.join('; ') : '';
  }

  async clear() { this.prefs = {}; await this.storage.remove('prefs'); return true; }
  stats() { return { total: Object.keys(this.prefs).length }; }
}

function humanKey(k) {
  return ({ userName: "user's name", location: 'location', timezone: 'timezone',
            favouriteApp: 'favourite app', tone: 'preferred tone' })[k]
    || k.replace(/([A-Z])/g, ' $1').toLowerCase();
}
function formatValue(v) {
  if (Array.isArray(v)) return v.join(', ');
  if (v && typeof v === 'object') return JSON.stringify(v);
  return String(v);
}

/* ══════════════════════════════════════════════════════════════════════
   C) SYSTEM STATE MEMORY
   ══════════════════════════════════════════════════════════════════════ */

/**
 * Volatile by design: this is a snapshot of *now*, not history. Persisting it
 * would make AURA claim an app is running after a reboot.
 */
export class SystemStateMemory {
  constructor({ bus = null } = {}) {
    this.bus = bus;
    this.state = {
      runningApps: [],      // [{id, name, startedAt}]
      activePlugins: [],
      devices: [],
      runtime: { backend: null, platform: null, simulated: true },
      lastAction: null,
      startedAt: Date.now(),
    };
    /** Bounded ring buffer of recent events for "what did you just do?" */
    this.events = [];
    this.eventLimit = 100;
  }

  set(patch) { Object.assign(this.state, patch); return this.state; }
  get(key) { return key ? this.state[key] : { ...this.state }; }

  noteAppLaunched(app) {
    if (!app?.id) return;
    this.state.runningApps = this.state.runningApps.filter(a => a.id !== app.id);
    this.state.runningApps.push({ id: app.id, name: app.name || app.id, startedAt: Date.now() });
    this.recordEvent('app-launched', { id: app.id, name: app.name });
  }

  noteAppClosed(appId) {
    this.state.runningApps = this.state.runningApps.filter(a => a.id !== appId);
    this.recordEvent('app-closed', { id: appId });
  }

  recordEvent(type, data = {}) {
    this.events.push({ type, data, t: Date.now() });
    if (this.events.length > this.eventLimit) this.events.shift();
    this.state.lastAction = { type, data, t: Date.now() };
  }

  recentEvents(n = 10) { return this.events.slice(-n).reverse(); }

  /** Context line for the AI so it knows the live machine state. */
  summary() {
    const s = this.state;
    const bits = [];
    if (s.runtime.backend) {
      bits.push(`Runtime: ${s.runtime.backend}${s.runtime.platform ? ` on ${s.runtime.platform}` : ''}${s.runtime.simulated ? ' (simulated)' : ''}`);
    }
    if (s.runningApps.length) bits.push(`Apps AURA launched this session: ${s.runningApps.map(a => a.name).join(', ')}`);
    if (s.activePlugins.length) bits.push(`${s.activePlugins.length} plugins active`);
    if (s.devices.length) bits.push(`Devices: ${s.devices.join(', ')}`);
    return bits.join('. ');
  }

  clear() {
    this.state.runningApps = [];
    this.events = [];
    this.state.lastAction = null;
    return true;
  }

  stats() {
    return {
      runningApps: this.state.runningApps.length,
      plugins: this.state.activePlugins.length,
      devices: this.state.devices.length,
      events: this.events.length,
      uptimeMs: Date.now() - this.state.startedAt,
    };
  }
}

/* ══════════════════════════════════════════════════════════════════════
   D) KNOWLEDGE MEMORY
   ══════════════════════════════════════════════════════════════════════ */

export class KnowledgeMemory {
  constructor({ storage = null, vectorStore = null } = {}) {
    this.storage = storage || createStorage('aura.mem.know');
    this.vectors = vectorStore || new VectorStore({ storage: new InMemoryStorage({ namespace: 'aura.vec' }) });
    this._loaded = false;
  }

  async load() {
    const docs = await this.storage.get('documents');
    if (Array.isArray(docs)) {
      for (const d of docs) await this.vectors.add(d);
    }
    this._loaded = true;
    return this.vectors.count();
  }

  async _persist() {
    const all = await this.vectors.all();
    return this.storage.set('documents',
      all.map(d => ({ id: d.id, text: d.text, metadata: d.metadata })));
  }

  /**
   * Teach AURA a fact or import a document.
   * @param {{id?:string, text:string, title?:string, source?:string, tags?:string[]}} doc
   */
  async learn(doc) {
    if (!doc?.text) throw new Error('Knowledge entry needs text');
    const id = doc.id || `k_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
    const rec = await this.vectors.add({
      id, text: doc.text,
      metadata: { title: doc.title || null, source: doc.source || 'user', tags: doc.tags || [], at: Date.now() },
    });
    await this._persist();
    return rec;
  }

  /** @returns {Promise<Array<{doc:object, score:number}>>} */
  async recall(query, opts) { return this.vectors.search(query, opts); }

  /** Formatted context block to inject into a prompt, or '' if nothing relevant. */
  async contextFor(query, { limit = 3, maxChars = 900 } = {}) {
    const hits = await this.recall(query, { limit });
    if (!hits.length) return '';
    let out = '', used = 0;
    for (const h of hits) {
      const title = h.doc.metadata?.title ? `${h.doc.metadata.title}: ` : '';
      const line = `- ${title}${h.doc.text.slice(0, 300)}`;
      if (used + line.length > maxChars) break;
      out += line + '\n'; used += line.length;
    }
    return out ? `Relevant stored knowledge:\n${out.trim()}` : '';
  }

  async forget(id) { const r = await this.vectors.remove(id); await this._persist(); return r; }
  async all() { return this.vectors.all(); }
  async clear() { await this.vectors.clear(); await this.storage.remove('documents'); return true; }
  async stats() {
    return { documents: await this.vectors.count(), backend: this.vectors.kind,
             embeddings: this.vectors.supportsEmbeddings };
  }
}

/* ══════════════════════════════════════════════════════════════════════
   E) EPISODIC MEMORY
   ══════════════════════════════════════════════════════════════════════ */

export class EpisodicMemory {
  constructor({ storage = null } = {}) {
    this.storage = storage || createStorage('nova.mem.episodes');
    /** @type {Array<{id:string, event:string, at:number, why:string, source:string}>} */
    this.episodes = [];
    this._loaded = false;
  }

  async load() {
    const d = await this.storage.get('episodes');
    if (Array.isArray(d)) this.episodes = d;
    this._loaded = true;
    return this.episodes.length;
  }

  async _save() { return this.storage.set('episodes', this.episodes.slice(-200)); }

  async record(event, { why = 'Important user interaction', source = 'cognitive-orchestrator' } = {}) {
    if (!event) return null;
    const ep = {
      id: `ep_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
      event: String(event),
      at: Date.now(),
      why,
      source,
    };
    this.episodes.push(ep);
    await this._save();
    return ep;
  }

  all() { return this.episodes.slice(); }

  async remove(id) {
    this.episodes = this.episodes.filter(e => e.id !== id);
    await this._save();
    return true;
  }

  async clear() { this.episodes = []; await this.storage.remove('episodes'); return true; }
  stats() { return { total: this.episodes.length }; }
}

/* ══════════════════════════════════════════════════════════════════════
   MANAGER
   ══════════════════════════════════════════════════════════════════════ */

export class MemoryManager {
  /** @param {{bus?:object, maxTurns?:number, persist?:boolean, storageFactory?:Function}} opts */
  constructor({ bus = null, maxTurns = 20, persist = true, storageFactory = createStorage } = {}) {
    this.bus = bus;
    this.conversation = new ConversationMemory({ storage: storageFactory('aura.mem.conv'), maxTurns, persist });
    this.preferences = new PreferenceMemory({ storage: storageFactory('aura.mem.pref') });
    this.system = new SystemStateMemory({ bus });
    this.knowledge = new KnowledgeMemory({ storage: storageFactory('aura.mem.know') });
    this.episodic = new EpisodicMemory({ storage: storageFactory('nova.mem.episodes') });
    this.initialized = false;
  }

  async initialize() {
    await this.conversation.load();
    await this.preferences.load();
    await this.knowledge.load();
    await this.episodic.load();
    this.initialized = true;
    this.bus?.emit('memory:ready', await this.stats());
    return this.stats();
  }

  /**
   * Determine if text is durable information worth remembering automatically
   */
  shouldRemember(text) {
    const raw = String(text || '').toLowerCase();
    return /\b(my name is|i like|i prefer|i live in|remember that|my favorite|i work at|my email is)\b/i.test(raw);
  }

  /**
   * Everything the AI needs, assembled in one call.
   * @param {string} query current user input, used for knowledge recall
   */
  async buildContext(query = '') {
    const parts = [];
    const prefs = this.preferences.summary();
    if (prefs) parts.push(`Known about the user — ${prefs}.`);

    const dropped = this.conversation.droppedTopics();
    if (dropped.length) parts.push(`Earlier this session the user asked about: ${dropped.join(' | ')}.`);

    const sys = this.system.summary();
    if (sys) parts.push(sys + '.');

    const ep = this.episodic.all().slice(-3);
    if (ep.length) parts.push(`Recent key events: ${ep.map(e => e.event).join('; ')}.`);

    if (query) {
      const k = await this.knowledge.contextFor(query);
      if (k) parts.push(k);
    }
    return parts.join('\n');
  }

  async stats() {
    return {
      conversation: this.conversation.stats(),
      preferences: this.preferences.stats(),
      system: this.system.stats(),
      knowledge: await this.knowledge.stats(),
      episodic: this.episodic.stats(),
    };
  }

  /** @param {'conversation'|'preferences'|'system'|'knowledge'|'episodic'|'all'} scope */
  async clear(scope = 'conversation') {
    if (scope === 'all') {
      await this.conversation.clear();
      await this.preferences.clear();
      this.system.clear();
      await this.knowledge.clear();
      await this.episodic.clear();
    } else {
      await this[scope]?.clear();
    }
    this.bus?.emit('memory:cleared', { scope });
    return true;
  }
}

export default MemoryManager;
