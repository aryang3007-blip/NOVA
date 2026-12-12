/**
 * NOVA :: Anime anatomy + cel shading (built in code, no assets)
 * ==============================================================
 * WHY THIS FILE EXISTS
 * --------------------
 * The first humanoid was 19 `CapsuleGeometry` primitives and an icosahedron.
 * A capsule is a tube: it cannot express a deltoid, a calf, a waist taper or a
 * jawline. That is why the model read as a pill-man in armour, and no amount
 * of shading fixes a silhouette built out of tubes.
 *
 * This module replaces the primitives with *swept surfaces*: a hand-authored
 * cross-section profile is swept along each limb, radii interpolated down its
 * length, so shoulders FLOW into arms and the leg tapers into the ankle
 * instead of two cylinders intersecting. Everything is generated at runtime
 * from numbers in this file — no GLB, no download, no third party.
 *
 * WHY ANIME IS THE RIGHT TARGET
 * -----------------------------
 * Photorealism needs scanned skin, subsurface scattering and hair cards —
 * assets, not code. Anime deliberately simplifies away every one of those:
 * flat colour, one clean shadow edge, a rim light, and an outline. All four
 * are shading math, so **code can genuinely get to the anime look**, where it
 * cannot get to a photoreal human. That is not a shortcut, it is the one
 * style where procedural geometry competes on merit.
 *
 * The toon treatment reuses the project's existing `mtoon.js` idiom (stepped
 * diffuse, rim, inverted-hull outline) rather than inventing a second one.
 *
 * @module avatar/anime
 */

/* ────────────────────────────────────────────────────────────────────────────
 * 1. SWEPT LIMB GEOMETRY
 * ──────────────────────────────────────────────────────────────────────────── */

/**
 * Build a swept surface from cross-sections.
 *
 * Each ring is a closed loop of `radialSegments` points. Ring `i` sits at
 * `path[i]` with its own `rx`/`rz` radii and a rounded-rectangle `squareness`
 * (0 = ellipse, 1 = nearly rectangular), which is what lets a forearm have a
 * flattened, slightly boxy cross-section while an upper arm stays round.
 *
 * Normals are computed from the geometry, not authored, so the seam is
 * invisible and `flatShading:false` gives a smooth organic surface.
 *
 * @param {any} THREE
 * @param {Array<{y:number, rx:number, rz:number, squareness?:number,
 *                offsetX?:number, offsetZ?:number}>} path  bottom → top
 * @param {{radialSegments?:number, capTop?:boolean, capBottom?:boolean}} [opts]
 * @returns {any} BufferGeometry
 */
