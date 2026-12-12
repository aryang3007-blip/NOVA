/**
 * NOVA :: Phase 0 reading-thread
 * ==============================
 * The vertical rule that draws itself down the left margin as you scroll,
 * with a marker that rides the tip and names the era you are currently in.
 *
 * The maths is the whole feature, and it is invisible in a screenshot, so it
 * is pinned here instead: progress at top / middle / bottom, clamping on
 * over-scroll, reset on scroll-back, and the era label switching over.
 *
 * Run: node tests/test-phase0-thread.mjs
 */
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
process.chdir(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'));
const html = readFileSync('phase0.html','utf8');
const src = [...html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)]
  .map(m=>m[1]).filter(s=>s.trim()).pop();

const mk=(id,top=0)=>({
  id, _top:top, textContent:'', _cls:new Set(), style:{}, listeners:{},
  classList:{add(c){this.$=this.$||new Set();this.$.add(c)},
             remove(c){this.$=this.$||new Set();this.$.delete(c)},
             contains(c){return (this.$||new Set()).has(c)}},
  getBoundingClientRect(){return {top:this._top}},
  addEventListener(){},
});
const eras=['THE FOUNDATION','THE WORKBENCH','THE SURFACES','THE ORCHESTRATION']
  .map((t,i)=>{const e=mk('era'+i,i*2000); e.textContent=' '+t+' '; return e;});
const els={ 'thread-fill':mk('fill'), 'thread-tip':mk('tip'), 'thread-era':mk('era') };
globalThis.document={
  getElementById:id=>els[id]||null,
  querySelectorAll:sel=>sel==='.era'?eras:[],
  documentElement:{scrollHeight:10000},
};
const handlers={};
globalThis.window={innerHeight:1000,scrollY:0,
  addEventListener:(t,f)=>{handlers[t]=f}};
globalThis.requestAnimationFrame=f=>{f();return 1};

new Function(src)();

let pass=0,fail=0;
const ck=(n,c,extra='')=>{c?(pass++,console.log('  \x1b[32m✓\x1b[0m',n)):(fail++,console.log('  \x1b[31m✗\x1b[0m',n,extra));};

ck('at top: fill is 0%', els['thread-fill'].style.height==='0%', els['thread-fill'].style.height);
ck('at top: tip is 0%', els['thread-tip'].style.top==='0%', els['thread-tip'].style.top);
// AT THE TOP you are inside the first era, so a label is CORRECT here.
ck('at top: first era is labelled',
   els['thread-era'].classList.contains('on'));
ck('at top: label names the first era',
   /FOUNDATION/.test(els['thread-era'].textContent||''),
   JSON.stringify(els['thread-era'].textContent));
ck('scroll listener was bound', typeof handlers.scroll==='function');

globalThis.window.scrollY=4500;
handlers.scroll();
const mid = parseFloat(els['thread-fill'].style.height);
ck('mid-scroll: fill tracks progress (~50%)', mid>45 && mid<55, mid+'%');
ck('mid-scroll: tip matches fill', els['thread-tip'].style.top===els['thread-fill'].style.height);
ck('mid-scroll: era label is showing', els['thread-era'].classList.contains('on'));
ck('mid-scroll: era label names an era',
   /FOUNDATION|WORKBENCH|SURFACES|ORCHESTRATION/.test(els['thread-era'].textContent||''),
   JSON.stringify(els['thread-era'].textContent));

globalThis.window.scrollY=9000;
handlers.scroll();
ck('at bottom: fill is exactly 100%', els['thread-fill'].style.height==='100%', els['thread-fill'].style.height);

globalThis.window.scrollY=999999;
handlers.scroll();
ck('over-scroll clamps to 100%', els['thread-fill'].style.height==='100%');

globalThis.window.scrollY=0;
handlers.scroll();
ck('scroll back to top resets to 0%', els['thread-fill'].style.height==='0%');

ck('resize listener bound', typeof handlers.resize==='function');

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail?1:0);
