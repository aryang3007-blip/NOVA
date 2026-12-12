/**
 * AURA :: Voice Command Interpreter
 * =================================
 * Maps natural speech onto the SAME canonical slash commands the user could
 * type. This is what makes "wake word → message → it does what I say" work
 * even on the offline core: no model call, no round trip, one source of
 * truth (`plugins.run('/timer 300 …')` is identical to typing it).
 *
 * RULES (the reason it can ship):
 *   • CONSERVATIVE — only high-precision patterns match. Questions that are
 *     not code answers ("what is my name", "explain recursion", greetings)
 *     return null and go to the AI as conversation.
 *   • DEVICE-GUARDED — anything mentioning phone/mobile/device is left to
 *     js/ai/device-router.js (`open youtube on my phone` → /devices open).
 *     The interpreter never calls those phrases its own.
 *   • PURE — no imports, no DOM, no config. Fully unit-testable headless.
 *
 * @module voice/command-interpreter
 */

/** Words that mean "back off, this is a device command". */
const DEVICE_WORDS = /\b(phone|mobile|device|android|iphone|cell|handset)\b/i;

/**
 * Detect a request to OPEN AURA Live itself (`/screen`), optionally with a
 * follow-up prompt ("open the live screen and find the Save button").
 * Navigation is a page-level act, not a slash command, so it gets its own
 * tiny parser (still pure + deterministic; main.js does the redirect).
 * @param {string} text
 * @returns {{prompt?: string} | null}
 */
export function parseLiveNav(text) {
  const raw = String(text || '').replace(/[.!?]+$/, '').trim();
  if (!raw) return null;
  const t = raw.toLowerCase().replace(/\s+/g, ' ').trim();
  // Device phrases never navigate — device-router owns them.
  if (DEVICE_WORDS.test(t)) return null;
  // Match on the ORIGINAL text so the carried prompt keeps its casing.
  const m = /^(?:open|go to|take me to|show me|launch)\s+(?:the\s+)?(?:aura\s+)?live(?:\s+(?:screen|view|page|panel))?(?:\s+(?:for|to|and)\s+(.+))?$/i.exec(raw);
  if (!m) return null;
  const prompt = (m[1] || '').trim();
  return prompt ? { prompt } : {};
}

/* ── page navigation: EVERY aura page by voice, not just /screen ──────
 * Pure like parseLiveNav: returns {page, label, flag} or null; the caller
 * navigates (checking the Master Controls flag first). Only explicit
 * open/show/go-to phrasings match — questions ("what games can I play")
 * and bare nouns fall through to the normal interpreter / AI.
 * NOTE: the caller's chain must consult this BEFORE interpretSpokenCommand,
 * whose generic "/open X" catch would otherwise hijack "open games" into a
 * desktop-app launch. "phone" is deliberately NOT a noun here — device
 * phrases belong to device-router; say "companion" for the /phone page.
 */
const PAGE_VERB = '(?:open|go to|take me to|show me|launch|switch to|navigate to)';
const PAGE_DEFS = [
  { page: '/forge', label: 'Game Forge', flag: 'page.games',
    nouns: '(?:game\\s+forge|forge(?:\\s+(?:page|studio))?)' },
  { page: '/games', label: 'Game Studio', flag: 'page.games',
    nouns: '(?:game studio|arcade|games?)(?:\\s+(?:page|gallery|studio))?' },
  { page: '/models', label: '3D Models', flag: 'page.models3d',
    nouns: '(?:3-?d\\s+studio|3-?d\\s+models?|models?\\s+viewer|3-?d\\s+viewer|models)' },
  { page: '/osint', label: 'OSINT workspace', flag: 'page.osint',
    nouns: '(?:osint(?:\\s+(?:workspace|page|panel))?|investigation workspace)' },
  { page: '/db', label: 'Database manager', flag: 'page.db',
    nouns: '(?:database|db)(?:\\s+(?:page|manager))?' },
  { page: '/phone', label: 'Phone companion', flag: 'page.phone',
    nouns: 'companion(?:\\s+(?:app|page))?' },
  { page: '/controls', label: 'Master Controls', flag: null,
    nouns: '(?:master\\s+controls?|controls?(?:\\s+panel)?|control panel)' },
  { page: '/studio', label: 'Video Studio', flag: 'page.studio',
    nouns: '(?:studio|video\\s+studio|video\\s+page)' },
  { page: '/voice', label: 'Voice console', flag: 'page.voice',
    nouns: '(?:voice(?:\\s+(?:console|page|routines?))?|routines?(?:\\s+page)?)' },
  { page: '/dev', label: 'Developer page', flag: 'page.dev',
    nouns: '(?:dev|developer)(?:\\s+(?:console|page|tools))?' },
  // /chat and /ecosystem were the only dock pages missing from this list, so
  // "open the chat" and "open the ecosystem" fell through to the generic
  // "/open X" catch and tried to launch a desktop application. Every other
  // page had a voice entry; these two were discoverable only by clicking.
  { page: '/chat', label: 'Chat page', flag: null,
    nouns: '(?:chat|conversation)(?:\\s+(?:page|window|view))?' },
  { page: '/ecosystem', label: 'Ecosystem', flag: null,
    nouns: '(?:ecosystem|devices?)(?:\\s+(?:page|view))?' },
  { page: '/', label: 'Home', flag: null,
    nouns: '(?:home(?:\\s+page)?|main\\s+page)' },
];

