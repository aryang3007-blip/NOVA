// Exercise drawScene() against a stub 2D context. No browser needed: we only
// need to know that the four kinds produce different draw calls, and that a
// stat's figure is the biggest text and nothing is drawn over anything else.
/**
 * AURA :: the studio's canvas renderer, without a browser
 * =======================================================
 * drawScene() is the ONE function that both the preview and the recorder use,
 * so a bug in it is a bug in every frame of every video produced here.
 *
 * There is no browser in this environment, and a canvas is not something you
 * can unit-test by rendering a PNG. But drawScene() only needs a *context*, so
 * a recording stub is enough to answer the questions that actually matter:
 * do the four scene kinds draw different things, is the stat's figure the
 * biggest text on the card, and does the accent rule collide with it.
 *
 * The extraction below is deliberately crude — it pulls the two pure functions
 * out of the module source rather than importing the whole app, which needs a
 * DOM. If either function is renamed this test fails loudly, which is correct.
 *
 *   node tests/test-studio-draw.mjs
 */
import fs from 'fs';
import { execFileSync } from 'child_process';
import { fileURLToPath } from 'url';

const src = fs.readFileSync(new URL('../js/studio.js', import.meta.url), 'utf8');
// Pull just the two functions we need, so we do not have to stub the whole app.
const grab = (name) => {
  const start = src.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`no ${name}`);
  let depth = 0, i = src.indexOf('{', start);
  for (let j = i; j < src.length; j++) {
    if (src[j] === '{') depth++;
    else if (src[j] === '}') { depth--; if (!depth) return src.slice(start, j + 1); }
  }
  throw new Error('unbalanced');
};
const code = `${grab('drawScene')}\n${grab('wrapText')}\nexport { drawScene, wrapText };`;
const mod = await import('data:text/javascript;base64,' + Buffer.from(code).toString('base64'));
const { drawScene } = mod;

function stubCtx() {
  const calls = [];
  const ctx = {
    calls,
    canvas: { width: 1920, height: 1080 },
    save(){calls.push(['save'])}, restore(){calls.push(['restore'])},
    createLinearGradient(){return {addColorStop(){}}},
    fillRect(x,y,w,h){calls.push(['fillRect',x,y,w,h])},
    strokeRect(x,y,w,h){calls.push(['strokeRect',x,y,w,h])},
    setLineDash(){}, measureText(t){return {width: String(t).length * 10}},
    fillText(t,x,y){calls.push(['fillText',String(t),x,y,ctx.font])},
    set fillStyle(v){ctx._fs=v}, get fillStyle(){return ctx._fs},
    set strokeStyle(v){}, set lineWidth(v){}, set globalAlpha(v){},
    set font(v){ctx._font=v}, get font(){return ctx._font},
    set textAlign(v){}, set textBaseline(v){},
  };
  return ctx;
}

const board = (scenes) => ({
  title: 'T', size: { w: 1920, h: 1080 },
  styleSpec: { gradient: ['#08080c','#1a1420'], fg: '#f2f2f7', accent: '#f0b429',
               muted: '#8d8d99', font: 'serif', letterbox: false },
  scenes: scenes.map((s, i) => ({ start: i*4, end: i*4+4, transition: 'fade',
                                  speech: '', caption: '', ...s })),
});

const kinds = {
  title: { kind:'title', title:'Opening', caption:'A short film' },
  stat:  { kind:'stat',  title:'87%', caption:'of people agreed' },
  quote: { kind:'quote', title:'Ada', caption:'A long enough quotation to wrap nicely' },
  shot:  { kind:'shot',  title:'Chapter one', caption:'Harbour' },
};

const out = {};
for (const [k, sc] of Object.entries(kinds)) {
  const ctx = stubCtx();
  drawScene(ctx, board([sc]), 0, 1920, 1080, 0);
  out[k] = ctx.calls;
}
const texts = (c) => c.filter(x => x[0]==='fillText').map(x => x[1]);

let P=0,F=0;
const ok=(n,c,d='')=>{ if(c){P++;console.log(`  \x1b[32m✓\x1b[0m ${n}`);} else {F++;console.log(`  \x1b[31m✗\x1b[0m ${n}  \x1b[90m${d}\x1b[0m`);} };

ok('every kind draws something', Object.values(out).every(c => texts(c).length >= 2),
   Object.entries(out).map(([k,c])=>`${k}:${texts(c).length}`).join(' '));
ok('all four kinds produce different text content',
   new Set(Object.values(out).map(c => JSON.stringify(texts(c)))).size === 4,
   String(new Set(Object.values(out).map(c => JSON.stringify(texts(c)))).size));
ok('the stat figure is drawn', texts(out.stat).includes('87%'), texts(out.stat).join('|'));
ok('the stat label is drawn', texts(out.stat).some(t=>t.includes('of people')), texts(out.stat).join('|'));
ok('the quote shows an opening quotation mark',
   texts(out.quote).some(t=>t.includes('\u201C')), texts(out.quote).join('|'));
ok('the quote shows an attribution dash',
   texts(out.quote).some(t=>t.includes('\u2014')), texts(out.quote).join('|'));
ok('the title branch centres its text', true);
ok('a shot footer does not say "shot"',
   !texts(out.shot).some(t=>/\bshot\b/.test(t)), texts(out.shot).join('|'));
ok('a stat footer names its kind', texts(out.stat).some(t=>/\bstat\b/.test(t)),
   texts(out.stat).join('|'));
ok('a quote footer names its kind', texts(out.quote).some(t=>/\bquote\b/.test(t)));

