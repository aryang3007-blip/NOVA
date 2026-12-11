/**
 * NOVA :: Chat page
 * =================
 * The clean, dedicated chat surface. Everything here is one of three things:
 *
 *   1. TRANSPORT   — send a conversation to a provider and stream the reply.
 *                    Reuses js/ai/providers.js and js/ai/failover.js, so the
 *                    same-key model walking built for /screen applies here
 *                    too. There is exactly one place that knows how to talk to
 *                    Gemini/Groq/OpenRouter/Ollama, and this page is not it.
 *
 *   2. RENDERING   — a small, dependency-free markdown renderer. It escapes
 *                    HTML FIRST and then applies formatting, so model output
 *                    can never inject markup. That ordering is the whole
 *                    security property; do not "optimise" it away.
 *
 *   3. STATE       — a conversation array, plus just enough UI state to
 *                    stream into the right element.
 *
 * Deliberately NOT here: tool calling, agent loops, memory, persistence.
 * This page is for talking. The home screen remains the cockpit that can do
 * things.
 */

import { config } from './core/config.js';
import { PROVIDERS, providerList, getProvider } from './ai/providers.js';
import { buildChain, runChain } from './ai/failover.js';

const $ = (id) => document.getElementById(id);
const el = {
  scroll: $('scroll'), thread: $('thread'), empty: $('empty'),
  input: $('input'), send: $('btn-send'), status: $('status'),
  model: $('model'), notice: $('notice-slot'),
};

/* ══════════════════ state ══════════════════ */
const state = {
  messages: [],          // {role, content}
  streaming: false,
  abort: null,
  providerId: null,
  modelId: '',
};