/**
 * @param {string} text
 * @returns {{page:string, label:string, flag:string|null} | null}
 */
export function parsePageNav(text) {
  const raw = String(text || '').replace(/[.!?]+$/, '').trim();
  if (!raw) return null;
  const t = raw.toLowerCase().replace(/\s+/g, ' ').trim();
  if (DEVICE_WORDS.test(t)) return null;
  // Bare "home" / "take me home" (no page noun needed).
  if (/^(?:(?:take me|go|go back|navigate)\s+)?home$/.test(t)) {
    return { page: '/', label: 'Home', flag: null };
  }
  for (const p of PAGE_DEFS) {
    const re = new RegExp(`^${PAGE_VERB}\\s+(?:the\\s+)?(?:aura\\s+)?${p.nouns}$`);
    if (re.test(t)) return { page: p.page, label: p.label, flag: p.flag };
  }
  return null;
}

/* Pure intent helpers now live in core (layer 1) so plugins can use them
   without importing the voice layer. Re-exported here for compatibility. */
import { matchGameTemplate, extractGameIdea, inferOsintTarget } from '../core/intent-keywords.js';
export { matchGameTemplate, extractGameIdea, inferOsintTarget };

/* ── feature flags by voice ("turn off the games page") ───────────────
 * Pure: resolves to a /flag slash command or null. Same page nouns as
 * parsePageNav; device phrases stay with device-router ("phone" never
 * matches — say "companion"). Master Controls is protected server-side,
 * so "turn off controls" answers honestly ("locked") instead of working.
 */
const FLAG_NOUNS = [
  { id: 'games', rx: /^(?:the\s+|aura\s+)?(?:game studio|arcade|games?)(?:\s+(?:page|gallery|studio))?$/ },
  { id: 'models', rx: /^(?:the\s+|aura\s+)?(?:3-?d\s+studio|3-?d\s+models?|models?\s+viewer|3-?d\s+viewer|models)$/ },
  { id: 'osint', rx: /^(?:the\s+|aura\s+)?(?:osint(?:\s+(?:workspace|page|panel))?|investigation workspace)$/ },
  { id: 'db', rx: /^(?:the\s+|my\s+)?(?:database|db)(?:\s+(?:page|manager))?$/ },
  { id: 'phone', rx: /^(?:the\s+)?companion(?:\s+(?:app|page))?$/ },
  { id: 'dev', rx: /^(?:the\s+)?(?:dev|developer)(?:\s+(?:console|page|tools))?$/ },
  { id: 'live', rx: /^(?:the\s+|aura\s+)?live\s+(screen|view|page|panel)$/ },
  { id: 'controls', rx: /^(?:the\s+)?(?:master\s+controls?|controls?(?:\s+panel)?|control panel)$/ },
];

/**
 * @param {string} text
 * @returns {string|null} `/flag on|off <page>` or null
 */
export function parseFlagVoice(text) {
  const raw = String(text || '').replace(/[.!?]+$/, '').trim();
  if (!raw) return null;
  const t = raw.toLowerCase().replace(/\s+/g, ' ').trim();
  if (DEVICE_WORDS.test(t)) return null;
  const m = /^(?:turn|switch)\s+(on|off)\s+(.+)$/.exec(t)
    || /^(enable|disable)\s+(.+)$/.exec(t);
  if (!m) return null;
  const on = /^(on|enable)$/.test(m[1]);
  const noun = m[2].trim();
  for (const f of FLAG_NOUNS) {
    if (f.rx.test(noun)) return `/flag ${on ? 'on' : 'off'} ${f.id}`;
  }
  return null;
}

/* ── numbered choice follow-up ("say 1 or 2") ──────────────────────────
 * /bored, /music and /play arm a pending choice on the app; the follow-up
 * utterance ("one", "the second one", "cancel") is resolved here — pure,
 * so it's unit-testable without the UI stack.
 */
const CHOICE_WORDS = {
  one: 1, two: 2, three: 3, four: 4, five: 5,
  six: 6, seven: 7, eight: 8, nine: 9,
  first: 1, second: 2, third: 3, fourth: 4, fifth: 5,
  sixth: 6, seventh: 7, eighth: 8, ninth: 9,
};

/**
 * @param {string} text the follow-up utterance
 * @param {number} count how many options are armed (1–9)
 * @returns {{kind:'pick', index:number} | {kind:'cancel'} | null}
 */
