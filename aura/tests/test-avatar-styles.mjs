/**
 * AURA :: Avatar body — both styles must actually build
 * -----------------------------------------------------
 * Regression test for the bug that shipped in 85da348: the anime body never
 * rendered, and selecting it made the avatar disappear entirely.
 *
 * The cause was `headWire`. The legacy body builds it as a Mesh with a
 * material; the anime builder replaced it with a bare Object3D "so callers
 * keep working without a null check" — but applyOutfit() and _pose() both
 * write `headWire.material.color` / `.opacity`. The first frame after init()
 * threw, init() never completed, and the canvas stayed blank.
 *
 * These tests drive the REAL AvatarBody through init(), a render loop and the
 * public style controls, with three.js replaced by a stub renderer (there is
 * no WebGL context in CI). Geometry construction, material assignment and the
 * per-frame code all run for real — only the GL draw is faked.
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

let pass = 0, fail = 0;
const ok = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`  \x1b[32m✓\x1b[0m ${name}`); }
  else { fail++; console.log(`  \x1b[31m✗\x1b[0m ${name} ${extra}`); }
};
const section = (t) => console.log(`\n\x1b[36m▸ ${t}\x1b[0m`);

const ROOT = path.resolve(import.meta.dirname, '..');
const THREE_PATH = path.join(ROOT, 'vendor/three.module.js');

/* ── environment ────────────────────────────────────────────────────── */
const store = {};
globalThis.localStorage = {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
  removeItem: (k) => { delete store[k]; },
};
globalThis.requestAnimationFrame = () => 0;
globalThis.cancelAnimationFrame = () => {};
globalThis.performance = { now: () => Date.now() };
globalThis.window = {
  addEventListener() {}, removeEventListener() {},
  devicePixelRatio: 1, innerWidth: 1200, innerHeight: 800,
  matchMedia: () => ({ matches: false, addEventListener() {} }),
};
globalThis.document = {
  addEventListener() {}, removeEventListener() {},
  body: { appendChild() {} },
  getElementById: () => null, querySelector: () => null,
  createElement: () => ({ style: {}, getContext: () => null }),
  createElementNS: () => ({ style: {}, getContext: () => null }),
};

/**
 * A copy of avatar-body.js with its three.js import redirected to a stub
 * renderer and its relative imports made absolute. We copy rather than
 * monkey-patch because an ES module namespace cannot be redefined.
 */
const shimDir = fs.mkdtempSync(path.join(os.tmpdir(), 'aura-avatar-'));
const shimPath = path.join(shimDir, 'three-stub.mjs');
const bodyPath = path.join(shimDir, 'avatar-body-under-test.mjs');

fs.writeFileSync(shimPath, `
import * as THREE from ${JSON.stringify(THREE_PATH)};
class StubRenderer {
  constructor() {
    this.domElement = { style: {}, addEventListener() {}, removeEventListener() {} };
    this.shadowMap = { enabled: false, type: 0 };
    this.info = { render: {}, memory: {} };
    this.capabilities = { isWebGL2: true, getMaxAnisotropy: () => 1 };
    this.outputColorSpace = 'srgb'; this.toneMapping = 0;
  }
  setPixelRatio() {} setSize() {} setClearColor() {} render() {} dispose() {}
  compile() {} setAnimationLoop() {} setRenderTarget() {} getPixelRatio() { return 1; }
  getContext() { return {}; }
}
export const patched = { ...THREE, WebGLRenderer: StubRenderer };
export default patched;
`);

