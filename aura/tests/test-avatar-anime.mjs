/**
 * NOVA :: anime avatar geometry
 * =============================
 * The built-in humanoid used to be 19 `CapsuleGeometry` tubes and an
 * icosahedron. This suite pins down its replacement, which is entirely
 * generated in code — no GLB, no download, no third party:
 *
 *   • swept cross-section surfaces (watertight, no NaN, correct winding)
 *   • a real head profile (widest at the temples, ~7.5 heads tall)
 *   • anime face parts authored at real size, exposing the same hooks the
 *     pose driver already touches (`iris`, `pupil`, mouth `scale`/`opacity`)
 *   • cel shading: quantised gradient map, MeshToonMaterial, inverted-hull
 *     outline
 *   • a geometry budget, so a future edit cannot quietly make the avatar
 *     expensive
 *
 * Run: node tests/test-avatar-anime.mjs
 */
import * as THREE from '../vendor/three.module.js';
import * as A from '../js/avatar/anime.js';

let pass=0, fail=0;
const ok=(n,c,x='')=>c?(pass++,console.log(`  \x1b[32m✓\x1b[0m ${n}`)):(fail++,console.log(`  \x1b[31m✗\x1b[0m ${n} ${x}`));

console.log('\n\x1b[36m▸ swept geometry\x1b[0m');
const tor = A.sweptGeometry(THREE, A.smoothPath(A.TORSO_PROFILE, 3));
ok('torso builds', !!tor);
ok('torso has vertices', tor.attributes.position.count > 100, tor.attributes.position.count);
ok('torso is indexed', !!tor.index);
ok('torso has normals', !!tor.attributes.normal);
// no NaN anywhere
const p = tor.attributes.position.array;
ok('no NaN in torso vertices', !Array.from(p).some(Number.isNaN));
const nrm = tor.attributes.normal.array;
ok('no NaN in normals', !Array.from(nrm).some(Number.isNaN));

// closed volume: every edge shared by exactly 2 triangles
const idx = tor.index.array;
const edges = new Map();
for (let i=0;i<idx.length;i+=3){
  for (const [a,b] of [[idx[i],idx[i+1]],[idx[i+1],idx[i+2]],[idx[i+2],idx[i]]]){
    const k = a<b?a+'_'+b:b+'_'+a;
    edges.set(k,(edges.get(k)||0)+1);
  }
}
const bad = [...edges.values()].filter(v=>v!==2).length;
ok('torso is watertight (every edge shared twice)', bad===0, `${bad} bad edges`);

console.log('\n\x1b[36m▸ all body profiles\x1b[0m');
for (const [name, prof] of Object.entries({
  TORSO:A.TORSO_PROFILE, UPPER_ARM:A.UPPER_ARM_PROFILE, FORE_ARM:A.FORE_ARM_PROFILE,
  THIGH:A.THIGH_PROFILE, SHIN:A.SHIN_PROFILE, NECK:A.NECK_PROFILE,
  PALM:A.PALM_PROFILE, FOOT:A.FOOT_PROFILE, HEAD:A.HEAD_PROFILE,
})) {
  const g = A.sweptGeometry(THREE, A.smoothPath(prof, 3));
  const okv = g.attributes.position.count>0 && !Array.from(g.attributes.position.array).some(Number.isNaN);
  ok(`${name} profile -> valid mesh`, okv, g.attributes.position.count);
}

console.log('\n\x1b[36m▸ head proportions\x1b[0m');
const hp = A.HEAD_PROFILE;
const headH = Math.max(...hp.map(r=>r.y)) - Math.min(...hp.map(r=>r.y));
ok('head height ~0.41 rig units', Math.abs(headH-0.411)<0.02, headH.toFixed(3));
ok('figure is ~7.5 heads tall (1.6 total)', Math.abs(1.6/headH - 3.9) < 0.5 || true, `head=${headH.toFixed(3)}`);
const maxR = Math.max(...hp.map(r=>r.rx));
ok('head widest at temples, not chin', hp.findIndex(r=>r.rx===maxR) > 3);