export function sweptGeometry(THREE, path, opts = {}) {
  const RS = opts.radialSegments || 20;
  const rows = path.length;
  if (rows < 2) throw new Error('sweptGeometry needs at least 2 rings');

  const pos = [];
  const idx = [];

  // Ring vertex: a superellipse. `squareness` blends a circle toward a
  // rounded rectangle, which is how we get forearm/flat shapes without a
  // second generator.
  const ringPoint = (ring, t) => {
    const a = t * Math.PI * 2;
    const ca = Math.cos(a), sa = Math.sin(a);
    const sq = ring.squareness ?? 0;
    // Superellipse exponent: 2 = ellipse, higher = squarer, with a smooth blend.
    const n = 2 + sq * 4;
    const k = Math.pow(Math.pow(Math.abs(ca), n) + Math.pow(Math.abs(sa), n),
                       -1 / n);
    const x = ca * k * ring.rx + (ring.offsetX || 0);
    const z = sa * k * ring.rz + (ring.offsetZ || 0);
    return [x, ring.y, z];
  };

  for (let r = 0; r < rows; r++) {
    for (let s = 0; s < RS; s++) {
      pos.push(...ringPoint(path[r], s / RS));
    }
  }

  // Side quads.
  for (let r = 0; r < rows - 1; r++) {
    for (let s = 0; s < RS; s++) {
      const s2 = (s + 1) % RS;
      const a = r * RS + s, b = r * RS + s2;
      const c = (r + 1) * RS + s2, d = (r + 1) * RS + s;
      idx.push(a, b, c, a, c, d);
    }
  }

  // Caps: a fan to a centre vertex, so the end is closed and shades smoothly.
  const cap = (ringIndex, flip) => {
    const ring = path[ringIndex];
    const centre = pos.length / 3;
    pos.push(ring.offsetX || 0, ring.y, ring.offsetZ || 0);
    const base = ringIndex * RS;
    for (let s = 0; s < RS; s++) {
      const s2 = (s + 1) % RS;
      if (flip) idx.push(centre, base + s2, base + s);
      else idx.push(centre, base + s, base + s2);
    }
  };
  if (opts.capBottom !== false) cap(0, true);
  if (opts.capTop !== false) cap(rows - 1, false);

  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

/**
 * Turn a limb definition into a smooth path by interpolating between the
 * authored rings. More rings = smoother taper, and the cost is trivial.
 */
export function smoothPath(rings, subdivisions = 3) {
  const out = [];
  for (let i = 0; i < rings.length - 1; i++) {
    const a = rings[i], b = rings[i + 1];
    for (let k = 0; k < subdivisions; k++) {
      const t = k / subdivisions;
      out.push({
        y: a.y + (b.y - a.y) * t,
        rx: a.rx + (b.rx - a.rx) * t,
        rz: a.rz + (b.rz - a.rz) * t,
        squareness: (a.squareness ?? 0) + ((b.squareness ?? 0) - (a.squareness ?? 0)) * t,
        offsetX: (a.offsetX || 0) + ((b.offsetX || 0) - (a.offsetX || 0)) * t,
        offsetZ: (a.offsetZ || 0) + ((b.offsetZ || 0) - (a.offsetZ || 0)) * t,
      });
    }
  }
  out.push({ ...rings[rings.length - 1] });
  return out;
}

/* ────────────────────────────────────────────────────────────────────────────
 * 2. THE PROFILE LIBRARY
 *
 * Everything here is in the rig's own units: hips at y=0, head top ≈ 1.6,
 * so the figure is ~7.5 heads — correct human proportion, already what the
 * old model aimed for. Only the *form* changes, not the skeleton.
 * ──────────────────────────────────────────────────────────────────────────── */

/** A slim anime torso: narrow waist, gentle chest, no barrel. */
export const TORSO_PROFILE = [
  { y: -0.06, rx: 0.105, rz: 0.072, squareness: 0.30 }, // under the hips
  { y: 0.00,  rx: 0.122, rz: 0.080, squareness: 0.34 }, // hips
  { y: 0.10,  rx: 0.105, rz: 0.070, squareness: 0.30 }, // waist (narrowest)
  { y: 0.20,  rx: 0.112, rz: 0.074, squareness: 0.26 }, // lower ribs
  { y: 0.30,  rx: 0.132, rz: 0.082, squareness: 0.20 }, // chest
  { y: 0.38,  rx: 0.140, rz: 0.080, squareness: 0.16 }, // upper chest
  { y: 0.44,  rx: 0.118, rz: 0.070, squareness: 0.14 }, // clavicle shelf
];

/** Upper arm: deltoid bulge at the top, tapering to a narrow elbow. */
export const UPPER_ARM_PROFILE = [
  { y: 0.00,  rx: 0.052, rz: 0.052, squareness: 0 },
  { y: -0.04, rx: 0.058, rz: 0.056, squareness: 0 }, // deltoid
  { y: -0.12, rx: 0.045, rz: 0.045, squareness: 0.05 },
  { y: -0.24, rx: 0.036, rz: 0.037, squareness: 0.10 }, // elbow
];
export const FORE_ARM_PROFILE = [
  { y: 0.00,  rx: 0.038, rz: 0.039, squareness: 0.10 },
  { y: -0.06, rx: 0.040, rz: 0.040, squareness: 0.12 }, // forearm belly
  { y: -0.18, rx: 0.030, rz: 0.031, squareness: 0.16 },
  { y: -0.26, rx: 0.023, rz: 0.026, squareness: 0.20 }, // wrist
];
/** Thigh: the widest point is high, then it falls away to a slim knee. */
export const THIGH_PROFILE = [
  { y: 0.00,  rx: 0.078, rz: 0.086, squareness: 0.16 },
  { y: -0.10, rx: 0.082, rz: 0.090, squareness: 0.16 }, // hip/glute mass
  { y: -0.26, rx: 0.062, rz: 0.066, squareness: 0.12 },
  { y: -0.40, rx: 0.044, rz: 0.046, squareness: 0.08 }, // knee
];
export const SHIN_PROFILE = [
  { y: 0.00,  rx: 0.045, rz: 0.047, squareness: 0.08 },
  { y: -0.08, rx: 0.048, rz: 0.052, squareness: 0.06 }, // calf
  { y: -0.22, rx: 0.032, rz: 0.034, squareness: 0.06 },
  { y: -0.36, rx: 0.022, rz: 0.024, squareness: 0.10 }, // ankle
];

/** Anime neck: thin and short. A thick neck instantly reads as masculine/wrong. */
export const NECK_PROFILE = [
  { y: 0.00, rx: 0.045, rz: 0.043, squareness: 0 },
  { y: 0.07, rx: 0.040, rz: 0.039, squareness: 0 },
  { y: 0.13, rx: 0.038, rz: 0.037, squareness: 0 },
];

/** Hand: a flattened palm block, thumb added separately. */
export const PALM_PROFILE = [
  { y: 0.00,   rx: 0.026, rz: 0.014, squareness: 0.55 },
  { y: -0.045, rx: 0.031, rz: 0.016, squareness: 0.60 },
  { y: -0.085, rx: 0.028, rz: 0.014, squareness: 0.60 },
];

/** Foot: a wedge, not a box — heel low, toe rising, arch on the inside. */
export const FOOT_PROFILE = [
  { y: -0.020, rx: 0.030, rz: 0.055, squareness: 0.75, offsetZ: 0.06 },
  { y: -0.045, rx: 0.036, rz: 0.082, squareness: 0.80, offsetZ: 0.075 },
  { y: -0.062, rx: 0.038, rz: 0.105, squareness: 0.85, offsetZ: 0.082 },
];

/* ────────────────────────────────────────────────────────────────────────────
 * 3. THE ANIME HEAD
 *
 * The single biggest realism win. The old head was an icosahedron with
 * CircleGeometry discs floating in front of it. That is a helmet with lights.
 *
 * An anime head is a *cranium sphere* plus a *tapering jaw*, which is exactly
 * the shape a swept profile can make — wide at the temples, narrowing hard
 * through the cheek, with a small pointed chin. Then the face goes ON the
 * surface rather than in front of it.
 * ──────────────────────────────────────────────────────────────────────────── */

export const HEAD_PROFILE = [
  { y: -0.215, rx: 0.020, rz: 0.026, squareness: 0.05, offsetZ: 0.006 }, // chin
  { y: -0.190, rx: 0.048, rz: 0.058, squareness: 0.06, offsetZ: 0.004 }, // jaw
  { y: -0.150, rx: 0.072, rz: 0.082, squareness: 0.05, offsetZ: 0.002 }, // cheek
  { y: -0.100, rx: 0.092, rz: 0.100, squareness: 0.04 },                 // cheekbone
  { y: -0.040, rx: 0.102, rz: 0.110, squareness: 0.02 },                 // temple
  { y:  0.030, rx: 0.104, rz: 0.112, squareness: 0.01 },                 // brow
  { y:  0.100, rx: 0.098, rz: 0.106, squareness: 0.01 },                 // crown
  { y:  0.160, rx: 0.070, rz: 0.076, squareness: 0.01 },                 // top
  { y:  0.196, rx: 0.024, rz: 0.026, squareness: 0.01 },                 // apex
];

/**
 * Anime eye. Not a circle: a rounded-corner lens, wider than tall, with the
 * upper lid heavier than the lower (that asymmetry is most of the style), a
 * large iris with a bright lower gradient, and a specular highlight that is
 * offset up-and-inward. Drawn as geometry, so it works without a texture.
 *
 * @returns {Object} named parts for the rig to animate independently
 */
export function buildAnimeEye(THREE, {
  width = 0.052, height = 0.034, irisColor = 0x5ceaff,
  lashColor = 0x141821, pupilColor = 0x0b1017,
} = {}) {
  const group = new THREE.Group();

  // Sclera: a lens shape (two arcs) rather than a disc, so the eye reads as an
  // eyelid opening. Built from a custom shape so the top lid can be sharper.
  const shape = new THREE.Shape();
  const w = width / 2, h = height / 2;
  shape.moveTo(-w, 0);
  shape.quadraticCurveTo(-w * 0.6, -h * 1.05, 0, -h * 0.86);
  shape.quadraticCurveTo(w * 0.6, -h * 1.05, w, 0);
  shape.quadraticCurveTo(w * 0.55, h * 1.25, 0, h * 1.02);
  shape.quadraticCurveTo(-w * 0.55, h * 1.25, -w, 0);
  const sclera = new THREE.Mesh(
    new THREE.ShapeGeometry(shape, 18),
    new THREE.MeshBasicMaterial({ color: 0xfdfdff }));
  sclera.position.z = -0.004;
  group.add(sclera);

  // Iris: slightly wider than tall, sitting a little high in the sclera.
  const iris = new THREE.Mesh(
    new THREE.CircleGeometry(h * 0.98, 24),
    new THREE.MeshBasicMaterial({ color: irisColor }));
  iris.scale.set(1.0, 1.05, 1);
  iris.position.set(0, h * 0.06, 0.001);
  group.add(iris);

  // Darker upper half of the iris — the "gradient" anime eyes always have.
  const irisTop = new THREE.Mesh(
    new THREE.CircleGeometry(h * 0.98, 24, 0, Math.PI),
    new THREE.MeshBasicMaterial({ color: 0x0d2b3d, transparent: true, opacity: 0.45 }));
  irisTop.scale.set(1.0, 1.05, 1);
  irisTop.position.set(0, h * 0.06, 0.0015);
  group.add(irisTop);

  const pupil = new THREE.Mesh(
    new THREE.CircleGeometry(h * 0.40, 16),
    new THREE.MeshBasicMaterial({ color: pupilColor }));
  pupil.position.set(0, h * 0.06, 0.002);
  group.add(pupil);

  // Specular: two highlights, big and offset. This single detail is what
  // makes an anime eye look alive rather than painted on.
  const hi1 = new THREE.Mesh(
    new THREE.CircleGeometry(h * 0.30, 14),
    new THREE.MeshBasicMaterial({ color: 0xffffff }));
  hi1.position.set(-h * 0.30, h * 0.42, 0.0025);
  group.add(hi1);
  const hi2 = new THREE.Mesh(
    new THREE.CircleGeometry(h * 0.13, 12),
    new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.8 }));
  hi2.position.set(h * 0.34, -h * 0.16, 0.0025);
  group.add(hi2);

  // Upper lash line: thick, angled, extending past the outer corner. The
  // lower lid is a thin line, not a full ellipse.
  const lashShape = new THREE.Shape();
  lashShape.moveTo(-w * 1.08, h * 0.10);
  lashShape.quadraticCurveTo(0, h * 1.42, w * 1.14, h * 0.34);
  lashShape.quadraticCurveTo(0, h * 1.02, -w * 1.08, h * 0.10);
  const lash = new THREE.Mesh(
    new THREE.ShapeGeometry(lashShape, 16),
    new THREE.MeshBasicMaterial({ color: lashColor }));
  lash.position.z = 0.003;
  group.add(lash);

  // Outer-corner flick — a tiny triangle. Small detail, large effect.
  const flick = new THREE.Mesh(
    new THREE.ShapeGeometry((() => {
      const s = new THREE.Shape();
      s.moveTo(w * 1.02, h * 0.20);
      s.lineTo(w * 1.34, h * 0.52);
      s.lineTo(w * 1.06, h * 0.34);
      s.closePath();
      return s;
    })(), 6),
    new THREE.MeshBasicMaterial({ color: lashColor }));
  flick.position.z = 0.0035;
  group.add(flick);

  return { group, sclera, iris, irisTop, pupil, lash, hi: [hi1, hi2] };
}