export function parseChoice(text, count) {
  const n = Math.min(9, Math.max(0, Math.floor(Number(count) || 0)));
  if (!n) return null;
  const t = String(text || '').replace(/[.!?]+$/, '').replace(/\s+/g, ' ').trim().toLowerCase();
  if (!t) return null;
  if (/^(cancel|never\s?mind|none|stop|forget it|no thanks)$/.test(t)) return { kind: 'cancel' };
  let pick = null;
  const m1 = /^(?:number|option|choice)?\s*(one|two|three|four|five|six|seven|eight|nine|[1-9])$/.exec(t);
  if (m1) {
    const w = m1[1];
    pick = /^\d$/.test(w) ? parseInt(w, 10) : CHOICE_WORDS[w];
  } else {
    const m2 = /^(?:the\s+)?(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|one|[1-9](?:st|nd|rd|th)?)(?:\s+one)?$/.exec(t);
    if (m2) {
      const w = m2[1];
      pick = /^\d/.test(w) ? parseInt(w, 10) : CHOICE_WORDS[w];
    }
  }
  if (pick !== null && pick >= 1 && pick <= n) return { kind: 'pick', index: pick - 1 };
  return null;
}

/**
 * Interpret a natural-language utterance as a slash command.
 * @param {string} text
 * @returns {string|null} a slash command (`/timer 300 tea`) or null
 */
/**
 * Spoken video-production commands, kept separate from the router stage.
 *
 * The router decides what the *conversation* should do with a request. This
 * decides what the *studio page* should be told when the user is already
 * talking to NOVA and wants the board opened, a shot added, or the camera
 * rolling. They are deliberately different jobs, and mixing them is how voice
 * ends up either doing nothing or doing too much.
 *
 * @param {string} text
 * @returns {{cmd:string, args:object, say:string}|null}
 */