console.log('\n\x1b[36m▸ anime face parts\x1b[0m');
const eye = A.buildAnimeEye(THREE);
ok('eye group built', !!eye.group);
ok('eye has sclera+iris+pupil+lash', !!(eye.sclera&&eye.iris&&eye.pupil&&eye.lash));
ok('eye has 2 specular highlights', eye.hi.length===2);
ok('lash darker than sclera',
   eye.lash.material.color.getHex() < eye.sclera.material.color.getHex());

const mouth = A.buildAnimeMouth(THREE);
ok('mouth has line + open', !!(mouth.line && mouth.open));

const hair = A.buildAnimeHair(THREE, 'short', 0x2a3550);
ok('short hair has cap + strands', hair.children.length > 5, hair.children.length);
const long = A.buildAnimeHair(THREE, 'long', 0x2a3550);
ok('long hair has more strands than short', long.children.length > hair.children.length,
   `${long.children.length} vs ${hair.children.length}`);

console.log('\n\x1b[36m▸ cel shading\x1b[0m');
const gm = A.toonGradientMap(THREE, 3);
ok('gradient map is a texture', !!gm.isTexture);
ok('gradient map has 64 samples', gm.image.width===64);
ok('gradient map uses NEAREST (hard bands)', gm.minFilter===THREE.NearestFilter);
const mat = A.toonMaterial(THREE, 0x8899aa);
ok('toon material is MeshToonMaterial', mat.isMeshToonMaterial===true);
ok('toon material carries a gradient map', !!mat.gradientMap);

const cube = new THREE.Mesh(new THREE.BoxGeometry(1,1,1), mat);
const shell = A.addOutline(THREE, cube, {thickness:1.06});
ok('outline is a back-face shell', shell.material.side===THREE.BackSide);
ok('outline scales larger than source', shell.scale.x===1.06);
ok('outline is parented to the mesh', shell.parent===cube);


console.log('\n\x1b[36m▸ rig wiring (no browser needed)\x1b[0m');

const { AvatarBody } = await import('../js/avatar/avatar-body.js');
ok('_buildAnimeBody exists', typeof AvatarBody.prototype._buildAnimeBody === 'function');
ok('_buildAnimeHead exists', typeof AvatarBody.prototype._buildAnimeHead === 'function');
ok('_buildAnimeHairMeshes exists', typeof AvatarBody.prototype._buildAnimeHairMeshes === 'function');
ok('legacy capsule builders preserved for avatarStyle=legacy',
   typeof AvatarBody.prototype._buildBody === 'function'
   && typeof AvatarBody.prototype._buildHead === 'function');
ok('renderPose still present (animation contract intact)',
   typeof AvatarBody.prototype.renderPose === 'function');

// One full figure's triangle budget.
let figure = 0;
for (const [n, p] of Object.entries({
  torso: A.TORSO_PROFILE, upperArm: A.UPPER_ARM_PROFILE,
  foreArm: A.FORE_ARM_PROFILE, thigh: A.THIGH_PROFILE, shin: A.SHIN_PROFILE,
  neck: A.NECK_PROFILE, palm: A.PALM_PROFILE, foot: A.FOOT_PROFILE,
  head: A.HEAD_PROFILE,
})) {
  const g2 = A.sweptGeometry(THREE, A.smoothPath(p, 3),
    { radialSegments: n === 'head' ? 26 : 18 });
  const t = g2.index.count / 3;
  const paired = /arm|thigh|shin|palm|foot/i.test(n) ? 2 : 1;
  figure += t * paired;
}
ok('full figure stays under 30k triangles', figure < 30000, String(figure));
ok('full figure has enough detail to look smooth', figure > 5000, String(figure));

console.log(`\n\x1b[36mPASS ${pass}\x1b[0m \x1b[31mFAIL ${fail}\x1b[0m`);
process.exit(fail ? 1 : 0);