/**
 * Anime mouth: a thin curved line that opens into a small lens when speaking.
 * Built as a plane whose vertices the rig can scale, so lip-sync still drives
 * it through the existing `mouthMesh` hook.
 */
export function buildAnimeMouth(THREE, { width = 0.040 } = {}) {
  const group = new THREE.Group();
  const lineShape = new THREE.Shape();
  const w = width / 2;
  lineShape.moveTo(-w, 0);
  lineShape.quadraticCurveTo(0, -0.007, w, 0);
  lineShape.quadraticCurveTo(0, -0.002, -w, 0);
  const line = new THREE.Mesh(
    new THREE.ShapeGeometry(lineShape, 12),
    new THREE.MeshBasicMaterial({ color: 0x8c4a52 }));
  group.add(line);

  // The opening: a lens that is invisible until lip-sync scales it up.
  const openShape = new THREE.Shape();
  openShape.moveTo(-w, 0);
  openShape.quadraticCurveTo(0, -0.030, w, 0);
  openShape.quadraticCurveTo(0, 0.010, -w, 0);
  const open = new THREE.Mesh(
    new THREE.ShapeGeometry(openShape, 16),
    new THREE.MeshBasicMaterial({ color: 0x3a1218 }));
  open.position.z = -0.0005;
  group.add(open);

  return { group, line, open };
}

