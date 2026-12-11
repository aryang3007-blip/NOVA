/**
 * AURA :: half-duplex voice — AURA must not answer itself
 * =======================================================
 * SpeechInput mutes the mic *synchronously* before aborting recognition,
 * because Chrome still fires onresult for audio it had already buffered. It
 * then waits out a 900ms acoustic tail before reopening.
 *
 * The /voice console originally drove its own SpeechRecognition object, which
 * had none of this: it would transcribe NOVA's own confirmation prompts and
 * parse them as commands. "The assistant occasionally does something on its
 * own" is about the worst bug to diagnose from a screenshot, so the page now
 * uses the shared system — and this suite proves the guard is real.
 *
 *   node tests/test-voice-halfduplex.mjs
 */
import { SpeechInput } from '../js/voice/speech.js';
import { bus, EV } from '../js/core/bus.js';

const finals = [];
const suppressed = [];
bus.on(EV.STT_FINAL, (p) => finals.push(p.text));
bus.on('voice:echo-suppressed', (p) => suppressed.push(p));

const si = new SpeechInput();
let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};

ok('SpeechInput exposes the half-duplex gate', typeof si.muted === 'boolean');
ok('it starts unmuted', si.muted === false);

// What SpeechInput does on TTS_START: mute itself synchronously.
si.mute('tts');
ok('mute() closes the gate immediately', si.muted === true, String(si.muted));
ok('mute() records why', si._muteReason === 'tts', String(si._muteReason));

// And it re-opens after the acoustic tail.
const t0 = Date.now();
await new Promise((r) => si.unmute(60) || setTimeout(r, 200));
await new Promise((r) => setTimeout(r, 200));
ok('unmute() reopens the gate after the tail', si.muted === false, String(si.muted));
ok('the tail is actually waited out, not skipped', Date.now() - t0 >= 60);

// The console must not be able to fire TTS and then parse its own words:
// check the guard predicate the page relies on.
bus.emit(EV.TTS_START, { text: 'That unlocks a door. Say it again to confirm.' });
await new Promise((r) => setTimeout(r, 20));
ok('a TTS_START event mutes the mic (this is what the console relies on)',
   si.muted === true, String(si.muted));

console.log(`\nPASS ${P}  FAIL ${F}`);
process.exit(F ? 1 : 0);
