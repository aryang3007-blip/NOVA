/**
 * AURA :: Voice Command Interpreter tests
 * ========================================
 * "wake word → message → it does what you say" depends on this module:
 * natural speech must map onto the SAME slash commands as typing, and it
 * must NEVER hijack ordinary conversation or phone-device phrases.
 *
 *   node tests/test-command-interpreter.mjs
 */
import { interpretSpokenCommand, classifyLivePrompt, parseLiveNav, parsePageNav, parseChoice, parseFlagVoice, matchGameTemplate, extractGameIdea, inferOsintTarget } from '../js/voice/command-interpreter.js';

let P = 0, F = 0;
const ok = (n, c, d = '') => {
  if (c) { P++; console.log(`  \x1b[32m✓\x1b[0m ${n}`); }
  else { F++; console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`); }
};
const sec = (t) => console.log(`\n\x1b[36m▸ ${t}\x1b[0m`);
const cmd = (t) => interpretSpokenCommand(t);

sec('Timer — duration parsing');
ok('"set a timer for 5 minutes" → /timer 300',
   cmd('set a timer for 5 minutes') === '/timer 300 Timer', cmd('set a timer for 5 minutes'));
ok('"timer 90 seconds tea" → /timer 90 tea',
   cmd('timer 90 seconds tea') === '/timer 90 tea', cmd('timer 90 seconds tea'));
ok('"remind me in 10 minutes to stretch" → /timer 600 stretch',
   cmd('remind me in 10 minutes to stretch') === '/timer 600 stretch',
   cmd('remind me in 10 minutes to stretch'));
ok('"countdown 2 minutes" → /timer 120',
   cmd('countdown 2 minutes') === '/timer 120 Timer', cmd('countdown 2 minutes'));
ok('"set timer for 1 hour" → /timer 3600',
   cmd('set timer for 1 hour') === '/timer 3600 Timer', cmd('set timer for 1 hour'));

sec('Theme, time, camera, voice, wake');
ok('"change theme to crimson" → /theme crimson',
   cmd('change theme to crimson') === '/theme crimson', cmd('change theme to crimson'));
ok('"set the theme to emerald" → /theme emerald',
   cmd('set the theme to emerald') === '/theme emerald', cmd('set the theme to emerald'));
ok('"theme" alone → /theme', cmd('theme') === '/theme', cmd('theme'));
ok('"what time is it" → /time', cmd('what time is it') === '/time', cmd('what time is it'));
ok('"turn on the camera" → /camera on', cmd('turn on the camera') === '/camera on');
ok('"camera off" → /camera off', cmd('camera off') === '/camera off');
ok('"mute yourself" → /mute', cmd('mute yourself') === '/mute', cmd('mute yourself'));
ok('"unmute" → /unmute', cmd('unmute') === '/unmute');
ok('"wake word off" → /wake off', cmd('turn off the wake word') === '/wake off');

sec('Search, live data, media, volume, housekeeping');
ok('"search for transformers" → /search transformers',
   cmd('search for transformers') === '/search transformers');
ok('"weather in Delhi" → /weather Delhi',
   cmd('weather in Delhi') === '/weather Delhi', cmd('weather in Delhi'));
ok('"what is the weather" → /weather', cmd('what is the weather') === '/weather');
ok('"show me the news" → /news', cmd('show me the news') === '/news');
ok('"tech news" → /news tech', cmd('tech news') === '/news tech');
ok('"next song" → /media next', cmd('next song') === '/media next');
ok('"play music" → /media play', cmd('play music') === '/media play');
ok('"volume up" → /volume up', cmd('volume up') === '/volume up');
ok('"volume to 35" → /volume 35', cmd('set volume to 35') === '/volume 35');
ok('"take a screenshot" → /screen', cmd('take a screenshot') === '/screen');
ok('"list apps" → /apps', cmd('list apps') === '/apps');
ok('"run the demo" → /demo', cmd('run the demo') === '/demo');
ok('"status" → /status', cmd('status') === '/status');
ok('"self test" → /selftest', cmd('run a self test') === '/selftest');
ok('"clear the conversation" → /clear', cmd('clear the conversation') === '/clear');
ok('"what do you remember" → /memory', cmd('what do you remember') === '/memory');
ok('"help" → /help', cmd('help') === '/help');
ok('"say hello commander" → /say hello commander',
   cmd('say hello commander') === '/say hello commander');
ok('"open whatsapp" → /open whatsapp', cmd('open whatsapp') === '/open whatsapp');
ok('"launch chrome" → /open chrome', cmd('launch chrome') === '/open chrome');
ok('"do save the file" → /do save the file', cmd('do save the file') === '/do save the file');

sec('MUST NOT hijack (questions, greetings, phone device phrases)');
ok('"hello" stays conversation', cmd('hello') === null, cmd('hello'));
ok('"what is my name" stays conversation', cmd('what is my name') === null, cmd('what is my name'));
ok('"explain recursion" stays conversation', cmd('explain recursion') === null);
ok('"why is the sky blue" stays conversation', cmd('why is the sky blue') === null);
ok('"open youtube on my phone" → device-router territory',
   cmd('open youtube on my phone') === null, cmd('open youtube on my phone'));
ok('"find my phone" → device-router territory', cmd('find my phone') === null);
ok('"take a photo on my phone" → device-router territory',
   cmd('take a photo on my phone') === null);
ok('"notify my phone dinner is ready" → device-router territory',
   cmd('notify my phone dinner is ready') === null);
ok('"what did i just say" stays conversation', cmd('what did i just say') === null);
ok('"tell me about black holes" stays conversation', cmd('tell me about black holes') === null);
ok('"please open the window" (vague) stays conversation',
   cmd('please open the window') === null || cmd('please open the window') === '/open the window');
ok('"at 5pm remind me" (time-of-day) stays conversation', cmd('at 5pm remind me') === null);

sec('classifyLivePrompt — /screen auto-routing');
{
  let c = classifyLivePrompt('what is on this screen?');
  ok('question about the screen → ask', c?.kind === 'ask', JSON.stringify(c));
  c = classifyLivePrompt('summarise this page');
  ok('"summarise this page" → ask', c?.kind === 'ask', JSON.stringify(c));
  c = classifyLivePrompt('find the Save button');
  ok('"find the Save button" → find', c?.kind === 'find' && c.query === 'Save button', JSON.stringify(c));
  c = classifyLivePrompt('locate the send button');
  ok('"locate the send button" → find', c?.kind === 'find', JSON.stringify(c));
  c = classifyLivePrompt('open whatsapp');
  ok('"open whatsapp" → act, agent loop', c?.kind === 'act' && c.mode === 'task', JSON.stringify(c));
  c = classifyLivePrompt('close the browser and open chrome');
  ok('multi-step → agent loop', c?.kind === 'act' && c.mode === 'task', JSON.stringify(c));
  c = classifyLivePrompt('click the Send button');
  ok('single click → one-shot do', c?.kind === 'act' && c.mode === 'do', JSON.stringify(c));
  c = classifyLivePrompt('share my screen');
  ok('"share my screen" → live start', c?.kind === 'live' && c.action === 'start', JSON.stringify(c));
  c = classifyLivePrompt('stop sharing');
  ok('"stop sharing" → live stop', c?.kind === 'live' && c.action === 'stop', JSON.stringify(c));
  c = classifyLivePrompt('arm the automation');
  ok('"arm the automation" → command', c?.kind === 'command' && c.query === '/automation arm', JSON.stringify(c));
  c = classifyLivePrompt('/task open gmail and send a message');
  ok('slash passes through as command', c?.kind === 'command', JSON.stringify(c));
  c = classifyLivePrompt('find my phone');
  ok('"find my phone" on live → device-router territory (null)', c === null, JSON.stringify(c));
  c = classifyLivePrompt('open youtube on my phone');
  ok('"open youtube on my phone" → never desktop automation (null)',
     c === null, JSON.stringify(c));
  c = classifyLivePrompt('hello there');
  ok('plain greeting on live → ask fallback', c?.kind === 'ask', JSON.stringify(c));
}

sec('parseLiveNav — open /screen by voice');
{
  const nav = (t) => parseLiveNav(t);
  ok('"open the live screen" → nav', nav('open the live screen') !== null);
  ok('"take me to the live screen" → nav', nav('take me to the live screen') !== null);
  const withTask = nav('open the live screen and find the Save button');
  ok('"…and find the Save button" → prompt carried', withTask?.prompt === 'find the Save button',
     JSON.stringify(withTask));
  ok('"show me live" → nav', nav('show me live') !== null);
  ok('"go to live tv" → NOT nav (conversation)', nav('go to live tv') === null);
  ok('"open live on my phone" → NOT nav (device)', nav('open live on my phone') === null);
  ok('"live" alone → NOT nav', nav('live') === null);
}

sec('Bored + music — entertainment intents');
ok('"i am bored" → /bored', cmd('i am bored') === '/bored', cmd('i am bored'));
ok('"i\'m so bored" → /bored', cmd("i'm so bored") === '/bored', cmd("i'm so bored"));
ok('"this is boring" → /bored', cmd('this is boring') === '/bored', cmd('this is boring'));
ok('"entertain me" → /bored', cmd('entertain me') === '/bored', cmd('entertain me'));
ok('"play some music" → /music', cmd('play some music') === '/music', cmd('play some music'));
ok('"put on some music" → /music', cmd('put on some music') === '/music', cmd('put on some music'));
ok('"i want to listen to music" → /music',
   cmd('i want to listen to music') === '/music', cmd('i want to listen to music'));
ok('"play despacito by luis fonsi" → /music query',
   cmd('play despacito by luis fonsi') === '/music despacito by luis fonsi', cmd('play despacito by luis fonsi'));
ok('"play the song bohemian rhapsody" → /music query',
   cmd('play the song bohemian rhapsody') === '/music bohemian rhapsody', cmd('play the song bohemian rhapsody'));
ok('"play my workout playlist" → /music playlist query',
   cmd('play my workout playlist') === '/music workout playlist', cmd('play my workout playlist'));
ok('"play lean on on spotify" → /music … on spotify',
   cmd('play lean on on spotify') === '/music lean on on spotify', cmd('play lean on on spotify'));
ok('"open spotify" → /music open spotify (not a desktop app)',
   cmd('open spotify') === '/music open spotify', cmd('open spotify'));
ok('"open youtube music" → /music open youtube',
   cmd('open youtube music') === '/music open youtube', cmd('open youtube music'));
ok('"stop the music" → /media pause', cmd('stop the music') === '/media pause', cmd('stop the music'));
ok('"play music" STAYS /media play (resume)', cmd('play music') === '/media play', cmd('play music'));
ok('"i wanna play some game" STAYS /play', cmd('i wanna play some game') === '/play', cmd('i wanna play some game'));
ok('"is this song boring?" stays conversation (question, not the bored combo)',
   cmd('is this song boring') === null, cmd('is this song boring'));

sec('parsePageNav — every AURA page by voice');
{
  const pg = (t) => parsePageNav(t)?.page ?? null;
  ok('"open games" → /games', pg('open games') === '/games', pg('open games'));
  ok('"take me to the arcade" → /games', pg('take me to the arcade') === '/games');
  ok('"open the 3d models" → /models', pg('open the 3d models') === '/models', pg('open the 3d models'));
  ok('"take me to the 3d studio" → /models', pg('take me to the 3d studio') === '/models');
  ok('"open osint" → /osint', pg('open osint') === '/osint');
  ok('"open the database" → /db', pg('open the database') === '/db');
  ok('"open the companion" → /phone', pg('open the companion') === '/phone', pg('open the companion'));
  ok('"open master controls" → /controls', pg('open master controls') === '/controls');
  ok('"open the dev console" → /dev', pg('open the dev console') === '/dev');
  ok('"go home" → /', pg('go home') === '/', pg('go home'));
  ok('"what games can i play" → NOT nav (question → /play via interpreter)',
     pg('what games can i play') === null);
  ok('"open games on my phone" → NOT nav (device)', pg('open games on my phone') === null);
  ok('"open whatsapp" → NOT nav (desktop app)', pg('open whatsapp') === null);
  ok('"investigate this email" → NOT nav (osint query, no open verb)',
     pg('investigate this email') === null);
}

sec('parseChoice — numbered follow-ups');
{
  const ch = (t, n) => parseChoice(t, n);
  ok('"one" → pick 0', ch('one', 2)?.kind === 'pick' && ch('one', 2)?.index === 0);
  ok('"2" → pick 1', ch('2', 2)?.index === 1);
  ok('"number two" → pick 1', ch('number two', 3)?.index === 1);
  ok('"the second one" → pick 1', ch('the second one', 3)?.index === 1);
  ok('"3rd" → pick 2', ch('3rd', 3)?.index === 2);
  ok('"cancel" → cancel', ch('cancel', 2)?.kind === 'cancel');
  ok('"never mind" → cancel', ch('never mind', 2)?.kind === 'cancel');
  ok('"5" with 2 options → null (out of range)', ch('5', 2) === null);
  ok('"play music" → null (a real command, not a number)', ch('play music', 2) === null);
  ok('count 0 → null', ch('one', 0) === null);
}

sec('Game Studio — template recognition + idea extraction');
{
  ok('"snake" → snake', matchGameTemplate('snake') === 'snake');
  ok('"a flappy bird game" → flap', matchGameTemplate('a flappy bird game') === 'flap');
  ok('"tic-tac-toe" → tictactoe', matchGameTemplate('tic-tac-toe') === 'tictactoe');
  ok('"minesweeper" → mines', matchGameTemplate('minesweeper') === 'mines');
  ok('"tetris" → null (AI generates it)', matchGameTemplate('tetris') === null);
  ok('"a zombie racing game" → null', matchGameTemplate('a zombie racing game') === null);
  ok('idea: "create me a snake game" → snake',
     extractGameIdea('create me a snake game') === 'snake', extractGameIdea('create me a snake game'));
  ok('idea: "create a game about racing" → racing',
     extractGameIdea('create a game about racing') === 'racing');
  ok('idea: "create a game" → empty', extractGameIdea('create a game') === '');
}

sec('Game Studio + chat games — voice intents');
ok('"create me a snake game" → /gamegen snake',
   cmd('create me a snake game') === '/gamegen snake', cmd('create me a snake game'));
ok('"make me a racing game" → /gamegen racing', cmd('make me a racing game') === '/gamegen racing');
ok('"build tic tac toe" → /gamegen tic tac toe',
   cmd('build tic tac toe') === '/gamegen tic tac toe', cmd('build tic tac toe'));
ok('"generate a zombie game" → /gamegen zombie', cmd('generate a zombie game') === '/gamegen zombie');
ok('"create a game" → /gamegen (asks what kind)', cmd('create a game') === '/gamegen');
ok('"surprise me with a game" → /gamegen surprise',
   cmd('surprise me with a game') === '/gamegen surprise');
ok('"play snake" → /play snake', cmd('play snake') === '/play snake', cmd('play snake'));
ok('"play rock" → /cap rps rock', cmd('play rock') === '/cap rps rock');
ok('"rock paper scissors" → /cap rps', cmd('rock paper scissors') === '/cap rps');
ok('"play guess the number" → /cap guess', cmd('play guess the number') === '/cap guess');
ok('"guess 50" → /cap guess 50', cmd('guess 50') === '/cap guess 50');
ok('"play hangman" → /cap hangman', cmd('play hangman') === '/cap hangman');
ok('"letter e" → /cap hangman e', cmd('letter e') === '/cap hangman e');
ok('"word crane" → /cap wordle crane', cmd('word crane') === '/cap wordle crane');
ok('"quiz me" → /cap trivia', cmd('quiz me') === '/cap trivia');
ok('"answer true" → /cap trivia true', cmd('answer true') === '/cap trivia true');
ok('"make me a sandwich" stays conversation', cmd('make me a sandwich') === null);
ok('"generate a report" stays conversation', cmd('generate a report') === null);
ok('"guess what" stays conversation', cmd('guess what') === null);
ok('"letter to santa" stays conversation', cmd('letter to santa') === null);
ok('"answer the door" stays conversation', cmd('answer the door') === null);
ok('"play rock music" → /music (genre, not rps)', cmd('play rock music') === '/music');

sec('Game Forge — planned builds by voice (parallel to /gamegen)');
ok('"game forge" → /forge', cmd('game forge') === '/forge');
ok('"use forge" → /forge', cmd('use forge') === '/forge');
ok('"forge status" → /forge', cmd('forge status') === '/forge');
ok('"build me a first-person puzzle game with time reset" → /forge',
   cmd('build me a first-person puzzle game with time reset') === '/forge a first-person puzzle game with time reset',
   cmd('build me a first-person puzzle game with time reset'));
ok('"create a 3d game where you fly" → /forge',
   (cmd('create a 3d game where you fly') || '').startsWith('/forge'));
ok('"create a game where you jump platforms" → /forge',
   (cmd('create a game where you jump platforms') || '').startsWith('/forge'));
ok('"make a proper game" → /forge', cmd('make a proper game') === '/forge a proper game');
ok('"forge a game about echoes" → /forge …', cmd('forge a game about echoes') === '/forge a game about echoes');
ok('"forge edit make it darker" → /forge edit …',
   cmd('forge edit make it darker') === '/forge edit make it darker');
ok('"forge the game faster" → /forge edit faster',
   cmd('forge the game faster') === '/forge edit faster');
ok('"forge undo" → /forge undo', cmd('forge undo') === '/forge undo');
ok('"undo the last change in the forge game" → /forge undo',
   cmd('undo the last change in the forge game') === '/forge undo');
ok('"forge export" → /forge export', cmd('forge export') === '/forge export');
ok('"forge demo" → /forge demo', cmd('forge demo') === '/forge demo');
ok('"forge a sword" is not a game ask', cmd('forge a sword') === null);
ok('"i like to forge metal" stays conversation', cmd('i like to forge metal') === null);
ok('simple asks still go to the Studio',
   cmd('make me a snake game') === '/gamegen snake', cmd('make me a snake game'));
ok('bare "create a game" still offers generation', cmd('create a game') === '/gamegen');
ok('"build me a game about a cat" stays small (Studio)', cmd('build me a game about a cat') === '/gamegen a cat');
ok('"play some game" still opens /play', cmd('play some game') === '/play');
ok('"export the game" alone is not hijacked', cmd('export the game') === null);

sec('OSINT + database + 3D-list + flags — voice for the new pages');
ok('"investigate example.com" → /osint example.com',
   cmd('investigate example.com') === '/osint example.com', cmd('investigate example.com'));
ok('"look into evil.com" → /osint evil.com', cmd('look into evil.com') === '/osint evil.com');
ok('"run osint on me@x.com" → /osint me@x.com',
   cmd('run osint on me@x.com') === '/osint me@x.com', cmd('run osint on me@x.com'));
ok('"verify the moon landing was faked" → /osint verify …',
   cmd('verify the moon landing was faked') === '/osint verify the moon landing was faked');
ok('"osint status" → /osint status', cmd('osint status') === '/osint status');
ok('"show my osint runs" → /osint status', cmd('show my osint runs') === '/osint status');
ok('"what is osint" stays conversation', cmd('what is osint') === null);
ok('infer: email → self_audit/email',
   JSON.stringify(inferOsintTarget('a@b.com')) === '{"targetClass":"self_audit","targetType":"email","target":"a@b.com"}');
ok('infer: ip → entity_infra/ip',
   inferOsintTarget('8.8.8.8')?.targetType === 'ip');
ok('infer: domain → entity_infra/domain',
   inferOsintTarget('example.com')?.targetType === 'domain');
ok('infer: handle → entity_infra/handle',
   inferOsintTarget('somehandle')?.targetType === 'handle');
ok('infer: sentence → claim_verify/claim_text',
   inferOsintTarget('the moon is cheese')?.targetClass === 'claim_verify');
ok('"backup the database" → /db backup', cmd('backup the database') === '/db backup');
ok('"database status" → /db status', cmd('database status') === '/db status');
ok('"how big is the database" → /db status',
   cmd('how big is the database') === '/db status');
ok('"backup my files" stays conversation', cmd('backup my files') === null);
ok('"show my 3d models" → /3d list', cmd('show my 3d models') === '/3d list');
ok('"what 3d models do i have" → /3d list',
   cmd('what 3d models do i have') === '/3d list');
ok('"turn off the music" → /media pause', cmd('turn off the music') === '/media pause');
ok('"turn on the music" → /media play', cmd('turn on the music') === '/media play');

sec('parseFlagVoice — pages on/off by voice');
{
  const fl = (t) => parseFlagVoice(t);
  ok('"turn off the games page" → /flag off games', fl('turn off the games page') === '/flag off games');
  ok('"disable osint" → /flag off osint', fl('disable osint') === '/flag off osint');
  ok('"turn on the 3d models" → /flag on models', fl('turn on the 3d models') === '/flag on models');
  ok('"enable the companion" → /flag on phone', fl('enable the companion') === '/flag on phone');
  ok('"switch off dev console" → /flag off dev', fl('switch off dev console') === '/flag off dev');
  ok('"turn off the live screen" → /flag off live', fl('turn off the live screen') === '/flag off live');
  ok('bare "turn off live" → null (might mean stop sharing)', fl('turn off live') === null);
  ok('"turn off the wake word" → null (→ /wake via interpreter)', fl('turn off the wake word') === null);
  ok('"turn off my phone" → null (device-router)', fl('turn off my phone') === null);
  ok('"turn off the music" → null (→ /media via interpreter)', fl('turn off the music') === null);
}

console.log(`\n${'─'.repeat(56)}\n  PASS ${P}\tFAIL ${F}`);
process.exit(F ? 1 : 0);