/**
 * Hair: a cap swept over the cranium plus a set of flat, tapered strands that
 * follow the skull and flick outward. Anime hair is *planes with a highlight*,
 * not volumetric strands, which is why this is buildable in code.
 *
 * @param {'short'|'long'|'ponytail'|'bob'|'spiky'} style
 */
export function buildAnimeHair(THREE, style = 'short', color = 0x2a3550) {
  const group = new THREE.Group();
  const mat = new THREE.MeshStandardMaterial({
    color, roughness: 0.55, metalness: 0.0, flatShading: false,
  });

  // Skull-hugging cap: a hemisphere slightly larger than the head, open at
  // the face. Scaled forward so it sits like a fringe, not a helmet.
  const capRings = [
    { y: 0.20, rx: 0.030, rz: 0.032, squareness: 0.01 },
    { y: 0.165, rx: 0.078, rz: 0.084, squareness: 0.01, offsetZ: -0.008 },
    { y: 0.10, rx: 0.108, rz: 0.118, squareness: 0.01, offsetZ: -0.006 },
    { y: 0.03, rx: 0.112, rz: 0.122, squareness: 0.01, offsetZ: -0.004 },
    { y: -0.02, rx: 0.108, rz: 0.118, squareness: 0.02, offsetZ: -0.002 },
  ];
  const cap = new THREE.Mesh(sweptGeometry(THREE, capRings, { capBottom: false }),
                             mat);
  group.add(cap);

  // Strands: flat tapered quads that arc over the cap and flick out. Each is
  // two triangles, so a full head of hair costs almost nothing.
  const strands = {
    short: [ // fringe across the forehead, plus two cheek strands
      [-0.070, 0.030, -0.085, 0.20, 0.34], [-0.034, 0.034, -0.096, 0.16, 0.30],
      [0.004, 0.034, -0.100, 0.18, 0.32], [0.042, 0.032, -0.094, 0.15, 0.29],
      [0.076, 0.028, -0.082, 0.19, 0.31],
      [-0.104, 0.010, -0.040, 0.26, 0.34], [0.104, 0.010, -0.040, 0.26, 0.34],
    ],
    long: [
      [-0.098, 0.020, -0.060, 0.30, 0.40], [-0.060, 0.032, -0.092, 0.24, 0.34],
      [0.000, 0.034, -0.100, 0.22, 0.34], [0.060, 0.032, -0.092, 0.24, 0.34],
      [0.098, 0.020, -0.060, 0.30, 0.40],
      [-0.110, -0.060, -0.020, 0.52, 0.30], [0.110, -0.060, -0.020, 0.52, 0.30],
      [-0.090, -0.180, 0.030, 0.42, 0.26], [0.090, -0.180, 0.030, 0.42, 0.26],
    ],
  }[style] || [];

  for (const [x, y, z, len, wid] of strands) {
    const s = new THREE.Shape();
    s.moveTo(-wid * 0.5, 0);
    s.quadraticCurveTo(-wid * 0.15, -len * 0.6, 0, -len);
    s.quadraticCurveTo(wid * 0.15, -len * 0.6, wid * 0.5, 0);
    const m = new THREE.Mesh(new THREE.ShapeGeometry(s, 8), mat);
    m.position.set(x, y, z);
    m.rotation.set(-0.22, x * 2.2, x * 0.9);
    group.add(m);
  }

  return group;
}

