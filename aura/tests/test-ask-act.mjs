/**
 * NOVA :: ASK → ACT bridge tests
 * ==============================
 * Action phrasing is detected deterministically (shortcuts first, then verb
 * hints); questions stay questions even when they mention actions. Web goals
 * (URL / domain / "search for X") are extracted for the AURA browser; UI
 * targets ("find the Save button") are not.
 *
 *   node tests/test-ask-act.mjs
 */
import { ScreenAgent } from '../js/ai/screen-agent.js';

let P = 0, F = 0;
const ok = (cond, name) => { if (cond) { P++; } else { F++; console.error('FAIL:', name); } };
const agent = new ScreenAgent({ screen: null, ai: null, actions: null, config: null });
const ia = (t) => agent.interpretAction(t);

// ── actionable ──
ok(ia('click the Save button').actionable, 'click + button is actionable');
ok(ia('click the Save button').kind === 'click', '…kind click');
ok(ia('please scroll down').actionable, 'please + command verb is actionable');
ok(ia('type hello in the search box').kind === 'type', 'type + field → type');
ok(ia('close this tab').kind === 'shortcut', 'close this tab → shortcut');
ok(ia('close this tab').shortcut.steps[0].keys === 'ctrl+w', '…maps to ctrl+w');
ok(ia('save the file').actionable, 'save the file is actionable');
ok(ia('open https://example.com/docs').kind === 'browse', 'open URL → browse');
ok(ia('search for cheap flights to goa').kind === 'search', 'search for X → search');

// ── questions stay questions ──
ok(!ia('what does this error say?').actionable, 'what-question is not actionable');
ok(!ia('where is the save button?').actionable, 'where-question is not actionable');
ok(!ia('how do I save this file?').actionable, 'how-question beats the save shortcut');
ok(!ia('').actionable, 'empty is not actionable');
ok(!ia('the save button looks grey').actionable, 'observation without a verb is not actionable');
ok(!ia('can you see the icon?').actionable, 'can-you-see stays a question');

// ── web goals ──
{
  const w = ScreenAgent.webGoalOf('open https://example.com/docs?q=1');
  ok(w && w.url === 'https://example.com/docs?q=1' && w.kind === 'url', 'explicit URL extracted');
}
{
  const w = ScreenAgent.webGoalOf('go to example.com/pricing');
  ok(w && w.url === 'https://example.com/pricing', 'bare domain normalised');
}
{
  const w = ScreenAgent.webGoalOf('search for mars rover photos');
  ok(w && w.kind === 'search' && w.url.includes('mars%20rover%20photos'), 'search query encoded');
}
ok(ScreenAgent.webGoalOf('find the Save button') === null, 'UI target is not a web goal');
ok(ScreenAgent.webGoalOf('find refund policy on this page') === null, 'on-page find is not a web goal');
ok(ScreenAgent.webGoalOf('what is on my screen') === null, 'plain question is not a web goal');
ok(ScreenAgent.webGoalOf('') === null, 'empty is not a web goal');
ok(ScreenAgent.webGoalOf('search') === null, 'bare "search" is not a web goal');

console.log(`test-ask-act: ${P} passed, ${F} failed`);
process.exit(F ? 1 : 0);
