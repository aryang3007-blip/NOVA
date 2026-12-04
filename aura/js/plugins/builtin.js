/**
 * AURA :: Built-in Plugins
 * ------------------------
 * Every one of these is registered through the SAME public PluginRegistry API
 * a third-party plugin would use. Nothing here is special-cased in core.
 * This is the proof that the plugin path actually works.
 */

import { dbFetch } from '../core/db-token.js';
import { bus, EV } from '../core/bus.js';
import { state } from '../core/state.js';
import { config } from '../core/config.js';
import { evaluateMath, convertUnits, formatNumber } from '../ai/local-core.js';
import { liveData } from '../realtime/live-data.js';
import { matchGameTemplate, inferOsintTarget } from '../core/intent-keywords.js';

export function registerBuiltins(registry, ctx) {
  const { ai, vision, voice, avatar, audio, ui } = ctx;

  /* ── help ──────────────────────────────────────────────────────── */
  registry.register({
    id: 'help', name: 'Help', description: 'Lists every available command.',
    commands: [{
      name: 'help', aliases: ['commands', '?'], usage: '/help',
      help: 'Show all commands',
      run: async (_args, c) => {
        const cmds = registry.listCommands();
        const lines = cmds.map(x => `\`${x.usage}\` — ${x.help}`).join('\n');
        return `**AURA COMMAND REGISTRY** (${cmds.length} commands from ${registry.plugins.size} plugins)\n\n${lines}\n\n_Gestures:_ wave → greeting · open palm → listen · thumbs up → confirm · peace → chat · point → highlight`;
      },
    }],
  });

  /* ── motd / about — version + management page shortcuts ─────────── */
  registry.register({
    id: 'motd', name: 'About', description: 'Version, build info and management pages.',
    commands: [{
      name: 'motd', aliases: ['about', 'info', 'version'], usage: '/motd',
      help: 'Version, build + management page shortcuts',
      run: async (_a, c) => {
        let ver = null, st = null;
        try {
          ver = await (await fetch('/api/version', { cache: 'no-store' })).json();
        } catch { /* offline-serving from the page; honest below */ }
        try {
          st = await (await fetch('/api/status', { cache: 'no-store' })).json();
        } catch { /* same */ }
        const v = (ver && ver.ok) ? `**NOVA v${ver.version}** — ${ver.codename || ''} (${ver.date || '—'})` : '**NOVA** — version endpoint unreachable';
        const bridge = st ? (st.actionsEnabled ? '🟢 actions enabled' : '🟡 actions off (`--allow-actions`)') : '🟡 server off';
        const os = st?.os ? ` · ${st.os}` : '';
        // Phone status broadcast: whatever the bridge says about paired
        // devices is always in /motd — one canonical source, never faked.
        let devLine = '';
        try {
          const A = c.ui?.actions;
          if (A?.available) {
            const d = await A.deviceList();
            const devs = d?.devices || [];
            devLine = devs.length
              ? devs.map(x => `• 📱 **${x.name}** \`${x.id}\` — ${x.status === 'connected' ? '🟢 connected' : '⚪ offline'}`
                  + (x.battery != null ? ` · battery ${x.battery}%` : '')
                  + (x.latencyMs != null ? ` · ${x.latencyMs}ms` : '')).join('\n')
              : '• 📱 No device paired — `/devices pair` to connect your phone.';
          } else {
            devLine = '• 📱 Device bridge offline (restart with `--allow-actions`)';
          }
        } catch {
          devLine = '• 📱 Device status unavailable';
        }
        return `${v}\n\n_${bridge}${os}_\n\n${devLine}\n\n` +
          `• \`/controls\` — Master Controls (features on/off)\n` +
          `• \`/db\` — Database manager (settings, budget, usage, backup)\n` +
          `• \`/dev\` — this build's release notes\n` +
          `• \`/help\` — every chat command`;
      },
    }],
  });

  /* ── ping — server round trip + subsystem health ────────────────── */
  registry.register({
    id: 'ping', name: 'Ping', description: 'Round-trip latency and subsystem health.',
    commands: [{
      name: 'dev', aliases: ['devconsole', 'trace'], usage: '/dev',
      help: 'Developer console — how AURA is thinking',
      run: async (args, c) => {
        // The dock entry for this panel is gone (the dock is panels people
        // use constantly; this one is for debugging). /dev is the way in.
        c?.ui?.openPanel?.('devconsole');
        return '⌬ **Developer console opened.** Every routing decision, tool '
          + 'call and model hop is traced here — use the panel on the left, '
          + 'or run `/why <message>` to see how one message would be routed.';
      },
    },
    {
      name: 'ping', aliases: ['health'], usage: '/ping',
      help: 'Server round-trip latency + subsystem health',
      run: async () => {
        const t0 = performance.now();
        try {
          const r = await fetch('/api/health', { cache: 'no-store' });
          const ms = Math.round(performance.now() - t0);
          const j = await r.json();
          const svc = j?.services || {};
          const line = (k, v) => `• ${k}: ${v?.status || '?'}`;
          return `**PONG** — ${ms} ms (HTTP ${r.status})\n\n`
            + ['core', 'ollama', 'wake', 'stt', 'tts', 'vision', 'devices', 'docgen']
                .filter(k => svc[k]).map(k => line(k, svc[k])).join('\n')
            + `\n\n_uptime ${Math.round((j?.uptime || 0) / 60)} min_`;
        } catch (e) {
          return `⚠ No server: ${e.message}. Start it with \`python server/serve.py\`.`;
        }
      },
    }],
  });

  /* ── clock ─────────────────────────────────────────────────────── */
  registry.register({
    id: 'clock', name: 'Clock', description: 'Time, date and timers.',
    commands: [
      {
        name: 'time', usage: '/time', help: 'Current time and date',
        run: async () => {
          const n = new Date();
          return `**${n.toLocaleTimeString()}** — ${n.toLocaleDateString(undefined, { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })}\nTimezone: ${Intl.DateTimeFormat().resolvedOptions().timeZone}`;
        },
      },
      {
        name: 'timer', usage: '/timer <seconds> [label]', help: 'Set a countdown that really fires (and buzzes your phone)',
        run: async (args, c) => {
          const m = /^(\d+)\s*(.*)$/.exec(args.trim());
          if (!m) return 'Usage: `/timer 60 tea`';
          const secs = parseInt(m[1], 10);
          if (secs < 1 || secs > 86400) return 'Pick a duration between 1 second and 24 hours.';
          const label = m[2] || 'Timer';
          setTimeout(() => {
            bus.emit(EV.UI_TOAST, { type: 'success', text: `⏰ ${label} — time's up!`, duration: 8000 });
            audio?.sfx('confirm');
            voice?.output?.speak(`${label} complete.`);
            // Timer → phone notify: when the countdown fires, the paired
            // phone is buzzed AND notified (same canonical device command;
            // fail-silent when no bridge/device — the timer itself is real).
            const A = c.ui?.actions;
            if (A?.available) {
              A.deviceCommand('notify', `⏰ ${label} — time's up!`)
                .then((r) => {
                  if (r?.ok) {
                    A.deviceCommand('vibrate', '400').catch(() => {});
                    bus.emit(EV.UI_TOAST, { type: 'info', text: '📱 Phone notified.' });
                  }
                })
                .catch(() => {});
            }
          }, secs * 1000);
          return `⏱ Timer armed: **${secs}s** (${label}). I'll announce it out loud — and buzz your phone.`;
        },
      },
    ],
    context: () => `Current time is ${new Date().toLocaleTimeString()}.`,
  });

  /* ── calculator ────────────────────────────────────────────────── */
  registry.register({
    id: 'calc', name: 'Calculator', description: 'Real expression evaluator and unit converter.',
    commands: [
      {
        name: 'calc', aliases: ['math', '='], usage: '/calc <expression>', help: 'Evaluate math (sqrt, sin, ^, !, pi…)',
        run: async (args) => {
          if (!args) return 'Usage: `/calc (2+3)*sqrt(16)`';
          try { return `\`${args}\` = **${formatNumber(evaluateMath(args))}**`; }
          catch (e) { return `⚠ ${e.message}`; }
        },
      },
      {
        name: 'convert', usage: '/convert <n> <from> <to>', help: 'Convert units (km, lb, °C, GB, mph…)',
        run: async (args) => {
          const p = args.trim().split(/\s+/);
          if (p.length < 3) return 'Usage: `/convert 10 km miles`';
          const v = parseFloat(p[0]);
          if (!Number.isFinite(v)) return 'First argument must be a number.';
          const r = convertUnits(v, p[1], p.slice(2).join(' ').replace(/^(to|in)\s+/, ''));
          return r ? `**${r.text}**` : `I can't convert ${p[1]} → ${p[2]}. Supported: length, mass, time, data, speed, area, volume, temperature.`;
        },
      },
    ],
  });

  /* ── vision ────────────────────────────────────────────────────── */
  registry.register({
    id: 'vision', name: 'Vision', description: 'Camera control and scene description.',
    commands: [
      {
        name: 'see', aliases: ['look', 'scene'], usage: '/see', help: 'Describe what the camera sees right now',
        run: async () => {
          if (!state.get('cameraActive')) return 'Camera is offline. Run `/camera on` first.';
          const s = vision.publishScene();
          return s.description || 'Nothing detected in the current frame.';
        },
      },
      {
        name: 'camera', usage: '/camera on|off', help: 'Toggle the webcam',
        run: async (args) => {
          const on = /on|start|enable/i.test(args) || (!args && !state.get('cameraActive'));
          if (on) {
            await ui.enableVision();
            return 'Camera online. Hand and face tracking active.';
          }
          vision.disable();
          return 'Camera offline.';
        },
      },
      {
        name: 'objects', usage: '/objects on|off', help: 'Toggle object detection (heavier model)',
        run: async (args) => {
          const on = /on|start|enable/i.test(args) || (!args && !state.get('objectsActive'));
          if (on) {
            if (!state.get('cameraActive')) await ui.enableVision();
            await vision.loadObjects();
            config.set('objectDetection', true);
            return 'Object detection online — EfficientDet-Lite0, 80 COCO classes.';
          }
          await vision.unloadObjects();
          config.set('objectDetection', false);
          return 'Object detection disabled.';
        },
      },
      {
        name: 'look', aliases: ['see', 'whatdoyousee'], usage: '/look [question]',
        help: 'Send the camera frame to a vision model and ask about it',
        run: async (args, c) => {
          if (!state.get('cameraActive')) {
            return 'The camera is off. Turn it on in the VISION panel, then `/look` again.';
          }
          const frame = vision.snapshot();
          if (!frame) return 'No video frame available yet — give the camera a moment.';
          c.ui?.setCaption?.('Looking…');
          const r = await c.ai.askAboutImage(args || '', frame);
          // On success the answer streams in; only report failures here.
          return r.ok ? null : r.message;
        },
      },
      {
        name: 'snapshot', usage: '/snapshot', help: 'Capture the current frame with overlays',
        run: async () => {
          const url = vision.snapshot();
          if (!url) return 'No video frame available — is the camera on?';
          const a = document.createElement('a');
          a.href = url;
          a.download = `aura-snapshot-${Date.now()}.png`;
          a.click();
          return 'Snapshot captured and downloaded.';
        },
      },
    ],
    context: () => {
      if (!state.get('cameraActive')) return 'Camera is currently OFF.';
      const s = vision.describeScene();
      return s.description;
    },
  });

  /* ── voice ─────────────────────────────────────────────────────── */
  registry.register({
    id: 'voice', name: 'Voice', description: 'Speech input/output control.',
    commands: [
      {
        name: 'say', usage: '/say <text>', help: 'Speak text aloud',
        run: async (args) => {
          if (!args) return 'Usage: `/say Hello Commander`';
          voice.output.speak(args);
          return `🔊 Speaking: "${args}"`;
        },
      },
      {
        name: 'mute', usage: '/mute', help: 'Disable speech output',
        run: async () => { config.set('ttsEnabled', false); voice.output.cancel('mute'); ui.syncToggles(); return 'Voice output muted.'; },
      },
      {
        name: 'unmute', usage: '/unmute', help: 'Enable speech output',
        run: async () => { config.set('ttsEnabled', true); ui.syncToggles(); return 'Voice output enabled.'; },
      },
      {
        name: 'listen', usage: '/listen', help: 'Start speech recognition',
        run: async () => {
          if (!voice.input.supported) return `⚠ ${voice.input.unsupportedReason}`;
          const ok = await voice.input.start('command');
          return ok ? 'Listening…' : '⚠ Could not start the microphone — see the toast for why.';
        },
      },
      {
        name: 'voices', usage: '/voices', help: 'List available TTS voices',
        run: async () => {
          const vs = voice.output.listVoices();
          if (!vs.length) return 'No TTS voices reported by this browser yet — try again in a moment.';
          const cur = voice.output.pickVoice();
          return `**${vs.length} voices available** (current: ${cur?.name || 'default'})\n\n` +
            vs.slice(0, 25).map(v => `• ${v.name} — ${v.lang}${v.default ? ' (default)' : ''}`).join('\n');
        },
      },
      {
        name: 'wake', usage: '/wake on|off', help: 'Toggle wake-word listening',
        run: async (args) => {
          const on = /on|enable/i.test(args) || (!args && !state.get('wakeWordActive'));
          return ui.setWakeWord(on);
        },
      },
    ],
  });

  /* ── system ────────────────────────────────────────────────────── */
  registry.register({
    id: 'system', name: 'System', description: 'Diagnostics, memory, theme, AI core.',
    commands: [
      {
        name: 'status', aliases: ['diag', 'sys'], usage: '/status', help: 'Full system diagnostic',
        run: async () => {
          const s = state.get();
          const line = (k, v, ok) => `${ok ? '🟢' : '⚪'} **${k}** — ${v}`;
          return `**AURA SYSTEM DIAGNOSTIC**\n\n` + [
            line('AI Core', `${ai.providerLabel}${s.aiModel ? ` · ${s.aiModel}` : ''}`, true),
            line('Camera', s.cameraActive ? 'online' : 'offline', s.cameraActive),
            line('Hand tracking', s.handsActive ? `online · ${s.handCount} hand(s)` : 'not loaded', s.handsActive),
            line('Face tracking', s.faceActive ? `online · ${s.faceCount} face(s)` : 'not loaded', s.faceActive),
            line('Object detection', s.objectsActive ? `online · ${s.objectCount} object(s)` : 'off', s.objectsActive),
            line('Vision FPS', `${s.visionFps}`, s.visionFps > 0),
            line('Speech input', s.sttSupported ? (s.sttActive ? 'listening' : 'ready') : 'unsupported in this browser', s.sttSupported),
            line('Speech output', s.ttsSupported ? (config.get('ttsEnabled') ? 'enabled' : 'muted') : 'unsupported', s.ttsSupported && config.get('ttsEnabled')),
            line('Wake word', s.wakeWordActive ? `active ("${config.get('wakeWord')}")` : 'off', s.wakeWordActive),
            line('Avatar', `${s.avatarMode.toUpperCase()} · ${s.fps} FPS · ${s.avatarEmotion}`, true),
            line('Audio engine', audio?.running ? 'running' : 'idle', !!audio?.running),
            line('AR', s.arMode ? 'active' : 'inactive', s.arMode),
            line('Memory', `${ai.memory.all().length} messages`, true),
            line('Plugins', `${registry.plugins.size} loaded · ${registry.listCommands().length} commands`, true),
          ].join('\n');
        },
      },
      {
        name: 'clear', aliases: ['reset'], usage: '/clear', help: 'Wipe conversation memory',
        run: async () => { ai.clear(); ui.clearTranscript(); return 'Memory cleared.'; },
      },
      {
        name: 'memory', usage: '/memory', help: 'Show what I remember',
        run: async () => {
          const msgs = ai.memory.all();
          const facts = ai.memory.facts;
          const factStr = Object.keys(facts).length ? Object.entries(facts).map(([k, v]) => `• ${k}: ${v}`).join('\n') : '• (none yet)';
          return `**MEMORY STATE**\n\nRetained messages: ${msgs.length} (rolling window: ${config.get('memoryTurns')} turns)\n\n**Facts:**\n${factStr}\n\n**Recent:**\n${msgs.slice(-6).map(m => `${m.role === 'user' ? '👤' : '🤖'} ${m.content.slice(0, 80)}${m.content.length > 80 ? '…' : ''}`).join('\n') || '(empty)'}`;
        },
      },
      {
        name: 'export', usage: '/export', help: 'Download the conversation as a text file',
        run: async () => {
          const text = ai.memory.export();
          if (!text) return 'Nothing to export yet.';
          const blob = new Blob([`AURA CONVERSATION LOG\n${new Date().toISOString()}\n\n${text}`], { type: 'text/plain' });
          const a = document.createElement('a');
          a.href = URL.createObjectURL(blob);
          a.download = `aura-log-${Date.now()}.txt`;
          a.click();
          setTimeout(() => URL.revokeObjectURL(a.href), 4000);
          return 'Conversation exported.';
        },
      },
      {
        name: 'theme', usage: '/theme [name]', help: 'Switch theme (blue, amber, crimson, emerald, violet)',
        run: async (args) => {
          const themes = ui.themeNames();
          if (!args) { const t = ui.cycleTheme(); return `Theme → **${t}**. Available: ${themes.join(', ')}`; }
          const want = args.trim().toLowerCase();
          const found = themes.find(t => t.includes(want));
          if (!found) return `Unknown theme. Available: ${themes.join(', ')}`;
          ui.setTheme(found);
          return `Theme → **${found}**`;
        },
      },
      {
        name: 'provider', aliases: ['ai'], usage: '/provider [name]', help: 'Show or switch the AI backend',
        run: async (args) => {
          if (!args) {
            return `**Active AI core:** ${ai.providerLabel}${state.get('aiModel') ? ` · ${state.get('aiModel')}` : ''}\n\n` +
              `Available: local, openai, anthropic, gemini, groq, openrouter, ollama\n` +
              `Set keys in **Settings → AI Core**, or use \`/provider ollama\`.`;
          }
          const want = args.trim().toLowerCase();
          config.set('provider', want);
          await ai.resolve();
          return `AI core → **${ai.providerLabel}**${state.get('aiModel') ? ` · ${state.get('aiModel')}` : ''}`;
        },
      },
      {
        name: 'plugins', usage: '/plugins', help: 'List loaded plugins',
        run: async () => {
          const list = registry.list();
          return `**${list.length} PLUGINS LOADED**\n\n` + list.map(p =>
            `**${p.name}** \`${p.id}\` — ${p.description}${p.commands.length ? `\n   ↳ ${p.commands.map(c => '/' + c.name).join(', ')}` : ''}`
          ).join('\n\n');
        },
      },
      {
        name: 'selftest', usage: '/selftest', help: 'Run live subsystem checks',
        run: async () => ui.runSelfTest(),
      },
    ],
  });

  /* ── demo deck — canned 5 slides, zero model calls ─────────────────
   * For the competition / a quick showcase: /demo builds a REAL pptx
   * straight from a fixed spec. No language model is consulted, so it
   * works on a stage with no internet, no API key, no Ollama pull.
   * Honest about that on the slide and in the transcript. */
  registry.register({
    id: 'demo', name: 'Demo Deck', description: 'Instant canned 5-slide AURA showcase deck (no model needed).',
    commands: [{
      name: 'demo', aliases: ['demodeck', 'showcase'], usage: '/demo',
      help: 'Build a canned 5-slide AURA showcase deck — no model, works offline',
      run: async (_args, c) => {
        const A = c.ui?.actions;
        if (!A?.available) return '⚠ No action bridge. Restart with `python serve.py --allow-actions`.';
        const caps = await A.docCapabilities();
        if (!caps?.pptx) {
          return '⚠ PowerPoint generation needs python-pptx on the server:\n```\npip install python-pptx\n```';
        }
        const spec = {
          title: 'AURA — Live Demo',
          subtitle: 'Five slides, zero model calls — built by the deterministic demo template.',
          slides: [
            { kind: 'title', title: 'AURA', purpose: 'Cover',
              bullets: ['Adaptive Unified Response Assistant'] },
            { kind: 'bullets', title: 'What AURA is', purpose: 'Frame',
              bullets: ['A desktop AI assistant that runs in the browser',
                        'Voice, vision, gestures and an avatar',
                        'No cloud required for the core'] },
            { kind: 'bullets', title: 'Feature tour', purpose: 'Showcase',
              bullets: ['Open apps and control media',
                        'Recognise faces and gestures',
                        'Generate slides, sheets and documents',
                        'Open YouTube on your phone'] },
            { kind: 'bullets', title: 'Live demo', purpose: 'Flow',
              bullets: ['/motd — system status',
                        '/devices locate — find the phone',
                        '/demo — this deck, built now',
                        '/status — full diagnostics'] },
            { kind: 'conclusion', title: 'Try it yourself', purpose: 'Close',
              bullets: ['Type /help for every command',
                        'Open /controls to turn features on or off',
                        'Ask AURA anything'] },
          ],
        };
        const r = await A.docBuild('pptx', spec, c.ui?.docFolder?.());
        if (!r?.ok) return `⚠ ${r?.message || 'Could not build the deck.'}`;
        return `📽 **AURA demo deck created** — 5 slides, built from the canned template (no model was consulted).\n\n` +
               `\`${r.path}\`  ·  ${(r.bytes / 1024).toFixed(1)} KB\n\n` +
               `_Run \`/demo\` again any time — it never needs internet or a model._`;
      },
    }],
  });

  /* ── web research (real: ddgs + trafilatura via serve.py) ───────── */
  registry.register({
    id: 'search', name: 'Web Search',
    description: 'Searches the web and reads the pages, then reasons over them locally.',
    commands: [{
      name: 'search', aliases: ['google', 'research'], usage: '/search <query>',
      help: 'Search the web and summarise the results',
      run: async (args, c) => {
        const q = (args || '').trim();
        if (!q) return 'Usage: `/search how do transformers work`';
        const bridge = c.ui?.actions;

        // No local server → fall back to opening a tab, and say so.
        if (!bridge?.available) {
          const url = `https://duckduckgo.com/?q=${encodeURIComponent(q)}`;
          window.open(url, '_blank', 'noopener');
          return `🔎 Opened a search for **${q}** in a new tab.\n\n`
               + `_Run AURA with \`python serve.py --allow-actions\` and I can search and read the pages myself._`;
        }

        const caps = await bridge.webCapabilities();
        if (!caps.search) {
          const url = `https://duckduckgo.com/?q=${encodeURIComponent(q)}`;
          window.open(url, '_blank', 'noopener');
          return `🔎 Opened a tab for **${q}**.\n\n⚠ ${caps.reason}`;
        }

        c.ui?.setCaption?.('Searching…');
        const depth = config.get('webSearchDepth') === 'adaptive'
          ? undefined : config.get('webSearchDepth');
        const r = await bridge.webResearch(q, { depth });
        if (!r.ok) return `✗ ${r.message || 'Search failed.'}`;

        const srcList = (r.sources || []).slice(0, 5)
          .map(s => `${s.n}. [${s.title}](${s.url})`).join('\n');

        // With a model available, let it reason over the retrieved text.
        if (c.ai && c.ai.resolvedProvider !== 'local') {
          c.ai.pendingResearch = { query: q, context: r.context, sources: r.sources };
          await c.ai.send(
            `Using ONLY the search results below, answer: ${q}\n\n`
            + `Cite sources as [1], [2] etc. If the results do not answer it, say so.\n\n`
            + `${r.context}`,
            { silent: true });
          return null;   // the streamed reply is the answer
        }

        // Offline core: present what was found rather than pretending to reason.
        const head = r.readCount
          ? `🔎 Read ${r.readCount} page${r.readCount > 1 ? 's' : ''} for **${q}**`
          : `🔎 Found ${r.results.length} result${r.results.length > 1 ? 's' : ''} for **${q}**`;
        const body = (r.results || []).slice(0, 5)
          .map((x, i) => `**${i + 1}. ${x.title}**\n${x.snippet}\n${x.url}`).join('\n\n');
        return `${head}\n\n${body}\n\n_Connect a language model and I'll summarise these instead of listing them._`;
      },
    }],
  });

  /**
   * Run a one-step automation plan: preview it, ask, then execute.
   *
   * WHY THE CONFIRM STEP SURVIVES EVEN FOR ONE STEP: these commands move a
   * REAL mouse and type into whatever window happens to be focused. A typo
   * in a coordinate is a click somewhere unintended. The server refuses an
   * unconfirmed plan anyway (`confirmed=false` → `needsConfirm`), so this
   * mirrors the rule rather than inventing a client-side one.
   *
   * @param {object} c   plugin context
   * @param {Array<object>} plan
   * @returns {Promise<string>} message for the chat
   */
  async function runPlan(c, plan) {
    const A = c.ui?.actions;
    if (!A?.available) {
      return '⚠ No action bridge. Restart AURA with:\n```\npython serve.py --allow-actions\n```';
    }
    // 1. Validate + describe WITHOUT touching the mouse.
    const dry = await A.automationDryRun(plan);
    if (!dry.ok) {
      return `⚠ ${dry.message || 'Plan rejected.'}`;
    }
    // 2. Is it even armed? Say so before asking the user to approve.
    const cap = await A.automationCapabilities();
    if (!cap.available) {
      return `⚠ **Input automation unavailable**\n\n${cap.reason}\n\n\`\`\`\npip install pyautogui\n\`\`\``;
    }
    if (!cap.armed) {
      return `🔒 **Not armed.** This plan would:\n\n${dry.description.join('\n')}\n\n`
        + 'Arm it first with `/automation arm`, or Settings → Desktop → Input Automation.';
    }
    // 3. Explicit approval, showing exactly what will happen.
    const approved = (typeof confirm === 'function')
      ? confirm(`AURA is about to control your mouse/keyboard:\n\n${dry.description.join('\n')}\n\n`
              + 'Kill switch: slam the pointer into the TOP-LEFT corner.\n\nProceed?')
      : false;
    if (!approved) return '⚪ Cancelled — nothing was clicked or typed.';

    const r = await A.automationRun(plan, true);
    if (!r.ok) return `⚠ ${r.message}`;
    return `✅ ${r.message || 'Done.'}\n\n_${dry.description.join(' · ')}_`;
  }

  /* ── desktop control ───────────────────────────────────────────── */
  registry.register({
    id: 'desktop', name: 'Desktop Control',
    description: 'Opens real apps and controls media on the machine running serve.py.',
    commands: [
      {
        name: 'open', usage: '/open <app|url>', help: 'Launch an app or website',
        run: async (args, c) => {
          const A = c.ui.actions;
          if (!args) {
            const list = A.available
              ? A.installedApps().map(a => `${a.installed ? '🟢' : '🌐'} ${a.id}`).join(' · ')
              : '(bridge offline)';
            return `Usage: \`/open whatsapp\`\n\nAvailable:\n${list}`;
          }
          const q = args.trim().toLowerCase();
          const res = /^[\w-]+(\.[\w-]+)+/.test(q) ? await A.openUrl(q) : await A.openApp(q);
          return res.ok ? `✅ ${res.message}` : `⚠ ${res.message}`;
        },
      },
      {
        name: 'apps', usage: '/apps', help: 'List launchable apps detected on this machine',
        run: async (_a, c) => {
          const A = c.ui.actions;
          if (!A.available) return A.disabledReason;
          await A.refreshApps();
          const inst = A.apps.filter(a => a.installed);
          const web = A.apps.filter(a => !a.installed && a.hasWeb);
          return `**DETECTED ON ${A.os.toUpperCase()}**\n\n` +
            `**Installed (${inst.length}):**\n${inst.map(a => `🟢 \`${a.id}\` — ${a.label}`).join('\n') || '_none detected_'}\n\n` +
            `**Web fallback (${web.length}):**\n${web.map(a => `🌐 \`${a.id}\` — ${a.label}`).join('\n')}`;
        },
      },
      {
        name: 'media', usage: '/media play|next|prev', help: 'Control media playback',
        run: async (args, c) => {
          const map = { play: 'playpause', pause: 'playpause', next: 'next', prev: 'previous', previous: 'previous' };
          const a = map[(args || 'play').trim().toLowerCase()];
          if (!a) return 'Usage: `/media play|pause|next|prev`';
          const r = await c.ui.actions.media(a);
          return r.ok ? `✅ ${r.message}` : `⚠ ${r.message}`;
        },
      },
      {
        name: 'music', usage: '/music [song|playlist|open youtube|open spotify]',
        help: 'Play music: web players or direct song links',
        run: async (args, c) => {
          const A = c.ui?.actions;
          const q = (args || '').trim();
          // No query → the three routes: screen-control resume, YouTube
          // Music, Spotify. Saying the number runs it (pending choice).
          if (!q) {
            c.ui?.armPendingChoice?.([
              { label: 'Resume what\'s playing', cmd: '/media play' },
              { label: 'YouTube Music', cmd: '/music open youtube' },
              { label: 'Spotify', cmd: '/music open spotify' },
            ]);
            return '🎵 **How should we play it?** — say the number, or name a song (`/music despacito`)\n\n'
              + '1️⃣ **Resume** — toggle whatever\'s playing via screen control (`/media play`)\n'
              + '2️⃣ **YouTube Music** — [open the web player](https://music.youtube.com/)\n'
              + '3️⃣ **Spotify** — [open the web player](https://open.spotify.com/)\n\n'
              + '_For a specific track say “play despacito” — for Spotify results say “play X on spotify”._';
          }
          const om = /^open\s+(youtube|yt music|youtubemusic|spotify)\b/i.exec(q);
          if (om) {
            const spot = /spotify/i.test(om[1]);
            const url = spot ? 'https://open.spotify.com/' : 'https://music.youtube.com/';
            const label = spot ? 'Spotify' : 'YouTube Music';
            if (A?.available) {
              const r = await A.openUrl(url);
              return r.ok ? `✅ ${r.message}` : `⚠ ${r.message}\n\nOr open it yourself: [${label}](${url})`;
            }
            return `🔗 [${label}](${url})\n\n_(action bridge offline — tap the link, or restart with \`--allow-actions\` and I'll open it for you)_`;
          }
          // "X on spotify/youtube" → that service's search; anything else →
          // YouTube search. Both are direct redirections to the track.
          const sm = /^(.*?)\s+on\s+(spotify|youtube|yt)$/i.exec(q);
          const query = ((sm ? sm[1] : q) || '').trim() || q;
          const spot = sm ? /spotify/i.test(sm[2]) : false;
          const url = spot
            ? `https://open.spotify.com/search/${encodeURIComponent(query)}`
            : `https://www.youtube.com/results?search_query=${encodeURIComponent(query)}`;
          const label = `${query} (${spot ? 'Spotify' : 'YouTube'})`;
          if (A?.available) {
            const r = await A.openUrl(url);
            return r.ok ? `🎵 **${label}**\n\n✅ ${r.message}` : `🎵 **${label}**\n\n⚠ ${r.message}\n\n[${label}](${url})`;
          }
          return `🎵 **${label}**\n\n🔗 [${label}](${url})\n\n_(bridge offline — tap the link, or restart with \`--allow-actions\`)_`;
        },
      },
      {
        name: 'volume', usage: '/volume <0-100|up|down|mute>', help: 'Set system volume',
        run: async (args, c) => {
          const v = (args || '').trim().toLowerCase();
          if (!v) return 'Usage: `/volume 50` or `/volume up`';
          const r = await c.ui.actions.volume(/^\d+$/.test(v) ? parseInt(v, 10) : v);
          return r.ok ? `✅ ${r.message}` : `⚠ ${r.message}`;
        },
      },
      {
        name: 'screen', aliases: ['grab'], usage: '/screen', help: 'Screenshot the desktop',
        run: async (_a, c) => {
          const r = await c.ui.actions.screenshot();
          return r.ok ? `✅ ${r.message}` : `⚠ ${r.message}`;
        },
      },

      /* ── input automation ───────────────────────────────────────────
       * The engine (automation.py) and the Settings panel both existed,
       * but nothing in the chat could reach automation_dry_run /
       * automation_run — so a plan could be armed and never executed.
       * These commands are that missing link. Safety is unchanged and
       * still enforced server-side: armed + validated + confirmed.
       */
      {
        name: 'automation', aliases: ['auto'], usage: '/automation [arm|disarm|status]',
        help: 'Check, arm or disarm mouse + keyboard control',
        run: async (args, c) => {
          const A = c.ui?.actions;
          if (!A?.available) {
            return '⚠ No action bridge. Restart AURA with:\n```\npython serve.py --allow-actions\n```';
          }
          const sub = (args || 'status').trim().toLowerCase();
          if (sub === 'arm') {
            const r = await A.automationArm();
            return r.ok ? `✅ ${r.message}` : `⚠ ${r.message}`;
          }
          if (sub === 'disarm') {
            const r = await A.automationDisarm();
            return `✅ ${r.message || 'Disarmed.'}`;
          }
          const cap = await A.automationCapabilities();
          if (!cap.available) {
            return `⚠ **Input automation unavailable**\n\n${cap.reason}\n\n`
              + 'Install it, then restart AURA:\n```\npip install pyautogui\n```';
          }
          return `**INPUT AUTOMATION**\n\n`
            + `• Status: ${cap.armed ? '🟢 ARMED' : '⚪ disarmed'}\n`
            + (cap.screen ? `• Screen: ${cap.screen.width}×${cap.screen.height}\n` : '')
            + `• Limits: ${cap.maxSteps} steps per plan · arming lapses after ${Math.round(cap.armTtlSeconds / 60)} min\n`
            + `• Plans run: ${cap.runs}\n\n`
            + `🛑 ${cap.failsafe}\n\n`
            + (cap.armed
              ? 'Ready. Try `/click 500 300`, `/type hello`, or `/hotkey ctrl+s`.'
              : 'Arm it with `/automation arm` (or Settings → Desktop → Input Automation).');
        },
      },
      {
        name: 'cursor', usage: '/cursor', help: 'Where is the mouse pointer right now?',
        run: async (_a, c) => {
          const A = c.ui?.actions;
          if (!A?.available) return '⚠ Needs `--allow-actions`.';
          const r = await A.automationCursor();
          return r.ok
            ? `🖱 Pointer is at **(${r.x}, ${r.y})**.`
            : `⚠ ${r.message}`;
        },
      },
      {
        name: 'click', usage: '/click <x> <y> [right|double]',
        help: 'Click a screen coordinate (real mouse)',
        run: async (args, c) => {
          const m = /^\s*(-?\d+)[\s,]+(-?\d+)\s*(right|double)?\s*$/i.exec(args || '');
          if (!m) return 'Usage: `/click 640 480`  ·  `/click 640 480 right`  ·  `/click 640 480 double`\n\nUse `/cursor` to find a coordinate.';
          const op = m[3]?.toLowerCase() === 'right' ? 'right_click'
            : m[3]?.toLowerCase() === 'double' ? 'double_click' : 'click';
          return runPlan(c, [{ op, x: +m[1], y: +m[2] }]);
        },
      },
      {
        name: 'type', usage: '/type <text>', help: 'Type text into the focused window',
        run: async (args, c) => {
          if (!args?.trim()) return 'Usage: `/type Hello Commander`\n\nText is typed literally — it can never contain key combinations. Use `/hotkey` for those.';
          return runPlan(c, [{ op: 'type', text: args }]);
        },
      },
      {
        name: 'hotkey', usage: '/hotkey <combo>', help: 'Press a key combination, e.g. ctrl+s',
        run: async (args, c) => {
          if (!args?.trim()) return 'Usage: `/hotkey ctrl+s`  ·  `/hotkey alt+tab`\n\nDangerous combos (alt+f4, ctrl+alt+del, win+r…) are permanently blocked.';
          return runPlan(c, [{ op: 'hotkey', keys: args.trim() }]);
        },
      },
      {
        name: 'press', usage: '/press <key>', help: 'Press a single key, e.g. enter',
        run: async (args, c) => {
          if (!args?.trim()) return 'Usage: `/press enter`  ·  `/press tab`  ·  `/press esc`';
          return runPlan(c, [{ op: 'press', key: args.trim() }]);
        },
      },
      {
        name: 'scroll', usage: '/scroll <amount>', help: 'Scroll up (+) or down (-)',
        run: async (args, c) => {
          const n = parseInt(args, 10);
          if (Number.isNaN(n)) return 'Usage: `/scroll 3` (up) · `/scroll -3` (down)';
          return runPlan(c, [{ op: 'scroll', amount: n }]);
        },
      },
    ],
    context: (c) => {
      const A = c.ui?.actions;
      if (!A?.available) return 'Desktop control is OFF (no local action bridge).';
      const names = A.apps.filter(a => a.installed).map(a => a.id).slice(0, 12).join(', ');
      return `Desktop control is ON (${A.os}). You can really open apps. Installed: ${names || 'none detected'}. To act, tell the user to say e.g. "open whatsapp" — do not claim you opened anything yourself.`;
    },
  });

  /* ── live data ─────────────────────────────────────────────────── */
  registry.register({
    id: 'live', name: 'Live Data',
    description: 'Real-time weather, news, markets and Wikipedia. Toggle off for full offline.',
    commands: [
      { name: 'weather', aliases: ['w'], usage: '/weather [city]', help: 'Current conditions + 3-day forecast',
        run: async (a) => { const r = await liveData.weather(a || null); return r.ok ? r.markdown : `⚠ ${r.message}`; } },
      { name: 'news', usage: '/news [tech|world|india|business|science]', help: 'Latest headlines',
        run: async (a) => { const r = await liveData.news(a || 'top'); return r.ok ? r.markdown : `⚠ ${r.message}`; } },
      { name: 'crypto', aliases: ['price'], usage: '/crypto [coin...]', help: 'Live crypto prices',
        run: async (a) => { const c = a ? a.split(/[\s,]+/) : ['bitcoin', 'ethereum'];
          const r = await liveData.crypto(c); return r.ok ? r.markdown : `⚠ ${r.message}`; } },
      { name: 'fx', aliases: ['rate'], usage: '/fx <amt> <FROM> <TO>', help: 'Currency conversion at live rates',
        run: async (a) => { const p = (a || '1 USD INR').trim().split(/\s+/);
          const amt = parseFloat(p[0]); const hasAmt = Number.isFinite(amt);
          const r = await liveData.currency(hasAmt ? p[1] : p[0], hasAmt ? p[2] : p[1], hasAmt ? amt : 1);
          return r.ok ? r.markdown : `⚠ ${r.message}`; } },
      { name: 'wiki', usage: '/wiki <topic>', help: 'Wikipedia summary',
        run: async (a) => { if (!a) return 'Usage: `/wiki quantum computing`';
          const r = await liveData.wiki(a); return r.ok ? r.markdown : `⚠ ${r.message}`; } },
      { name: 'offline', usage: '/offline [on|off]', help: 'Toggle full offline mode',
        run: async (a) => {
          const wantOffline = a ? /on|true|yes/i.test(a) : (config.get('liveData') !== false);
          config.set('liveData', !wantOffline);
          ui.syncToggles?.(); ui.renderConnectStatus?.();
          return wantOffline
            ? '🔒 **Offline mode ON.** No internet lookups — local model and offline core only.'
            : '🌐 **Live data ON.** Weather, news, markets and Wikipedia available.';
        } },
    ],
  });

  /* ── wardrobe ──────────────────────────────────────────────────── */
  registry.register({
    id: 'style', name: 'Avatar Style', description: 'Change the avatar outfit, colour and accessories.',
    commands: [
      { name: 'outfit', usage: '/outfit <name>', help: 'Change clothing (suit, jacket, hoodie, armor, labcoat, formal)',
        run: async (a, c) => {
          const av = c.ui.avatar;
          if (!av?.applyOutfit) return 'Switch to the **full body** avatar first (Wardrobe → Form).';
          const { OUTFITS } = await import('../avatar/outfits.js');
          if (!a) return `Outfits: ${Object.keys(OUTFITS).join(', ')}`;
          const id = Object.keys(OUTFITS).find(k => k.includes(a.trim().toLowerCase()));
          if (!id) return `Unknown outfit. Options: ${Object.keys(OUTFITS).join(', ')}`;
          av.applyOutfit(id); c.ui.syncWardrobe();
          return `👕 Outfit → **${OUTFITS[id].label}**`;
        } },
      { name: 'color', aliases: ['colour', 'palette'], usage: '/color <name>', help: 'Change avatar colour',
        run: async (a, c) => {
          const av = c.ui.avatar;
          const { PALETTES } = await import('../avatar/outfits.js');
          if (!a) return `Colours: ${Object.keys(PALETTES).join(', ')}`;
          const id = Object.keys(PALETTES).find(k => k.includes(a.trim().toLowerCase()));
          if (!id) return `Unknown colour. Options: ${Object.keys(PALETTES).join(', ')}`;
          av.applyOutfit?.(null, id); c.ui.syncWardrobe();
          return `🎨 Colour → **${PALETTES[id].label}**`;
        } },
    ],
  });

  /* ── AR ────────────────────────────────────────────────────────── */
  registry.register({
    id: 'ar', name: 'AR Projection', description: 'WebXR augmented reality, with a camera-passthrough fallback.',
    commands: [{
      name: 'ar', usage: '/ar', help: 'Enter AR mode',
      run: async () => ui.toggleAR(),
    }],
  });

  /* ── 3D models ─────────────────────────────────────────────────── */
  registry.register({
    id: 'model3d', name: '3D Models', description: 'Build and fetch renderable 3D models.',
    commands: [{
      name: '3d', aliases: ['model', 'model3d'], usage: '/3d <what to build> | list',
      help: 'Build a 3D model (library → AI → local sketch), or list yours',
      run: async (a) => {
        const q = String(a || '').trim();
        if (!q) return 'Say what to build: `/3d iron man mark 42` — or `/3d list` for what you have.';
        let token = '';
        try {
          token = (await (await fetch('/api/token', { cache: 'no-store' })).json()).token || '';
        } catch { return '⚠ Server token unavailable — is serve.py running?'; }
        if (/^list$/.test(q)) {
          let res = null;
          try {
            const r = await fetch('/api/action', { method: 'POST',
              headers: { 'Content-Type': 'application/json', 'X-AURA-Token': token },
              body: JSON.stringify({ action: 'model3d_list', params: {} }) });
            res = await r.json();
          } catch (e) { return `⚠ Model list failed: ${e.message}`; }
          const models = (res && res.ok === true && res.models) || [];
          if (!models.length) return 'No 3D models yet — say “build me a 3D dragon” and I\'ll make one.';
          const lines = ['🧊 **Your 3D models**:'];
          for (const m of models.slice(0, 12)) {
            lines.push(`• [${m.name || m.id}](${m.viewerUrl || '/models'})`);
          }
          if (models.length > 12) lines.push(`• …and ${models.length - 12} more on the [3D Models page](/models).`);
          return lines.join('\n');
        }
        let res;
        try {
          const r = await fetch('/api/action', { method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-AURA-Token': token },
            body: JSON.stringify({ action: 'model3d_create', params: { query: q } }) });
          res = await r.json();
        } catch (e) { return `⚠ 3D build request failed: ${e.message}`; }
        if (!res || res.ok !== true) return `⚠ Could not build that model: ${res?.message || 'unknown error'}`;
        const m = res.model;
        return `🧊 Built **${m.name}** via *${m.provider}* (${m.source}).\n\n[Open in 3D viewer](${m.viewerUrl})`;
      },
    }],
  });

  /* ── play a game ───────────────────────────────────────────────── */
  registry.register({
    id: 'play', name: 'Play a game', description: 'Installed games, quick access, store.',
    commands: [{
      name: 'play', usage: '/play [game]', help: 'What games can I play? (name one to play it)',
      run: async (_a, c) => {
        let token = '';
        try {
          token = (await (await fetch('/api/token', { cache: 'no-store' })).json()).token || '';
        } catch { return '⚠ Server token unavailable — is serve.py running?'; }
        async function act(action, params) {
          const r = await fetch('/api/action', { method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-AURA-Token': token },
            body: JSON.stringify({ action, params: params || {} }) });
          return r.json();
        }
        // "/play snake" — find a built game by title/template, else build the
        // known template instantly, else offer AI generation. One phrase in,
        // something playable out.
        const want = String(_a || '').trim();
        if (want) {
          let list = null;
          try { list = await act('game_list'); } catch (e) { return `⚠ Game lookup failed: ${e.message}`; }
          const games = (list && list.ok === true && list.games) || [];
          const low = want.toLowerCase();
          const hit = games.find(g => String(g.title || '').toLowerCase().includes(low)
                                   || String(g.template || '').toLowerCase() === low);
          if (hit) {
            c?.ui?.toast?.('success', `Opening “${hit.title}”.`);
            return `🎮 **${hit.title}**\n\n[▶ Play ↗](${hit.playUrl}) · [Preview](${hit.previewUrl})`;
          }
          const tpl = matchGameTemplate(want);
          if (tpl) {
            let made = null;
            try { made = await act('game_create', { template: tpl, params: {} }); }
            catch (e) { return `⚠ Could not build that game: ${e.message}`; }
            if (!made || made.ok !== true) return `⚠ Could not build that game: ${made?.message || 'unknown error'}`;
            const g = made.game;
            c?.ui?.toast?.('success', `Built “${g.title}”.`);
            return `🎮 Built **${g.title}** instantly.\n\n[▶ Play ↗](${g.playUrl}) · [Preview](${g.previewUrl})`;
          }
          c?.ui?.armPendingChoice?.([{ label: `Create “${want}” with AI`, cmd: `/gamegen ${want}` }]);
          return `No **${want}** yet — say **1** and I'll generate one with AI (takes about a minute), or “create a ___ game” any time.`;
        }
        let res;
        try {
          res = await act('app_games');
        } catch (e) { return `⚠ Game lookup failed: ${e.message}`; }
        if (!res || res.ok !== true) return `⚠ Could not scan installed apps: ${res?.message || 'unknown error'}`;
        let pinned = [];
        try {
          const gl = await act('game_list');
          if (gl && gl.ok === true) pinned = (gl.games || []).filter(g => g.pinned);
        } catch {}
        const found = res.games || [];
        const lines = [];
        if (found.length) {
          lines.push('🎮 **Installed games** — say the number, or `/open <name>`:');
          found.slice(0, 9).forEach((g, i) => lines.push(`${i + 1}. **${g.name}** — \`/open ${g.name}\``));
          if (found.length > 9) lines.push(`• …and ${found.length - 9} more.`);
          // Numbered voice follow-up: "two" launches game 2 (60 s window).
          c?.ui?.armPendingChoice?.(found.slice(0, 9).map(g => ({ label: g.name, cmd: `/open ${g.name}` })));
        } else {
          lines.push('No installed games spotted (I look for names like Roblox, Steam, Minecraft).');
          if (!pinned.length) {
            // Generation is the LAST resort: names first, always — but with
            // nothing to play, offer to build one.
            c?.ui?.armPendingChoice?.([{ label: 'Surprise me with a game', cmd: '/gamegen surprise' }]);
            lines.push('', '🎲 **Nothing to play?** Say **1** and I\'ll build you a surprise game — or “create a ___ game”.');
          }
        }
        if (pinned.length) {
          lines.push('', '📌 **Your Quick-access web games**:');
          pinned.forEach(g => lines.push(`• [${g.title}](${g.playUrl})`));
        }
        const store = String(res.store_search || '').replace('{q}', 'games');
        lines.push('', `More in the store: [search “games”](${store})`);
        return lines.join('\n');
      },
    },
    {
      name: 'bored', aliases: ['entertain'], usage: '/bored', help: 'Bored? Pick music or a game',
      run: async (_a, c) => {
        // Numbered voice follow-up: "one" → music, "two" → games.
        c?.ui?.armPendingChoice?.([
          { label: 'Play music', cmd: '/music' },
          { label: 'Play a game', cmd: '/play' },
        ]);
        return '🎲 **Bored? Say the number:**\n\n'
          + '1️⃣ **Play music** — web player, resume, or a specific song (`/music`)\n'
          + '2️⃣ **Play a game** — installed + quick-access web games (`/play`)\n\n'
          + '_Or just say “play some music” / “play a game”._';
      },
    },
    {
      name: 'gamegen', aliases: ['creategame', 'makegame'], usage: '/gamegen [idea|surprise]',
      help: 'Create a game: instant classic or AI-generated',
      run: async (args, c) => {
        const ui = c?.ui;
        const q = String(args || '').trim();
        if (!q) {
          ui?.armPendingChoice?.([{ label: 'Surprise me', cmd: '/gamegen surprise' }]);
          return '🎮 **What kind of game?** Say “create a racing game” — or say **1** for a surprise classic.';
        }
        let token = '';
        try {
          token = (await (await fetch('/api/token', { cache: 'no-store' })).json()).token || '';
        } catch { return '⚠ Server token unavailable — is serve.py running?'; }
        async function act(action, params) {
          const r = await fetch('/api/action', { method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-AURA-Token': token },
            body: JSON.stringify({ action, params: params || {} }) });
          return r.json();
        }
        const card = (g, how) => {
          ui?.toast?.('success', `Your game “${g.title}” is ready.`);
          return `🎮 ${how} **${g.title}**!\n\n[▶ Play ↗](${g.playUrl}) · [Preview](${g.previewUrl})`;
        };
        // Surprise = a random built-in template (instant, no AI wait).
        if (/^surprise(\s+me)?$/.test(q.toLowerCase())) {
          let caps = null;
          try { caps = await act('game_capabilities'); }
          catch (e) { return `⚠ Studio unreachable: ${e.message}`; }
          const ids = ((caps && caps.ok === true && caps.templates) || []).map(t => t.id).filter(Boolean);
          if (!ids.length) return `⚠ Studio has no templates right now: ${caps?.message || 'pipeline off?'}`;
          const pick = ids[Math.floor(Math.random() * ids.length)];
          let made = null;
          try { made = await act('game_create', { template: pick, params: {} }); }
          catch (e) { return `⚠ Could not build that game: ${e.message}`; }
          if (!made || made.ok !== true) return `⚠ Could not build that game: ${made?.message || 'unknown error'}`;
          return card(made.game, 'Your surprise is');
        }
        // Known template ("snake", "tic tac toe") → instant, no LLM.
        const tpl = matchGameTemplate(q);
        if (tpl) {
          let made = null;
          try { made = await act('game_create', { template: tpl, params: {} }); }
          catch (e) { return `⚠ Could not build that game: ${e.message}`; }
          if (!made || made.ok !== true) return `⚠ Could not build that game: ${made?.message || 'unknown error'}`;
          return card(made.game, 'Built');
        }
        // Anything else → AI generation. Slow (local model, ~a minute), so:
        // heads-up NOW (visible + spoken), popup + links when it's done.
        ui?.pushSystemMessage?.(`🎮 Creating your game (“${q}”) — this takes about a minute, I'll pop it up when it's done.`);
        try { ui?.voice?.output?.speak?.(`Creating your game. I'll let you know when it's ready.`); } catch {}
        let res = null;
        try {
          res = await act('game_generate', { prompt: q });
        } catch (e) { return `⚠ Generation failed: ${e.message}\n\nTip: “play snake” builds an instant classic with no AI wait.`; }
        if (!res || res.ok !== true) {
          return `⚠ Couldn't generate that: ${res?.message || 'unknown error'}\n\nTip: “play snake” builds an instant classic with no AI wait.`;
        }
        return card(res.game, 'Created');
      },
    }],
  });

  /* ── NOVA Game Forge (parallel to /gamegen; bigger, planned builds) ── */
  const FORGE_JOB_KEY = 'aura.forge.lastJob';
  registry.register({
    id: 'forge', name: 'Game Forge', description: 'Plan, build, test, revise and export a browser game.',
    commands: [{
      name: 'forge', usage: '/forge <idea> | status | edit <change> | undo | export | demo | list',
      help: 'Build a game from a description (Arena AI or local model), with revisions and versions',
      run: async (args, c) => {
        const ui = c?.ui;
        let token = '';
        try {
          token = (await (await fetch('/api/token', { cache: 'no-store' })).json()).token || '';
        } catch { return '⚠ Server token unavailable — is serve.py running?'; }
        async function act(action, params) {
          const r = await fetch('/api/action', { method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-AURA-Token': token },
            body: JSON.stringify({ action, params: params || {} }) });
          return r.json();
        }
        const say = (t) => { try { ui?.voice?.output?.speak?.(t); } catch {} };
        const raw = String(args || '').trim();
        const low = raw.toLowerCase();

        const PROJECT_KEY = 'aura.forge.lastProject';
        const lastProject = () => { try { return localStorage.getItem(PROJECT_KEY) || ''; } catch { return ''; } };
        const rememberProject = (id) => { try { localStorage.setItem(PROJECT_KEY, id || ''); } catch {} };

        async function waitJob(jobId, ms) {
          const until = Date.now() + (ms || 45000);
          let job = null;
          while (Date.now() < until) {
            const r = await act('forge_job', { jobId });
            job = r && r.job;
            if (!job) return null;
            if (job.status !== 'running') return job;
            await new Promise((res) => setTimeout(res, 1500));
          }
          return job;
        }

        function report(job) {
          if (!job) return '⚠ Lost track of that build — open [/forge](/forge) to see it.';
          const lines = (job.steps || []).slice(-4).map((s) => `- ${s.text}`);
          const p = job.project;
          const status = p ? p.status : job.status;
          const head = status === 'build_failed'
            ? `⚠ **Build failed**${job.error ? `: ${job.error}` : ''}`
            : `✅ **${status.replace(/_/g, ' ')}**`;
          const links = p
            ? `\n\n[Play](${p.playUrl}) · [Preview](${p.previewUrl}) · [Forge](${'/forge'})`
            : '';
          const stuck = job.status === 'running'
            ? '\n\nStill building in the background — say “forge status” or open [/forge](/forge).'
            : '';
          return `${head}\n${lines.join('\n')}${links}${stuck}`;
        }

        // no args → status + help
        if (!raw) {
          const caps = await act('forge_capabilities', {});
          const ready = (caps?.providers || []).filter((p) => p.available).map((p) => p.label);
          let out = '🛠 **Game Forge** — describe a game and I plan, build, validate and version it.\n\n'
            + '`/forge <idea>` · `/forge demo` · `/forge edit <change>` · `/forge undo` · `/forge export`\n\n'
            + (ready.length ? `Providers ready: ${ready.join(', ')}.` : 'No provider ready — add an Arena key on the [/forge](/forge) page or start local Ollama.');
          const pid = lastProject();
          if (pid) {
            const g = await act('forge_get', { id: pid });
            if (g?.ok) out += `\n\nCurrent project: **${g.project.title}** (v${g.project.currentVersion}, ${g.project.status}).`;
          }
          return out;
        }

        if (low === 'status') {
          const jid = (() => { try { return localStorage.getItem(FORGE_JOB_KEY) || ''; } catch { return ''; } })();
          if (jid) {
            const job = await act('forge_job', { jobId: jid });
            if (job?.ok) return report(job.job);
          }
          const pid = lastProject();
          if (!pid) return 'No Forge build yet — say “forge <your game idea>”.';
          const g = await act('forge_get', { id: pid });
          if (!g?.ok) return '⚠ Could not read that project.';
          const files = (g.project.files || []).length;
          return `🛠 **${g.project.title}** — ${g.project.status}, v${g.project.currentVersion}, ${files} file(s).`
            + `\n\n[Play](${g.project.playUrl}) · [Forge](${'/forge'})`;
        }

        if (low === 'list') {
          const r = await act('forge_list', {});
          const list = (r?.projects || []);
          if (!list.length) return 'No Forge projects yet — say “forge <your game idea>”.';
          return '🛠 **Forge projects**\n' + list.slice(0, 8).map((p) =>
            `- **${p.title}** — ${p.status}, v${p.currentVersion}`).join('\n')
            + '\n\nEverything lives on the [/forge](/forge) page.';
        }

        if (low === 'demo' || low === 'echo') {
          ui?.pushSystemMessage?.('🛠 Building the bundled **ECHO** reference project through the full pipeline…');
          const r = await act('forge_demo', {});
          if (!r?.ok) return `⚠ ${r?.message || 'Could not start the demo.'}`;
          const job = await waitJob(r.jobId, 40000);
          if (job?.projectId) rememberProject(job.projectId);
          say(job?.project ? 'ECHO is built and tested.' : 'ECHO is building.');
          return report(job);
        }

        if (low === 'undo' || /^undo/.test(low)) {
          const pid = lastProject();
          if (!pid) return 'No Forge project yet — say “forge <your game idea>”.';
          const r = await act('forge_undo', { id: pid });
          if (!r?.ok) return `⚠ ${r.message || 'Nothing to undo.'}`;
          say('Reverted to the previous version.');
          return `↩️ Restored **v${r.restoredFrom}** as v${r.version}. [Play](${r.project.playUrl})`;
        }

        if (low === 'export') {
          const pid = lastProject();
          if (!pid) return 'No Forge project yet — say “forge <your game idea>”.';
          const r = await act('forge_export', { id: pid });
          if (!r?.ok) return `⚠ ${r.message || 'Export failed.'}`;
          say('Exported. The download is starting.');
          return `📦 ${r.message}\n\n[Download ZIP](${r.download})`;
        }

        const edit = /^edit\s+(.+)$/.exec(raw);
        if (edit) {
          const pid = lastProject();
          if (!pid) return 'No Forge project yet — say “forge <your game idea>”.';
          const change = edit[1].trim();
          ui?.pushSystemMessage?.(`🛠 Changing the game: “${change}” — a checkpoint is saved first.`);
          const r = await act('forge_modify', { id: pid, request: change });
          if (!r?.ok) return `⚠ ${r.message || 'Could not start that change.'}`;
          const job = await waitJob(r.jobId, 60000);
          say(job?.status === 'done' ? 'Change applied.' : 'The change needs another look.');
          return report(job);
        }

        // anything else is the idea itself
        const idea = raw.slice(0, 1200);
        ui?.pushSystemMessage?.(`🛠 Planning “${idea}” — spec, build, validation and a test run. This can take a few minutes.`);
        say('Planning your game.');
        const r = await act('forge_create', { idea });
        if (!r?.ok) return `⚠ ${r.message || 'Could not start the build.'}`;
        try { localStorage.setItem(FORGE_JOB_KEY, r.jobId); } catch {}
        const job = await waitJob(r.jobId, 45000);
        if (job?.projectId) rememberProject(job.projectId);
        say(job && job.status !== 'running'
          ? (job.status === 'error' ? 'The build failed. Details are on the Forge page.'
             : 'Your game is built and tested.')
          : 'Still building — I will keep going in the background.');
        if (job && job.status !== 'running') {
          ui?.pushSystemMessage?.(`🛠 Forge finished — ${job.project?.status || job.status}.`);
        }
        return report(job);
      },
    }],
  });

  /* ── osint by voice/text (same pipeline + scope gate as /osint) ───── */
  registry.register({
    id: 'osint', name: 'OSINT', description: 'Start investigations and check run status.',
    commands: [{
      name: 'osint', usage: '/osint <target> | verify <claim> | status',
      help: 'Investigate a target, verify a claim, or list runs',
      run: async (args, c) => {
        const ui = c?.ui;
        const A = ui?.actions;
        const q = String(args || '').trim();
        const ws = '[OSINT workspace](/osint)';
        if (!q) return `Usage: \`/osint example.com\` · \`/osint verify <claim>\` · \`/osint status\`\n\nTrack everything in the ${ws}.`;
        let token = '';
        try {
          token = (await (await fetch('/api/token', { cache: 'no-store' })).json()).token || '';
        } catch { return '⚠ Server token unavailable — is serve.py running?'; }
        if (/^status$/.test(q)) {
          let j = null;
          try {
            const r = await dbFetch('/api/db/osint/runs?limit=5',
              { headers: { 'X-AURA-Token': token }, cache: 'no-store' });
            j = await r.json();
          } catch (e) { return `⚠ Run list failed: ${e.message}`; }
          const runs = (j && j.ok === true && j.runs) || [];
          if (!runs.length) return `No investigations yet. Start one: \`/osint example.com\` — or open the ${ws}.`;
          const lines = ['🔍 **Latest investigations**:'];
          for (const r of runs.slice(0, 5)) {
            const tgt = (r.banner && r.banner.target) || r.target || '?';
            lines.push(`• \`${r.run_id}\` — **${tgt}** · ${r.state || '?'}`);
          }
          lines.push('', `Full detail in the ${ws}.`);
          return lines.join('\n');
        }
        if (!A?.available) {
          return `⚠ ${A?.disabledReason || 'Action bridge offline.'} Open the ${ws} instead (it queues locally).`;
        }
        const vm = /^verify\s+(?:that\s+|this\s+|the\s+claim\s+(?:that\s+)?)?(.+)$/i.exec(q);
        const params = vm
          ? { targetClass: 'claim_verify', targetType: 'claim_text', target: vm[1].trim(), intent: 'voice verify' }
          : (() => {
              const inf = inferOsintTarget(q);
              if (!inf) return null;
              return { targetClass: inf.targetClass, targetType: inf.targetType, target: inf.target, intent: 'voice investigate' };
            })();
        if (!params || !params.target) return `Say what to investigate: \`/osint example.com\`.`;
        let r = null;
        try { r = await A.osintRunCreate(params); }
        catch (e) { return `⚠ Investigation failed to start: ${e.message}`; }
        if (!r || r.ok !== true) {
          // Scope refusals, ownership/attestation needs, pipeline-off: pass
          // the verdict through VERBATIM — never paraphrase a safety gate.
          const alt = r?.alternative ? `\n\n_${r.alternative}_` : '';
          return `🛑 ${r?.message || 'Could not start that investigation.'}${alt}\n\nTrack it in the ${ws}.`;
        }
        ui?.toast?.('success', `Investigation ${r.state || 'started'}: ${params.target}`);
        return `🔍 Investigation **${r.state || 'started'}** on **${params.target}** (\`${r.runId}\`).\n\nRuns take a while — track it in the ${ws}, or “osint status”.`;
      },
    }],
  });

  /* ── database by voice/text (status + snapshot backups) ─────────── */
  registry.register({
    id: 'dbcmd', name: 'Database', description: 'Database status and snapshot backups.',
    commands: [
      {
        name: 'db', usage: '/db status|backup', help: 'Database status or snapshot backup',
        run: async (args) => {
          const sub = String(args || '').trim().toLowerCase();
          if (!sub) return 'Usage: `/db status` or `/db backup`.';
          if (sub !== 'status' && sub !== 'backup') return 'Usage: `/db status` or `/db backup`.';
          let token = '';
          try {
            token = (await (await fetch('/api/token', { cache: 'no-store' })).json()).token || '';
          } catch { return '⚠ Server token unavailable — is serve.py running?'; }
          if (sub === 'status') {
            let j = null;
            try {
              const r = await fetch('/api/db/status', { headers: { 'X-AURA-Token': token }, cache: 'no-store' });
              j = await r.json();
            } catch (e) { return `⚠ Database status failed: ${e.message}`; }
            const d = (j && j.db) || {};
            const kb = d.sizeBytes != null ? (d.sizeBytes / 1024) : 0;
            const size = kb >= 1024 ? `${(kb / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(kb))} KB`;
            const keys = Array.isArray(j?.vault) ? j.vault : [];
            return `🗄 **Database** — schema v${d.version ?? '?'} · integrity ${d.integrity || '?'} · ${size}\n`
              + `_${d.path || ''}_\n`
              + (keys.length ? `API keys on file: ${keys.join(', ')}.` : 'No API keys on file — add them in Settings.');
          }
          let j = null;
          try {
            const r = await dbFetch('/api/db/backup', { method: 'POST',
              headers: { 'Content-Type': 'application/json', 'X-AURA-Token': token }, body: '{}' });
            j = await r.json();
          } catch (e) { return `⚠ Backup failed: ${e.message}`; }
          if (!j || j.ok !== true) return `⚠ Backup failed: ${j?.message || 'unknown error'}`;
          return `✅ Database backed up to\n\`${j.path}\``;
        },
      },
      {
        name: 'flag', usage: '/flag on|off <page>', help: 'Switch a page on/off (games, models, osint, db, phone, dev, live)',
        run: async (args) => {
          const KNOWN = { games: 'Game Studio', models: '3D Models', osint: 'OSINT workspace',
                          db: 'Database manager', phone: 'Phone companion', dev: 'Developer page',
                          live: 'AURA Live', controls: 'Master Controls' };
          const m = /^(on|off)\s+([a-z0-9]+)$/.exec(String(args || '').trim().toLowerCase());
          if (!m || !KNOWN[m[2]]) {
            return 'Usage: `/flag on|off <page>` — pages: games, models, osint, db, phone, dev, live.';
          }
          const r = await setFlag(`page.${m[2]}`, m[1] === 'on');
          if (r.ok) {
            try { applyFlagVisibility(document); } catch {}
            return `✅ ${KNOWN[m[2]]} is now ${m[1] === 'on' ? 'ON' : 'OFF'}.`;
          }
          return `⚠ ${r.message || 'Could not switch that feature.'}`;
        },
      },
    ],
  });

  /* ── capabilities ──────────────────────────────────────────────── */
  registry.register({
    id: 'cap', name: 'Capabilities', description: 'Run any unified capability by name.',
    commands: [{
      name: 'cap', usage: '/cap [name] [args…]', help: 'List or run capabilities: /cap qr hello',
      run: async (args) => {
        let token = '';
        try {
          token = (await (await fetch('/api/token', { cache: 'no-store' })).json()).token || '';
        } catch { return '⚠ Server token unavailable — is serve.py running?'; }
        async function act(action, params) {
          const r = await fetch('/api/action', { method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-AURA-Token': token },
            body: JSON.stringify({ action, params: params || {} }) });
          return r.json();
        }
        const words = String(args || '').trim().split(/\s+/).filter(Boolean);
        if (!words.length) {
          let list;
          try { list = await act('cap_list'); }
          catch (e) { return `⚠ Capability list failed: ${e.message}`; }
          if (!list || list.ok !== true) return `⚠ ${list?.message || 'cap_list failed'}`;
          const lines = [`🧰 **${list.count} capabilities** — \`/cap <name> <args>\`:`];
          for (const [name, c] of Object.entries(list.capabilities || {})) {
            lines.push(`• \`${name}\`${c.online ? ' 🌐' : ''} — ${c.description}`);
          }
          return lines.join('\n');
        }
        const cap = words[0].toLowerCase();
        const rest = words.slice(1);
        const params = {};
        const free = [];
        for (const w of rest) {
          const kv = /^([a-zA-Z_]+)=(.*)$/.exec(w);
          if (kv) params[kv[1]] = kv[2];
          else free.push(w);
        }
        const PRIMARY = { qr: 'text', weather: 'place', forecast: 'place', news: 'topic',
          stocks: 'symbol', crypto: 'coin', forex: 'currency', sports: 'competition',
          translate: 'text', joke: 'kind', fact: 'kind', entertain: 'kind', cocktail: 'query',
          workout: 'level', recipe: 'query', nutrition: 'food', rps: 'move', guess: 'guess',
          hangman: 'letter', wordle: 'word', trivia: 'answer', factor: 'n', base_convert: 'value',
          random_password: 'length', files_list: 'path', files_find: 'name', files_read: 'path',
          files_organize: 'folder', photo: 'device', app_list: 'query', image_info: 'path',
          image_compress: 'path', image_convert: 'path', bmi: 'weight_kg', bmr: 'weight_kg' };
        const text = free.join(' ');
        if (text && (cap === 'translate' || cap === 'base_convert')) {
          const m = /^(.*?)\s+to\s+(\S+)\s*$/.exec(text);
          if (m) { params.text = params.value = undefined; params[cap === 'translate' ? 'text' : 'value'] = m[1];
            params[cap === 'translate' ? 'target' : 'to'] = m[2]; }
          else if (PRIMARY[cap]) params[PRIMARY[cap]] = text;
        } else if (text && cap === 'random_number') {
          const nums = text.match(/\d+/g) || [];
          if (nums[0]) params.min = nums[0];
          if (nums[1]) params.max = nums[1];
        } else if (text && cap === 'images_to_pdf') {
          params.paths = text.split(/\s+and\s+|,/).map(s => s.trim()).filter(Boolean);
        } else if (text && PRIMARY[cap]) {
          params[PRIMARY[cap]] = text;
        }
        for (const k of Object.keys(params)) if (params[k] === undefined) delete params[k];
        let res;
        try { res = await act('cap_run', { cap, params }); }
        catch (e) { return `⚠ Capability failed: ${e.message}`; }
        if (!res) return '⚠ No response from server.';
        return res.ok ? (res.markdown || 'Done.') : `⚠ ${res.message || 'Capability failed.'}`;
      },
    }],
  });
}

export default registerBuiltins;