fs.writeFileSync(bodyPath, fs.readFileSync(path.join(ROOT, 'js/avatar/avatar-body.js'), 'utf8')
  .replace("await import('../../vendor/three.module.js')",
           `await import(${JSON.stringify(shimPath)}).then(m => m.patched)`)
  .replace(/from '\.\.\/core\//g, `from '${ROOT}/js/core/`)
  .replace(/from '\.\/anime\.js'/g, `from '${ROOT}/js/avatar/anime.js'`)
  .replace(/from '\.\/outfits\.js'/g, `from '${ROOT}/js/avatar/outfits.js'`));

const { config } = await import(path.join(ROOT, 'js/core/config.js'));
const { AvatarBody } = await import(bodyPath);

const mkEl = () => ({ clientWidth: 480, clientHeight: 480, appendChild() {}, style: {} });
const count = (av) => {
  let meshes = 0, tris = 0;
  av.root?.traverse?.((o) => {
    if (o.isMesh) { meshes++; const p = o.geometry?.attributes?.position; tris += p ? p.count / 3 : 0; }
  });
  return { meshes, tris: Math.round(tris) };
};

/* ── 1. the anime body builds ────────────────────────────────────────── */
section('the anime body builds and survives its first frame');
{
  config.set('avatarStyle', 'anime');
  store['aura.config.v1'] = JSON.stringify({ ...config.get(), avatarStyle: 'anime' });
  const av = new AvatarBody(mkEl());
  ok('the style resolves to anime', av.style === 'anime', av.style);

  let threw = null;
  try { await av.init(); } catch (e) { threw = e; }
  ok('init() does not throw', threw === null, threw?.message || '');
  ok('init() reports success', av.ok === true);
  ok('a scene graph exists', !!av.root);
  const { meshes, tris } = count(av);
  ok('it builds real geometry', meshes > 20, `${meshes} meshes`);
  ok('the mesh count is plausible', tris > 1000, `${tris} tris`);

  // The exact crash: per-frame material writes.
  let frameErr = null;
  try { for (let i = 0; i < 90; i++) { av.time = i / 60; av._pose?.(1 / 60); } }
  catch (e) { frameErr = e; }
  ok('90 frames run without throwing', frameErr === null, frameErr?.message || '');
}

/* ── 2. the legacy body still builds ─────────────────────────────────── */
section('the legacy body is still intact');
{
  config.set('avatarStyle', 'legacy');
  store['aura.config.v1'] = JSON.stringify({ ...config.get(), avatarStyle: 'legacy' });
  const av = new AvatarBody(mkEl());
  ok('the style resolves to legacy', av.style === 'legacy', av.style);
  let threw = null;
  try { await av.init(); } catch (e) { threw = e; }
  ok('init() does not throw', threw === null, threw?.message || '');
  ok('init() reports success', av.ok === true);
  const { meshes, tris } = count(av);
  ok('it still builds geometry', meshes > 20, `${meshes} meshes`);
  ok('tri count is plausible', tris > 1000, `${tris} tris`);

  let frameErr = null;
  try { for (let i = 0; i < 90; i++) { av.time = i / 60; av._pose?.(1 / 60); } }
  catch (e) { frameErr = e; }
  ok('90 frames run without throwing', frameErr === null, frameErr?.message || '');
}

/* ── 3. the contract that was broken ────────────────────────────────── */
section('every part applyOutfit() recolours actually has a material');
{
  for (const style of ['anime', 'legacy']) {
    config.set('avatarStyle', style);
    store['aura.config.v1'] = JSON.stringify({ ...config.get(), avatarStyle: style });
    const av = new AvatarBody(mkEl());
    await av.init();

    // applyOutfit() writes .material.color on these; _pose() writes .opacity.
    const needsMaterial = ['headWire', 'mouthMesh', 'groundRing'];
    for (const k of needsMaterial) {
      const v = av[k];
      ok(`[${style}] ${k} has a material`, !!v?.material,
         v ? 'object present but .material missing' : 'not built');
    }
    // keyLight is a Light and carries .color directly, not .material.
    ok(`[${style}] keyLight has a colour`, !!av.keyLight?.color);
    ok(`[${style}] bodyMat exists`, !!av.bodyMat?.color);
    ok(`[${style}] headMat exists`, !!av.headMat?.color);
    ok(`[${style}] eyes have iris materials`,
       Array.isArray(av.eyes) && av.eyes.every((e) => e?.iris?.material));
    ok(`[${style}] brows have mesh materials`,
       Array.isArray(av.brows) && av.brows.every((b) => b?.mesh?.material));
  }
}

/* ── 4. the Settings controls work on the anime body ─────────────────── */
section('style, hair, outfit and solid toggles work on the anime body');
{
  config.set('avatarStyle', 'anime');
  store['aura.config.v1'] = JSON.stringify({ ...config.get(), avatarStyle: 'anime' });
  const av = new AvatarBody(mkEl());
  await av.init();
  const cases = [
    ['applyHair', ['long', 'match']],
    ['applyHair', ['short', 'match']],
    ['applyBodyType', ['feminine']],
    ['applyBodyType', ['masculine']],
    ['applyBodyType', ['neutral']],
    ['applyOutfit', ['suit', 'cyan']],
    ['applyAccessory', ['none']],
    ['setSolid', [false]],
    ['setSolid', [true]],
  ];
  for (const [fn, args] of cases) {
    let err = null;
    try { av[fn]?.(...args); } catch (e) { err = e; }
    ok(`${fn}(${args.join(', ')})`, err === null, err?.message || '');
  }
  // And the frame still runs after all that mutation.
  let frameErr = null;
  try { for (let i = 0; i < 60; i++) av._pose?.(1 / 60); } catch (e) { frameErr = e; }
  ok('frames still run after every control was used', frameErr === null, frameErr?.message || '');
}

/* ── 5. the source keeps the fix ─────────────────────────────────────── */
section('the source of truth keeps both fixes');
{
  const src = fs.readFileSync(path.join(ROOT, 'js/avatar/avatar-body.js'), 'utf8');
  // headWire must be a Mesh with a material in the anime branch, not Object3D.
  ok('anime headWire is a Mesh, not a bare Object3D',
     /this\.headWire = new T\.Mesh\(new T\.BufferGeometry\(\),/.test(src),
     'expected an invisible Mesh');
  ok('the recolour is null-safe', /this\.headWire\?\.material\?\.color\?\.copy\?\.\(c\)/.test(src));
  ok('the energy pulse is null-safe', /if \(this\.headWire\?\.material\) this\.headWire\.material\.opacity/.test(src));
  ok('no bare Object3D is assigned to headWire',
     !/this\.headWire = new T\.Object3D\(\)/.test(src));
}

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
try { fs.rmSync(shimDir, { recursive: true, force: true }); } catch { /* temp */ }
process.exit(fail ? 1 : 0);