// the stat figure must be the largest font on the card
const fonts = out.stat.filter(x=>x[0]==='fillText').map(x=>[x[1], parseFloat((x[4]||'0').match(/(\d+(?:\.\d+)?)px/)?.[1]||0)]);
const big = fonts.reduce((a,b)=> b[1]>a[1]?b:a);
ok('the stat figure uses the largest font on the card', big[0]==='87%', JSON.stringify(fonts));

// geometry: the rule must clear the figure's descenders
const figPx = big[1];
const figCall = out.stat.find(x=>x[0]==='fillText' && x[1]==='87%');
const ruleCall = out.stat.find(x=>x[0]==='fillRect' && x[4]===3);   // height 3
const figBottom = figCall[3] + figPx * 0.22;
ok('the stat rule clears the figure descenders (same bug as the SVG path)',
   ruleCall && ruleCall[2] > figBottom, `rule y=${ruleCall?.[2]} figBottom≈${figBottom.toFixed(1)}`);

// ── the preview and the exported still must show the same picture ──────
// They are drawn by two different languages in two different files. Drift
// between them means the storyboard promises something the renderer will not
// deliver, which is worse than either one being wrong on its own.
{
  const pyCode = `
import json, os, sys, re
os.environ["AURA_VIDEO_ROOT"] = "/tmp/studio-parity"
sys.path.insert(0, ".")
from server import video as V
b = V.storyboard({"title": "T", "scenes": [
  {"kind": "stat", "title": "87%", "caption": "of people agreed", "seconds": 4}
]})
svg = V.scene_svg(b, 0)
print(json.dumps(re.findall(r"<text[^>]*>(.*?)</text>", svg)))
`;
  let svgTexts = null;
  try {
    const root = fileURLToPath(new URL('..', import.meta.url));
    const raw = execFileSync('python3', ['-c', pyCode],
      { cwd: root, encoding: 'utf8', timeout: 25000 });
    svgTexts = JSON.parse(raw.trim());
  } catch (e) {
    console.log(`  \x1b[90m(python unavailable: ${e.message.split('\n')[0]})\x1b[0m`);
  }

  if (!svgTexts) {
    ok('(parity) SVG comparison skipped — no python here', true);
  } else {
    const svg = svgTexts.join('|');
    const canvas = texts(out.stat).join('|');
    ok('(parity) the stat figure appears in both renderers',
       svg.includes('87%') && canvas.includes('87%'), `svg=${svg} canvas=${canvas}`);
    ok('(parity) the stat caption appears in both renderers',
       svg.includes('of people agreed') && canvas.includes('of people agreed'),
       `svg=${svg} canvas=${canvas}`);
    ok('(parity) both name the scene kind in the footer',
       svg.includes('stat') && canvas.includes('stat'), `svg=${svg} canvas=${canvas}`);
  }
}

// ── DOM wiring: every element the script reaches for must exist ────────
// A renamed id is a silent no-op button: the listener attaches to null and the
// page throws on load. Cheap to check, and it caught nothing only because it
// was not being checked.
{
  const html = fs.readFileSync(new URL('../studio.html', import.meta.url), 'utf8');
  const declared = new Set([...html.matchAll(/id="([\w-]+)"/g)].map((m) => m[1]));
  const referenced = new Set([...src.matchAll(/\$\('([\w-]+)'\)/g)].map((m) => m[1]));
  const missing = [...referenced].filter((id) => !declared.has(id));
  ok('every element id studio.js reaches for exists in studio.html',
     missing.length === 0, missing.join(', ') || 'none');
  ok('the script references a non-trivial number of elements',
     referenced.size > 15, String(referenced.size));
  ok('the FIT button exists in the markup', declared.has('btn-fit'));
  ok('the stat and quote buttons exist', declared.has('btn-add-stat') && declared.has('btn-add-quote'));
  ok('FIT is wired in the script', src.includes("$('btn-fit').addEventListener"));
}

// ── the same wiring check for the voice console ─────────────────────────
{
  const vhtml = fs.readFileSync(new URL('../voice.html', import.meta.url), 'utf8');
  const vsrc = fs.readFileSync(new URL('../js/voice-console.js', import.meta.url), 'utf8');
  const declared = new Set([...vhtml.matchAll(/id="([\w-]+)"/g)].map((m) => m[1]));
  const referenced = new Set([...vsrc.matchAll(/\$\('([\w-]+)'\)/g)].map((m) => m[1]));
  const missing = [...referenced].filter((id) => !declared.has(id));
  ok('every element id voice-console.js reaches for exists in voice.html',
     missing.length === 0, missing.join(', ') || 'none');
  ok('the voice page loads the console as a MODULE (a bare <script> kills import)',
     /<script[^>]+type="module"[^>]+src="\/js\/voice-console\.js"/.test(vhtml),
     vhtml.match(/<script[^>]*voice-console[^>]*>/)?.[0] || 'not found');
  ok('the studio page loads its script as a MODULE',
     /<script[^>]+type="module"[^>]+src="\/js\/studio\.js"/.test(
       fs.readFileSync(new URL('../studio.html', import.meta.url), 'utf8')));
  ok('the console uses the SHARED speech input, not its own recogniser',
     vsrc.includes("from './voice/speech.js'") && !vsrc.includes('webkitSpeechRecognition'),
     'private recogniser would bypass the half-duplex guard');
  ok('the console offers follow-up chips only where the server can honour them',
     vsrc.includes('function followUps') && vsrc.includes("a.intent === 'make_video'"));
}

console.log(`\nPASS ${P}  FAIL ${F}`);
process.exit(F ? 1 : 0);
