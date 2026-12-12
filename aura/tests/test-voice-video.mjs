/**
 * AURA :: spoken video-production commands
 * ========================================
 * Two interpreters exist on purpose and they must not be confused:
 *
 *   ai/intent-router.js          decides what the CONVERSATION does with
 *                                "make a video about rain" (open the studio)
 *   voice/command-interpreter.js decides what the STUDIO PAGE is told while
 *                                the user is already in it ("add a shot")
 *
 * The dangerous overlap is start/stop recording: "stop recording" must never
 * be read as "start", and "start recording" must never create a video board.
 *
 *   node tests/test-voice-video.mjs
 */
import { parseVideoVoice, parsePageNav, interpretSpokenCommand }
  from '../js/voice/command-interpreter.js';
import { checkVideo } from '../js/ai/intent-router.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (n) => console.log(`\n── ${n} ──`);
const v = (t) => parseVideoVoice(t);

sec('opening the studio from speech');
{
  let r = v('make a 30 second video about rain');
  ok('make…video → openStudio', r?.cmd === 'openStudio', JSON.stringify(r));
  ok('duration carried', r?.args?.seconds === 30, String(r?.args?.seconds));
  ok('topic carried', r?.args?.topic === 'rain', String(r?.args?.topic));
  ok('NOVA says something back', typeof r?.say === 'string' && r.say.length > 4, r?.say);

  ok('"create a film about the sea" → openStudio',
     v('create a film about the sea')?.cmd === 'openStudio');
  ok('"open the studio" is navigation, not production',
     parsePageNav('open the studio')?.page === '/studio');
  ok('"open the voice console" is navigation',
     parsePageNav('open the voice console')?.page === '/voice');
}

sec('recording: start and stop can never be each other');
{
  ok('"start recording" → startRecording', v('start recording')?.cmd === 'startRecording');
  ok('"record" → startRecording', v('record')?.cmd === 'startRecording');
  ok('"roll camera" → startRecording', v('roll camera')?.cmd === 'startRecording');
  ok('"stop recording" → stopRecording', v('stop recording')?.cmd === 'stopRecording');
  ok('"end the recording" → stopRecording', v('end the recording')?.cmd === 'stopRecording');
  ok('"that\'s a wrap" → stopRecording', v("that's a wrap")?.cmd === 'stopRecording');
  ok('"that is a wrap" → stopRecording', v('that is a wrap')?.cmd === 'stopRecording');
  ok('"start recording" is NOT also a stop', v('start recording')?.cmd !== 'stopRecording');
  ok('"stop recording" is NOT also a start', v('stop recording')?.cmd !== 'startRecording');
  ok('a bare "stop" is not a recording command', v('stop') === null, JSON.stringify(v('stop')));
}

sec('board editing by voice');
{
  let r = v('add a shot called sunrise');
  ok('add shot with a title', r?.cmd === 'addScene', JSON.stringify(r));
  ok('title extracted', r?.args?.title === 'sunrise', String(r?.args?.title));

  r = v('add a shot called sunset for 10 seconds');
  ok('title and duration together', r?.args?.title === 'sunset' && r?.args?.seconds === 10,
     JSON.stringify(r?.args));

  r = v('add a scene');
  ok('add scene without a title is allowed', r?.cmd === 'addScene' && r?.args?.title === '');

  ok('"preview the board" → preview', v('preview the board')?.cmd === 'preview');
  ok('"show me the video" → preview', v('show me the video')?.cmd === 'preview');
  ok('"export the video" → render', v('export the video')?.cmd === 'render');
  ok('"render the mp4" → render', v('render the mp4')?.cmd === 'render');
}

sec('it must not steal other commands');
{
  const guardian = [
    'turn off the lights',
    'what time is it',
    'set a timer for 5 minutes',
    'play some jazz',
    'lock the door',
    'hello',
    'play that video',      // playback is not production
    'start a video call',   // and neither is a call
  ];
  for (const t of guardian) {
    ok(`${JSON.stringify(t)} → no video command`, v(t) === null, JSON.stringify(v(t)));
  }
  // interpretSpokenCommand owns UI commands ("/media play"), not media
  // selection — "play music" is the phrasing it recognises. The point of this
  // check is only that video did not take either of them.
  ok('"play music" still reaches the media interpreter',
     interpretSpokenCommand('play music') === '/media play',
     String(interpretSpokenCommand('play music')));
  ok('"play some jazz" is left for the device router',
     interpretSpokenCommand('play some jazz') === null,
     String(interpretSpokenCommand('play some jazz')));
}

sec('the two interpreters disagree on purpose, and that is correct');
{
  ok('the router wants a studio board for "make a video about rain"',
     checkVideo('make a video about rain')?.payload?.video?.topic === 'rain');
  ok('the voice layer wants the same thing for the same phrase',
     v('make a video about rain')?.cmd === 'openStudio');
  ok('but "play that video" is claimed by neither',
     checkVideo('play that video') === null && v('play that video') === null);
}

sec('hostile input');
{
  ok('empty → null', v('') === null);
  ok('null → null', v(null) === null);
  ok('whitespace → null', v('    ') === null);
  ok('a 5000-char utterance does not hang', typeof v('add a shot ' + 'x'.repeat(5000))?.cmd === 'string');
  ok('a title is length-bounded', (v('add a shot called ' + 'y'.repeat(200))?.args?.title || '').length <= 80,
     String((v('add a shot called ' + 'y'.repeat(200))?.args?.title || '').length));
}

console.log(`\nPASS ${P}  FAIL ${F}`);
process.exit(F ? 1 : 0);