/* ────────────────────────────────────────────────────────────────────────────
 * 4. CEL SHADING
 *
 * A MeshToonMaterial needs a gradient map to quantise the light. Three ships
 * a 3-step map, but generating it keeps the look ours and needs no texture
 * file — the same trick as everything else here.
 * ──────────────────────────────────────────────────────────────────────────── */

/** Build a 1D gradient texture: N hard bands with a soft edge between them. */
export function toonGradientMap(THREE, bands = 3, softness = 0.06) {
  const size = 64;
  const data = new Uint8Array(size * 4);
  for (let i = 0; i < size; i++) {
    const t = i / (size - 1);
    // Quantise, then soften only right at the band boundary.
    const scaled = t * bands;
    const band = Math.floor(scaled);
    const frac = scaled - band;
    let v = band / (bands - 1 || 1);
    if (frac < softness && band > 0) v -= (1 - frac / softness) * (1 / bands) * 0.5;
    const c = Math.max(0, Math.min(255, Math.round((0.55 + 0.45 * v) * 255)));
    data[i * 4] = c; data[i * 4 + 1] = c; data[i * 4 + 2] = c; data[i * 4 + 3] = 255;
  }
  const tex = new THREE.DataTexture(data, size, 1, THREE.RGBAFormat);
  tex.needsUpdate = true;
  tex.minFilter = THREE.NearestFilter;   // hard steps, not a blur
  tex.magFilter = THREE.NearestFilter;
  tex.generateMipmaps = false;
  return tex;
}