export function parseVideoVoice(text) {
  const raw = String(text || '').replace(/[.!?]+$/, '').trim();
  if (!raw) return null;
  const t = raw.toLowerCase().replace(/\s+/g, ' ').trim();

  const secs = (() => {
    // plural inside the alternation — see the same fix in ai/intent-router.js
    const d = /(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m)\b/i.exec(t);
    if (!d) return null;
    const n = parseFloat(d[1]);
    const v = Math.round(n * (/^m/.test(d[2].toLowerCase()) ? 60 : 1));
    return v >= 3 && v <= 900 ? v : null;
  })();
  // "start a video call" mentions a video and a start verb, which is exactly
  // the shape of openStudio. It is a call, not a board.
  if (/\bvideo ?(?:call|chat|conference|meeting)\b/.test(t)) return null;

  const topic = (() => {
    const m = /\b(?:about|on|covering|explaining)\s+([a-z0-9][^.,;!?]{2,80})/i.exec(raw);
    return m ? m[1].trim() : '';
  })();

  // stop first: "stop recording" must never be read as "start".
  if (/^(?:stop|end|finish|cut)\s+(?:the\s+)?(?:recording|record(?:ing)?|session|take)\b/.test(t)
      || /^that(?:'s| is) a wrap$/.test(t)) {
    return { cmd: 'stopRecording', args: {}, say: 'Stopping the recording.' };
  }

  // start the camera, rather than a board
  if (/^(?:start|begin|roll)\s+(?:the\s+)?(?:recording|camera|screen record)/
      .test(t) || /^record\s+(?:the\s+)?(?:screen|desktop|session)$/.test(t)
      || t === 'record') {
    return { cmd: 'startRecording', args: { seconds: secs }, say: 'Recording.' };
  }

  // a preview of the current board
  if (/^(?:preview|show me|play)\s+(?:the\s+)?(?:video|board|storyboard|it)$/.test(t)) {
    return { cmd: 'preview', args: {}, say: 'Previewing the board.' };
  }

  // export / render
  if (/^(?:export|render|save|download)\s+(?:the\s+)?(?:video|film|it|clip)$/.test(t)
      || /^(?:make|render)\s+(?:the\s+)?(?:mp4|webm)$/.test(t)) {
    return { cmd: 'render', args: {}, say: 'Rendering.' };
  }

  // add a shot to the board
  {
    const add = /^(?:add|insert|append|new)\s+(?:a\s+|an\s+|the\s+)?(?:shot|scene|slide|card)\b/
      .exec(t);
    if (add) {
      // Stop the title where the timing phrase starts: "a shot called sunset
      // for 10 seconds" is a shot called "sunset" that lasts ten seconds, not
      // a shot called "sunset for 10 seconds".
      const title = /(?:called|titled|named)\s+["']?(.+?)(?=["']|\s+(?:for|lasting|of|about)\s+(?:\d|the)|[.,;!?]|$)/i
        .exec(raw);
      const shown = title ? title[1].trim().slice(0, 80) : '';
      return {
        cmd: 'addScene',
        args: { title: shown, seconds: secs },
        say: shown ? `Adding a shot called ${shown}.` : 'Adding a shot.',
      };
    }
  }

  // make / open a board
  if (/\b(video|film|trailer|reel|storyboard|montage)\b/.test(t)
      && /\b(make|create|produce|build|generate|open|start|new)\b/.test(t)) {
    return {
      cmd: 'openStudio',
      args: { seconds: secs, topic },
      say: topic ? `Boarding a video about ${topic}.` : 'Opening the studio.',
    };
  }

  return null;
}

export function interpretSpokenCommand(text) {
  const raw = String(text || '').replace(/[.!?]+$/, '').trim();
  if (!raw) return null;
  const t = raw.toLowerCase().replace(/\s+/g, ' ').trim();

  // ── guards ──────────────────────────────────────────────────────────
  if (DEVICE_WORDS.test(t)) return null;          // device-router owns it
  if (/^(hey|ok|hi|yo|please)\s+(aura|nova|jarvis|computer)\b/.test(t)) {
    return null;                                   // stray wake word, no command
  }

  // ── help ────────────────────────────────────────────────────────────
  if (/^(help|\?|commands|list commands|what can you do)\b/.test(t)
      || t === 'help me') return '/help';

  // ── time / date ─────────────────────────────────────────────────────
  if (/\b(what time is it|current time|what's? the time|time now)\b/.test(t)
      || /\b(what day is it|what's? the date|todays? date|current date)\b/.test(t)
      || t === 'time' || t === 'date') return '/time';

  // ── timer (duration + optional label) ───────────────────────────────
  {
    const timerWord = /\b(timer|countdown|remind me|set (?:a |an )?timer|alert me)\b/.test(t);
    const dur = /(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b/i.exec(t);
    if (timerWord && dur) {
      const n = parseFloat(dur[1]);
      const unit = dur[2].toLowerCase();
      const secs = Math.round(n * (/^s/.test(unit) ? 1 : /^m/.test(unit) ? 60 : 3600));
      if (secs >= 1 && secs <= 86400) {
        // Label = the utterance with the timing words stripped away.
        let label = raw
          .replace(/^(please\s+|hey\s+|ok\s+)?(i want you to\s+)?/i, '')
          .replace(/\b(set|start|arm|begin)\s+(a|an|the)?\s*/gi, '')
          .replace(/\b(remind me|alert me|timer|countdown|reminder)\b/gi, '')
          .replace(/\b(?:for|in)\s+\d+(?:\.\d+)?\s*(?:seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b/gi, '')
          .replace(/\b\d+(?:\.\d+)?\s*(?:seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b/gi, '')
          .replace(/^\s*(to|so (?:that|i)|that i|and)\s+/i, '')
          .replace(/\s+/g, ' ').trim();
        if (!label || label.toLowerCase() === raw.toLowerCase()) label = 'Timer';
        return `/timer ${secs} ${label}`.trim();
      }
    }
  }

  // ── theme ───────────────────────────────────────────────────────────
  {
    const THEME_NAMES = {
      blue: 'blue', default: 'blue', cyan: 'blue',
      amber: 'amber', orange: 'amber', gold: 'amber', yellow: 'amber',
      crimson: 'crimson', red: 'crimson', rose: 'crimson',
      emerald: 'emerald', green: 'emerald', teal: 'emerald',
      violet: 'violet', purple: 'violet', indigo: 'violet', pink: 'violet',
    };
    if (/\b(theme|colour|color)\b/.test(t)) {
      const m = /\b(theme|colour|color)\s+(?:to\s+)?([a-z]+)\b/.exec(t)
             || /\b(?:change|switch|set)\s+(?:the\s+)?(?:theme\s+)?(?:to\s+)?(blue|amber|crimson|emerald|violet|purple|green|red|cyan|orange|pink|teal|gold|yellow|indigo|default)\b/.exec(t);
      if (m) {
        const name = THEME_NAMES[m[2] || m[1]];
        if (name) return `/theme ${name}`;
      }
      return '/theme';
    }
  }

  // ── camera (desktop webcam; phone camera is device-router's job) ─────
  if (/\b(?:turn on|enable|start|open)\s+(?:the\s+)?camera\b/.test(t)
      || t === 'camera on' || t === 'start camera') return '/camera on';
  if (/\b(?:turn off|disable|stop|close)\s+(?:the\s+)?camera\b/.test(t)
      || t === 'camera off' || t === 'stop camera') return '/camera off';

  // ── voice output ────────────────────────────────────────────────────
  if (/\b(mute yourself|mute your voice|stop talking|go silent)\b/.test(t)
      || t === 'mute yourself') return '/mute';
  if (/\b(unmute|speak again|talk again|start talking)\b/.test(t)
      || t === 'unmute') return '/unmute';
  if (t === 'listen' || t === 'start listening' || t === 'ok listen') return '/listen';

  // ── wake word toggle ────────────────────────────────────────────────
  if (/\bwake words?\b/.test(t) && /\b(?:off|disable|stop)\b/.test(t)) return '/wake off';
  if (/\bwake words?\b/.test(t) && /\b(?:on|enable|start)\b/.test(t)) return '/wake on';

  // ── memory / chat housekeeping ──────────────────────────────────────
  if (/\b(clear|wipe|reset)\s+(?:the\s+)?(?:chat|conversation|memory)\b/.test(t)
      || /\b(forget this conversation)\b/.test(t)) return '/clear';
  if (/\b(what do you remember|show (?:my )?memory|memory status)\b/.test(t)
      || t === 'memory') return '/memory';
  if (/\b(export|download)\s+(?:the\s+)?(?:conversation|chat|transcript)\b/.test(t)
      || t === 'export chat') return '/export';

  // ── database (backup snapshots, status) ─────────────────────────────
  {
    if (/^(?:please\s+)?(?:back\s*up|backup)\s+(?:the\s+|my\s+)?(database|db|data)$/.test(t)) {
      return '/db backup';
    }
    if (/^(?:database|db)\s+status$/.test(t)
        || /^how\s+big\s+is\s+(?:the\s+)?(database|db)$/.test(t)
        || /^(?:show|check|get)\s+(?:the\s+|my\s+)?(?:database|db)\s+(?:status|size|info)$/.test(t)) {
      return '/db status';
    }
  }

  // ── diagnostics ─────────────────────────────────────────────────────
  if (/\b(self[- ]?test|run diagnostics|system check|check the system)\b/.test(t)
      || t === 'selftest') return '/selftest';
  if (t === 'status' || /\b(system status|full status|run status)\b/.test(t)) return '/status';

  // ── search / live data ──────────────────────────────────────────────
  {
    const m = /\b(?:search(?: for)?|google|look up|lookup|find out about)\s+(.+)$/i.exec(t);
    if (m) return `/search ${m[1].trim()}`;
  }
  {
    const m = /\bweather\b(?:\s+(?:in|for)\s+(.+))?$/i.exec(raw);
    if (m) return `/weather ${(m[1] || '').trim()}`.trim();
  }
  // ── osint (reuse the workspace pipeline; scope gate still rules) ────
  {
    if (/^(?:osint|investigation)(?:\s+run)?\s+status$/.test(t)
        || /^(?:show|check|get)\s+(?:my\s+)?(?:osint|investigation)\s+(?:runs|status)$/.test(t)) {
      return '/osint status';
    }
    const v = /^(?:verify|fact[\s-]?check)\s+(.+)$/.exec(t);
    if (v && v[1].trim()) return `/osint verify ${v[1].trim()}`;
    const inv = /^(?:investigate|look into|dig into)\s+(.+)$/.exec(t)
      || /^(?:run\s+)?osint\s+on\s+(.+)$/.exec(t);
    if (inv && inv[1].trim()) {
      const tgt = inv[1].trim().replace(/^(the|a|an|my)\s+/, '');
      if (tgt) return `/osint ${tgt}`;
    }
  }

  if (/\btech news\b/.test(t)) return '/news tech';
  if (/\b(?:show me|what's|whats|get|read)\s+the\s+news\b/.test(t) || t === 'news' || t === 'news now') return '/news';

  // ── media ───────────────────────────────────────────────────────────
  if (/\b(play|pause|resume)\s+(?:the\s+)?music\b/.test(t)) return '/media play';
  if (/\b(next song|next track|skip)\b/.test(t)) return '/media next';
  if (/\b(previous song|previous track|back a song)\b/.test(t)) return '/media prev';
  if (/\bpause the (?:music|song|video)\b/.test(t)
      || /\bstop\s+(?:the\s+)?(music|song|playback)\b/.test(t)
      || /^(turn|switch)\s+off\s+(?:the\s+)?(music|song|playback)$/.test(t)) return '/media pause';
  if (/^(turn|switch)\s+on\s+(?:the\s+)?(music|song)$/.test(t)) return '/media play';

  // ── bored? entertainment options (numbered music / games menu) ──────
  if (/\b(i['\u2019]?m|i am)\s+(so\s+|really\s+|very\s+|feeling\s+|getting\s+)?bored\b/.test(t)
      || /\bthis is boring\b/.test(t)
      || /\bentertain me\b/.test(t)) return '/bored';

  // ── music: web players + direct song/playlist links ─────────────────
  // (runs AFTER the media block: bare "play music" stays /media play —
  // resume what's playing — while vague/new/specific asks go to /music.)
  {
    // "play X on spotify / youtube"
    const svc = /\bplay\s+(.{2,60}?)\s+on\s+(youtube|yt music|spotify)\b/i.exec(t);
    if (svc && svc[1].trim()) return `/music ${svc[1].trim()} on ${svc[2].trim()}`;
    // "open youtube music / spotify" (else the /open catch launches an app)
    const mo = /^(?:open|launch|start)\s+(?:the\s+)?(youtube music|yt music|spotify)(?:\s+(?:app|website))?$/.exec(t);
    if (mo) return `/music open ${/spotify/.test(mo[1]) ? 'spotify' : 'youtube'}`;
    // vague "put something on" → options card
    if (/\bplay\s+(some|me some)\s+music\b/.test(t)
        || /\bplay\s+[a-z]+\s+music\b/.test(t)
        || /\bplay\s+(?:me\s+)?a\s+song\b/.test(t)
        || /\b(put|stick|throw)\s+on\s+(some\s+)?music\b/.test(t)
        || /\b(wanna|want to)\s+(listen to|hear)\s+(some\s+)?music\b/.test(t)
        || /\blisten to\s+(some\s+)?music\b/.test(t)) return '/music';
    // specific track / playlist / artist
    const pl = /\bplay\s+(?:my\s+)?(.+?)\s+playlist\b/i.exec(t);
    if (pl && pl[1].trim() && !/^(?:a|the)$/.test(pl[1].trim())) {
      return `/music ${pl[1].trim()} playlist`;
    }
    const sg = /\bplay\s+(?:the\s+)?song\s+(.+)$/i.exec(t);
    if (sg && sg[1].trim()) return `/music ${sg[1].trim()}`;
    const by = /\bplay\s+(.+?)\s+by\s+(.+)$/i.exec(t);
    if (by && by[1].trim() && by[2].trim()
        && !/\bgames?\b/i.test(`${by[1]} ${by[2]}`)) {
      return `/music ${by[1].trim()} by ${by[2].trim()}`;
    }
  }

  // ── chat mini-games (rock-paper-scissors, guess, hangman…) ─────────
  // Sessions live server-side (/cap rps|guess|hangman|wordle|trivia); the
  // one-word continuations (guess 50, letter E…) only match exact shapes so
  // ordinary conversation ("guess what", "answer the door") never routes.
  {
    const rpsMove = /^(?:lets\s+play\s+|let us\s+play\s+|play\s+|throw\s+|choose\s+|i\s+(?:play|choose|pick)\s+)(rock|paper|scissors)$/.exec(t);
    if (rpsMove) return `/cap rps ${rpsMove[1]}`;
    if (/^(?:lets\s+play\s+|let us\s+play\s+)?rock[\s-]+paper[\s-]+scissors?(?:\s+game)?$/.test(t)) return '/cap rps';
    if (/^(?:play\s+)?(guess the number|number guessing|guessing game|guess)$/.test(t)
        || /\bplay\s+(?:a\s+)?(?:number\s+)?guessing\s+game\b/.test(t)) return '/cap guess';
    const gnum = /^guess\s+(\d{1,4})$/.exec(t);
    if (gnum) return `/cap guess ${gnum[1]}`;
    if (/^(hangman|play hangman|lets play hangman)$/.test(t)) return '/cap hangman';
    const let1 = /^letter\s+([a-z])$/.exec(t);
    if (let1) return `/cap hangman ${let1[1]}`;
    if (/^(wordle|play wordle|lets play wordle)$/.test(t)) return '/cap wordle';
    const w5 = /^word\s+([a-z]{5})$/.exec(t);
    if (w5) return `/cap wordle ${w5[1]}`;
    if (/^(trivia|play trivia|lets play trivia|quiz me)$/.test(t)) return '/cap trivia';
    const ans = /^answer\s+(true|false|yes|no|t|f)$/.exec(t);
    if (ans) return `/cap trivia ${ans[1]}`;
  }

  // ── Game Forge: big asks go to the real pipeline ────────────────────
  // Studio handles tiny arcade ideas (snake, pong). Forge handles anything
  // that needs planning: first-person, 3D, levels, physics, "build me a full
  // game". Explicit "forge" words always win; the heavy-idea check needs the
  // word "game" so ordinary conversation is never hijacked.
  {
    const FORGE_HEAVY = /\b(first[\s-]?person|third[\s-]?person|3d|three\.?js|webgl|fps|puzzle|rpg|platform(er|ing)?|jump|multi[\s-]?level|levels|physics|roguelike|survival|horror|stealth|time[\s-]?loop|echo|ghost|raycast|open[\s-]?world|mechanics)\b/;

    if (/^(?:(?:open|show|use|start)\s+)?(?:the\s+)?(?:game\s+)?forge$/.test(t)
        || /^(?:game\s+)?forge\s+(?:status|list|help)$/.test(t)) {
      return '/forge';
    }
    if (/^(?:game\s+)?forge\s+(?:undo|revert)(?:\s+(?:the\s+)?(?:last\s+)?(?:change|edit))?$/.test(t)
        || /^undo\s+(?:the\s+)?(?:last\s+)?change\s+(?:in|on)\s+(?:the\s+)?forge(?:\s+game)?$/.test(t)) {
      return '/forge undo';
    }
    if (/^(?:game\s+)?forge\s+export$/.test(t)
        || /^export\s+(?:the\s+)?forge(?:\s+game)?$/.test(t)) {
      return '/forge export';
    }
    if (/^(?:game\s+)?forge\s+(?:demo|echo)$/.test(t)
        || /^build\s+(?:the\s+)?echo\s+(?:demo|game)$/.test(t)) {
      return '/forge demo';
    }
    const fe = /^(?:game\s+)?forge\s+(?:edit|change|modify)\s+(.+)$/.exec(t);
    if (fe) return `/forge edit ${fe[1].trim()}`;
    const fg = /^(?:game\s+)?forge\s+(?:the|my)\s+game\s+(.+)$/.exec(t);
    if (fg) return `/forge edit ${fg[1].trim()}`;
    const fc = /^(?:game\s+)?forge\s+(.+)$/.exec(t);
    if (fc && !/^(status|list|help|undo|export|demo)$/.test(fc[1].trim())) {
      const idea = fc[1].trim();
      // "forge a sword" is not a game request; only treat it as one when the
      // phrase actually describes a game (or is long enough to be an idea).
      if (/\bgames?\b/.test(idea) || idea.split(/\s+/).length > 3) {
        return `/forge ${idea}`;
      }
    }

    const cvf = /^(?:please\s+)?(?:can you\s+|could you\s+)?(?:create|make|build|generate|design)\s+(.+)$/.exec(t);
    if (cvf && /\bgames?\b/.test(cvf[1])) {
      const idea = cvf[1].replace(/^(?:me|us)\s+/, '').trim();
      const heavy = FORGE_HEAVY.test(cvf[1])
        || /\b(full|proper|real|big|complex|serious)\s+games?\b/.test(cvf[1])
        || (idea && idea.split(/\s+/).length > 6);
      if (heavy && idea) return `/forge ${idea}`;
    }
    if (/^(?:i\s+(?:want|wanna|would\s+like)\s+to\s+)?make\s+a\s+(?:proper|real|full|big)\s+game\b/.test(t)) {
      return '/forge';
    }
  }

  // ── Game Studio: play a built-in, or create/generate ────────────────
  // "play snake" finds-or-builds instantly; create/make/build/generate
  // routes to /gamegen (instant template when recognised, AI generation
  // otherwise). Requires the word "game" or a known template — "make me a
  // sandwich" stays conversation.
  {
    if (/\bsurprise me\b.{0,20}\bgames?\b/.test(t)
        || /\b(give me|start|play|make me)\s+(a\s+)?(random|any)\s+games?\b/.test(t)) {
      if (!/^(what|which|how|are|is|do|any)\b/.test(t)) return '/gamegen surprise';
    }
    const cv = /^(?:please\s+)?(?:can you\s+|could you\s+)?(?:create|make|build|generate)\s+(.+)$/.exec(t);
    if (cv && (/\bgames?\b/.test(cv[1]) || matchGameTemplate(cv[1]))) {
      const idea = extractGameIdea(t);
      return idea ? `/gamegen ${idea}` : '/gamegen';
    }
    const pg = /^play\s+(.+)$/.exec(t);
    if (pg && matchGameTemplate(pg[1])) return `/play ${pg[1].trim()}`;
  }

  // ── volume ──────────────────────────────────────────────────────────
  {
    const m = /\bvolume\s+(?:to\s+)?(up|down|mute|max|\d{1,3})\b/i.exec(t);
    if (m) {
      const v = m[1].toLowerCase();
      if (v === 'max') return '/volume 100';
      if (/^\d+$/.test(v)) return `/volume ${Math.min(100, parseInt(v, 10))}`;
      return `/volume ${v}`;
    }
    const m2 = /\b(?:set|turn|put|change)\s+(?:the\s+)?volume\s+(?:to\s+)?(\d{1,3})\b/i.exec(t);
    if (m2) return `/volume ${Math.min(100, parseInt(m2[1], 10))}`;
  }

  // ── screenshot / capture ────────────────────────────────────────────
  if (/\b(take\s+)?(a\s+)?screenshot\b/.test(t) || t === 'capture the screen') return '/screen';

  // ── apps ────────────────────────────────────────────────────────────
  if (/\b(list|show|what)\b.*\b(apps|applications)\b/.test(t) || t === 'apps') return '/apps';

  // ── demo deck ───────────────────────────────────────────────────────
  if (/\b(demo deck|showcase deck|run the demo|make the demo|create the demo)\b/.test(t)
      || t === 'demo') return '/demo';

  // ── say ─────────────────────────────────────────────────────────────
  {
    const m = /^(?:say|speak|read out loud|read aloud)\s+(.+)$/i.exec(t);
    if (m) return `/say ${m[1].trim()}`;
  }

  // ── play a game ("i want to play a game") ────────────────────────
  {
    if (!/\b(?:music|song|songs|video|videos|movie|movies|audio|playlist|album|track|thrones)\b/i.test(t)) {
      if (/\b(?:wanna|want to|would like to|feel like)\b.{0,30}?\bplay(?:ing)?\b.{0,25}?\bgames?\b/i.test(t)
        || /^\s*play\s+(?:a|some)\s+games?\b/i.test(t)
        || /\bwhat\b.{0,15}?\bgames?\b.{0,15}?\b(?:can|do|should)\s+i\s+play\b/i.test(t)
        || /\bwhich\b.{0,15}?\bgames?\b.{0,20}?(?:have|installed|got)\b/i.test(t)) {
        return '/play';
      }
    }
  }

  // ── 3D model ("create a model of X", "build me a 3d model of Y") ───
  {
    if (!/^\s*(how|what|why|when|where|explain|tell me)\b/i.test(t)
        && !/\b(?:role|fashion|glamou?r|runway)\s+model\b/i.test(t)) {
      const m3 = /\b(?:create|make|build|generate)\b.{0,30}?\b3-?d\s+models?\b\s*(?:of\s+)?(.+)$/i.exec(t)
        || /\b(?:create|make|build|generate)\b\s+(?:me\s+)?an?\s+model\s+of\s+(.+)$/i.exec(t);
      if (m3) {
        const q = m3[1].trim().replace(/\?+$/, '').trim();
        if (q) return `/3d ${q}`;
      }
    }
  }

  // ── my 3d models (list what the studio built) ───────────────────────
  {
    if (/^(?:list|show)\s+(?:my\s+)?3-?d\s+models?$/.test(t)
        || /^my\s+3-?d\s+models?$/.test(t)
        || /^what\s+3-?d\s+models?\s+do\s+i\s+have$/.test(t)
        || /^3-?d\s+models?\s+list$/.test(t)) return '/3d list';
  }

  // ── open an app / URL (desktop — device words already guarded) ──────
  {
    const m = /^(?:open|launch|start)\s+(?:the\s+|an?\s+)?(.+)$/i.exec(t);
    if (m) {
      const target = m[1].trim();
      // Never hijack: asking about something ≠ opening it.
      if (/^(what|why|how|tell|explain)\b/.test(target)) return null;
      return `/open ${target}`;
    }
  }

  // ── screen actions ──────────────────────────────────────────────────
  {
    const m = /^(?:do|execute|run)\s+(?:this\s+)?(.+)$/i.exec(t);
    if (m) return `/do ${m[1].trim()}`;
  }

  return null;
}

/* ─────────────────────────────────────────────────────────────────────
 * /screen (AURA Live) prompt classifier
 *
 * Says what a prompt should DO on the live page, automatically:
 *   • questions about the screen  → ASK view (vision answer)
 *   • "find X" / "locate X"       → FIND view (grid + reticle)
 *   • share / stop                → LIVE view buttons
 *   • action requests             → ACT view, **agent loop by default** —
 *                                   the prompt is given straight to TaskAgent
 *                                   (arm + per-step confirm still required)
 * Returned shape: {kind, query?, mode?, action?}
 * ──────────────────────────────────────────────────────────────────── */
const VOICE_VERBS = /\b(?:open|launch|start|close|save|click|type|press|scroll|send|message|create|make|build|minimi[sz]e|switch|cancel|delete|rename|copy|paste|select|drag|double[ -]?click|right[ -]?click|go (?:to|back)|refresh|maximi[sz]e)\b/i;
const QUESTION_STARTERS = /^(?:what|why|how|who|where|when|which|is|are|am|does|do you|can you see|should i|explain|summari[sz]e|describe|tell me about|what'?s|whats)\b/i;

/**
 * @param {string} text
 * @returns {{kind:string, query?:string, mode?:string, action?:string} | null}
 */
export function classifyLivePrompt(text) {
  const raw = String(text || '').replace(/[.!?]+$/, '').trim();
  if (!raw) return null;
  const t = raw.toLowerCase().replace(/\s+/g, ' ').trim();

  // Explicit slash commands are routed by the existing omni map.
  if (t.startsWith('/')) return { kind: 'command', query: raw };

  // Device phrases (phone/device...) belong to the main app's device-router,
  // never to desktop automation. Return null → the caller's default (ASK).
  if (DEVICE_WORDS.test(t)) return null;

  // Share / stop — the two most spoken things on this page.
  if (/\b(?:share|start sharing|begin sharing)\b/.test(t)) return { kind: 'live', action: 'start' };
  if (/\b(?:stop sharing|stop the share|end the share)\b/.test(t)) return { kind: 'live', action: 'stop' };

  // Arm / disarm automation by voice.
  if (/\b(?:arm|enable)\s+(?:the\s+)?automation\b/.test(t)) return { kind: 'command', query: '/automation arm' };
  if (/\b(?:disarm|disable)\s+(?:the\s+)?automation\b/.test(t)) return { kind: 'command', query: '/automation disarm' };

  // Find / locate a UI element (matched on the ORIGINAL casing).
  {
    const m = /\b(?:find|locate|look for|where'?s|where is)\s+(?:the\s+)?(.+)$/i.exec(raw);
    if (m) {
      const q = m[1].trim();
      // "where is my phone" is a device command — device-router wins.
      if (DEVICE_WORDS.test(q)) return null;
      return { kind: 'find', query: q };
    }
  }

  // Question about the screen → ASK.
  if (QUESTION_STARTERS.test(t) && /\b(screen|page|window|tab|error|text|button|app|what is this|what am i looking at|i see|shows?)\b/.test(t)) {
    return { kind: 'ask', query: raw };
  }
  if (/\b(?:explain|summari[sz]e|describe|what (?:does|is) this|tell me about)\b/.test(t)) {
    return { kind: 'ask', query: raw };
  }

  // Action request → ACT. The agent LOOP is the default (that's the point:
  // "just do what I say"); one-shot stays available for single verbs.
  if (VOICE_VERBS.test(t)) {
    const single = /\b(?:click|type|press|scroll|double[ -]?click|right[ -]?click)\b/.test(t)
      && !/\b(?:and|then|open .* then|message|create|make)\b/.test(t);
    return { kind: 'act', query: raw, mode: single ? 'do' : 'task' };
  }

  // Everything else goes to ASK (the live page's chat).
  return { kind: 'ask', query: raw };
}

export default { interpretSpokenCommand, classifyLivePrompt, parseLiveNav, parsePageNav, parseChoice, parseFlagVoice, matchGameTemplate, extractGameIdea, inferOsintTarget };