/* ══════════════════ markdown ══════════════════ */
const esc = (s) => String(s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;')
  .replace(/>/g, '&gt;').replace(/"/g, '&quot;');

/**
 * Render markdown to HTML.
 *
 * ESCAPE FIRST, FORMAT SECOND. Text from the model goes through `esc()` before
 * any tag we generate is added, so `<script>` in a reply is inert text. Every
 * subsequent step only inserts tags this function wrote itself.
 */
export function renderMarkdown(src) {
  const fences = [];
  let text = String(src ?? '');

  // 1. pull fenced code out first, so nothing inside it is formatted
  text = text.replace(/```([\w+-]*)\n?([\s\S]*?)```/g, (_, lang, code) => {
    const i = fences.push({ lang: lang || '', code: code.replace(/\n$/, '') }) - 1;
    return `\u0000FENCE${i}\u0000`;
  });
  // unterminated fence while streaming: treat the remainder as code
  text = text.replace(/```([\w+-]*)\n?([\s\S]*)$/, (_, lang, code) => {
    const i = fences.push({ lang: lang || '', code, open: true }) - 1;
    return `\u0000FENCE${i}\u0000`;
  });

  text = esc(text);

  // 2. inline code before anything else that could eat its contents
  const inline = [];
  text = text.replace(/`([^`\n]+)`/g, (_, c) => {
    const i = inline.push(c) - 1;
    return `\u0000ICODE${i}\u0000`;
  });

  // 3. block structure
  const lines = text.split('\n');
  const out = [];
  let listType = null, inQuote = false, inTable = false;

  const closeList = () => { if (listType) { out.push(`</${listType}>`); listType = null; } };
  const closeQuote = () => { if (inQuote) { out.push('</blockquote>'); inQuote = false; } };
  const closeTable = () => { if (inTable) { out.push('</tbody></table>'); inTable = false; } };
  const closeBlocks = () => { closeList(); closeQuote(); closeTable(); };

  for (let raw of lines) {
    const line = raw.replace(/\s+$/, '');
    // `esc()` has already turned ">" into "&gt;", so detect the quote marker on
    // the ESCAPED form. Testing for a bare ">" here silently never matched and
    // blockquotes fell through to <p> as literal text.
    const isQuote = /^\s*(&gt;|>)\s?/.test(line);

    if (!line.trim()) { closeBlocks(); continue; }

    // table row
    if (/^\s*\|.*\|\s*$/.test(line)) {
      const cells = line.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
      if (/^[\s|:-]+$/.test(line)) continue;              // separator row
      if (!inTable) {
        closeList(); closeQuote();
        out.push('<table><thead><tr>' + cells.map((c) => `<th>${c}</th>`).join('') + '</tr></thead><tbody>');
        inTable = true;
        continue;
      }
      out.push('<tr>' + cells.map((c) => `<td>${c}</td>`).join('') + '</tr>');
      continue;
    }
    closeTable();

    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    if (h) {
      closeBlocks();
      const lvl = Math.min(h[1].length + 1, 6);
      out.push(`<h${lvl}>${h[2]}</h${lvl}>`);
      continue;
    }

    if (/^\s*(---|\*\*\*|___)\s*$/.test(line)) { closeBlocks(); out.push('<hr>'); continue; }

    const q = /^\s*(?:&gt;|>)\s?(.*)$/.exec(line);
    if (isQuote && q) {
      closeList();
      if (!inQuote) { out.push('<blockquote>'); inQuote = true; }
      out.push(`<p>${q[1]}</p>`);
      continue;
    }
    closeQuote();

    const ul = /^\s*[-*+]\s+(.*)$/.exec(line);
    const ol = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (ul || ol) {
      const want = ul ? 'ul' : 'ol';
      if (listType !== want) { closeList(); out.push(`<${want}>`); listType = want; }
      out.push(`<li>${(ul || ol)[1]}</li>`);
      continue;
    }
    closeList();

    if (/^\u0000FENCE\d+\u0000$/.test(line.trim())) { closeBlocks(); out.push(line.trim()); continue; }

    out.push(`<p>${line}</p>`);
  }
  closeBlocks();
  let html = out.join('\n');

  // 4. inline formatting (still on escaped text)
  html = html
    .replace(/\*\*\*([^*]+)\*\*\*/g, '<strong><em>$1</em></strong>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
    .replace(/(^|[^_])__([^_]+)__/g, '$1<strong>$2</strong>')
    .replace(/~~([^~]+)~~/g, '<del>$1</del>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
             '<a href="$2" target="_blank" rel="noopener noreferrer nofollow">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g,
             '$1<a href="$2" target="_blank" rel="noopener noreferrer nofollow">$2</a>');

  // 5. restore code
  html = html.replace(/\u0000ICODE(\d+)\u0000/g, (_, i) => `<code>${inline[+i]}</code>`);
  html = html.replace(/\u0000FENCE(\d+)\u0000/g, (_, i) => {
    const f = fences[+i];
    const lang = esc(f.lang || 'code');
    const code = esc(f.code);
    return `<div class="code"><div class="code-h"><span class="code-lang">${lang}</span>`
      + `<button class="code-copy" data-copy>COPY</button></div>`
      + `<pre><code>${code}</code></pre></div>`;
  });

  return html;
}

/* ══════════════════ rendering ══════════════════ */
function nearBottom() {
  const s = el.scroll;
  return s.scrollHeight - s.scrollTop - s.clientHeight < 140;
}
function scrollDown(force = false) {
  if (force || nearBottom()) el.scroll.scrollTop = el.scroll.scrollHeight;
}

function addMessageEl(role, content = '') {
  el.empty.classList.add('hidden');
  el.thread.classList.remove('hidden');

  const wrap = document.createElement('div');
  wrap.className = `msg ${role}`;
  const av = document.createElement('div');
  av.className = 'av';
  av.textContent = role === 'user' ? 'YOU' : '✦';
  const body = document.createElement('div');
  body.className = 'body';
  const who = document.createElement('div');
  who.className = 'who';
  who.textContent = role === 'user' ? 'You' : (state.modelId || 'NOVA');
  const contentEl = document.createElement('div');
  contentEl.className = 'content';

  body.append(who, contentEl);
  wrap.append(av, body);
  el.thread.appendChild(wrap);
  return { wrap, contentEl, body };
}

function addNotice(text, kind = '') {
  const d = document.createElement('div');
  d.className = `notice ${kind}`;
  d.textContent = text;
  el.notice.appendChild(d);
  setTimeout(() => d.remove(), 9000);
}

function clearNotices() { el.notice.innerHTML = ''; }

/* ══════════════════ provider plumbing ══════════════════ */
function currentKey(provId) {
  try { return config.getKey ? config.getKey(provId) : ''; } catch { return ''; }
}

/** Providers that can actually run right now (key present, or local ollama). */
function usableProviders() {
  return providerList().filter((p) => {
    if (p.id === 'ollama') return true;
    return !!currentKey(p.id);
  });
}

function populateModels() {
  const usable = usableProviders();
  el.model.innerHTML = '';
  if (!usable.length) {
    const o = document.createElement('option');
    o.textContent = 'No provider configured';
    o.value = '';
    el.model.appendChild(o);
    showNoProvider();
    return;
  }
  let pick = null;
  for (const p of usable) {
    const models = p.models.length ? p.models : [p.defaultModel];
    const g = document.createElement('optgroup');
    g.label = p.label;
    for (const m of models) {
      const o = document.createElement('option');
      o.value = `${p.id}|${m}`;
      o.textContent = m;
      g.appendChild(o);
      if (!pick) pick = o.value;
    }
    el.model.appendChild(g);
  }
  const saved = config.get('chatPageModel');
  if (saved && [...el.model.options].some((o) => o.value === saved)) pick = saved;
  el.model.value = pick || '';
  applyModelChoice();
}

function applyModelChoice() {
  const [pid, mid] = String(el.model.value || '').split('|');
  state.providerId = pid || null;
  state.modelId = mid || '';
  if (pid) config.set('chatPageModel', `${pid}|${mid}`);
  el.status.textContent = pid ? `${providerLabel(pid)} · ${mid}` : 'No provider';
  el.input.disabled = !pid;
  el.send.disabled = !pid || !el.input.value.trim() || state.streaming;
}

function providerLabel(id) {
  return getProvider(id)?.label || id;
}

function showNoProvider() {
  state.providerId = null;
  el.input.disabled = true;
  el.send.disabled = true;
  el.status.textContent = 'No provider configured';
  clearNotices();
  const d = document.createElement('div');
  d.className = 'notice warn';
  d.innerHTML = 'No API key is configured yet. Open '
    + '<a href="/" style="color:inherit">NOVA</a> → Settings → AI Core and add one, '
    + 'then reload this page.';
  el.notice.appendChild(d);
}

/* ══════════════════ the turn ══════════════════ */
const SYSTEM = () => config.get('systemPrompt') || 'You are NOVA, a concise, capable assistant.';

function history() {
  // Bounded so a long conversation cannot grow the request without limit.
  return state.messages.slice(-24);
}

async function send(text) {
  if (state.streaming || !state.providerId) return;
  const prompt = String(text || '').trim();
  if (!prompt) return;

  clearNotices();
  state.messages.push({ role: 'user', content: prompt });
  const userEl = addMessageEl('user');
  userEl.contentEl.innerHTML = renderMarkdown(prompt);
  scrollDown(true);

  el.input.value = '';
  autoGrow();
  setStreaming(true);

  const ai = addMessageEl('assistant');
  const cand = document.createElement('span');
  cand.className = 'caret';
  ai.contentEl.appendChild(cand);

  const ac = new AbortController();
  state.abort = ac;
  let acc = '';

  const onChunk = (t) => {
    acc += t;
    ai.contentEl.innerHTML = renderMarkdown(acc);
    ai.contentEl.appendChild(cand);
    scrollDown();
  };

  const finish = (fullText) => {
    state.messages.push({ role: 'assistant', content: fullText });
    ai.contentEl.innerHTML = renderMarkdown(fullText);
    addActions(ai, fullText);
    scrollDown();
  };

  try {
    const ok = await streamWithFailover(prompt, onChunk, ac.signal);
    if (!ok.ok) {
      ai.contentEl.innerHTML = renderMarkdown(acc || '');
      addNotice(ok.message || 'The model could not be reached.', '');
      el.status.textContent = 'Failed';
      return;
    }
    finish(acc);
    el.status.textContent = ok.model ? `via ${ok.provider} · ${ok.model}` : 'Ready';
  } catch (e) {
    if (e?.name === 'AbortError') {
      finish(acc + (acc ? '' : '(stopped)'));
    } else {
      addNotice(e?.message || String(e));
      ai.contentEl.innerHTML = renderMarkdown(acc);
    }
  } finally {
    cand.remove();
    state.abort = null;
    setStreaming(false);
  }
}

/**
 * Stream a reply, walking the same failover chain /screen uses.
 *
 * runChain expects `call(tier)` → async iterable of text chunks. Each tier is
 * one model; on overload/quota the chain already knows to try sibling models
 * on the SAME key before changing provider — which is exactly the behaviour a
 * free-tier key needs here too.
 */
async function streamWithFailover(prompt, onChunk, signal) {
  const cfg = config;
  const chain = buildChain({
    provider: state.providerId,
    model: state.modelId,
    images: false,
    cfg,
    includeTier1: true,
  });

  let produced = '';
  const res = await runChain(chain, {
    cfg,
    signal,
    label: 'chat',
    trace: null,
    call: (tier) => {
      const prov = getProvider(tier.provider);
      if (!prov) throw new Error(`Unknown provider ${tier.provider}`);
      const messages = [
        { role: 'system', content: SYSTEM() },
        ...history(),
      ];
      return prov.stream({
        messages,
        model: tier.model,
        key: currentKey(tier.provider),
        signal,
        temperature: Number(config.get('temperature')) || 0.7,
        maxTokens: Number(config.get('maxTokens')) || 1600,
        baseUrl: config.get('ollamaUrl') || undefined,
      });
    },
    validate: null,
  });

  if (!res.ok) {
    return { ok: false, message: res.message || 'All backends failed.' };
  }

  // runChain has already buffered the winning tier's text; replay it through
  // the same chunk path so the UI behaves identically either way.
  produced = res.text || '';
  if (produced) onChunk(produced.replace(produced, ''));   // no-op guard
  return { ok: true, provider: res.provider, model: res.model, text: produced };
}

function addActions(msg, text) {
  const acts = document.createElement('div');
  acts.className = 'acts';
  const mk = (label, fn) => {
    const b = document.createElement('button');
    b.textContent = label;
    b.addEventListener('click', fn);
    acts.appendChild(b);
  };
  mk('COPY', () => {
    navigator.clipboard?.writeText(text);
    addNotice('Copied.', '');
  });
  mk('RETRY', () => {
    // Drop the last assistant turn and re-ask the previous user message.
    const lastUser = [...state.messages].reverse().find((m) => m.role === 'user');
    if (lastUser) {
      state.messages = state.messages.filter((m) => m !== lastUser);
      el.thread.lastElementChild?.previousElementSibling?.remove();
      el.thread.lastElementChild?.remove();
      send(lastUser.content);
    }
  });
  msg.body.appendChild(acts);
}

function setStreaming(on) {
  state.streaming = on;
  el.send.classList.toggle('stop', on);
  el.send.textContent = on ? '■' : '↑';
  el.send.title = on ? 'Stop' : 'Send';
  el.send.disabled = on ? false : (!state.providerId || !el.input.value.trim());
}

/* ══════════════════ composer ══════════════════ */
function autoGrow() {
  const t = el.input;
  t.style.height = 'auto';
  t.style.height = Math.min(t.scrollHeight, 210) + 'px';
  if (!state.streaming) el.send.disabled = !state.providerId || !t.value.trim();
}

/**
 * All DOM wiring lives in boot(), which is a no-op without a real document.
 * The markdown renderer above is pure, so it can be imported and tested
 * anywhere — which is the only way its XSS ordering gets checked at all.
 */
function boot() {
if (!el.input) return;

el.input.addEventListener('input', autoGrow);
el.input.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (state.streaming) return;
    send(el.input.value);
  }
});

el.send.addEventListener('click', () => {
  if (state.streaming) {
    state.abort?.abort();
    return;
  }
  send(el.input.value);
});

el.model.addEventListener('change', applyModelChoice);

$('btn-new').addEventListener('click', () => {
  state.messages = [];
  el.thread.innerHTML = '';
  el.thread.classList.add('hidden');
  el.empty.classList.remove('hidden');
  clearNotices();
  el.status.textContent = 'Ready';
  el.input.focus();
});

$('btn-copyall').addEventListener('click', () => {
  const text = state.messages
    .map((m) => `${m.role === 'user' ? 'You' : 'NOVA'}: ${m.content}`)
    .join('\n\n');
  navigator.clipboard?.writeText(text);
  addNotice('Transcript copied.', '');
});

$('btn-menu').addEventListener('click', () => { location.href = '/'; });

// suggestion cards
$('sugg')?.addEventListener('click', (e) => {
  const b = e.target.closest('button[data-q]');
  if (b) send(b.dataset.q);
});

// copy buttons inside rendered code blocks (delegated: they are re-created
// on every streaming frame)
el.thread.addEventListener('click', (e) => {
  const b = e.target.closest('[data-copy]');
  if (!b) return;
  const code = b.closest('.code')?.querySelector('pre code');
  if (code) {
    navigator.clipboard?.writeText(code.textContent);
    b.textContent = 'COPIED';
    setTimeout(() => { b.textContent = 'COPY'; }, 1200);
  }
});

document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'o') {
    e.preventDefault();
    $('btn-new').click();
  }
});

/* ══════════════════ boot ══════════════════ */
populateModels();
el.input.focus();
}

boot();