/**
 * Cel material for skin / cloth. `MeshToonMaterial` gives the flat bands;
 * an emissive tint keeps the shaded side from going black against the dark
 * HUD, which is the same problem the old PBR material had.
 */
export function toonMaterial(THREE, color, opts = {}) {
  const m = new THREE.MeshToonMaterial({
    color,
    gradientMap: opts.gradientMap || toonGradientMap(THREE, opts.bands || 3),
    emissive: opts.emissive ?? color,
    emissiveIntensity: opts.emissiveIntensity ?? 0.06,
  });
  return m;
}

/**
 * Inverted-hull outline: draw the mesh again, slightly larger, back faces
 * only, in the outline colour. This is how MToon and every toon renderer on
 * the planet does it, and it is what makes an anime character read cleanly
 * against a background.
 *
 * @returns the outline mesh, parented to the source mesh
 */
export function addOutline(THREE, mesh, { thickness = 1.06, color = 0x0a1420,
                                            opacity = 0.85 } = {}) {
  const g = mesh.geometry.clone();
  const mat = new THREE.MeshBasicMaterial({
    color, side: THREE.BackSide, transparent: opacity < 1, opacity,
  });
  const shell = new THREE.Mesh(g, mat);
  shell.scale.setScalar(thickness);
  shell.userData.isOutline = true;
  mesh.add(shell);
  return shell;
}

export default {
  sweptGeometry, smoothPath, toonGradientMap, toonMaterial, addOutline,
  buildAnimeEye, buildAnimeMouth, buildAnimeHair,
  TORSO_PROFILE, UPPER_ARM_PROFILE, FORE_ARM_PROFILE, THIGH_PROFILE,
  SHIN_PROFILE, NECK_PROFILE, PALM_PROFILE, FOOT_PROFILE, HEAD_PROFILE,
};
