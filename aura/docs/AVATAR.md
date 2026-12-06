# The avatar

Two ways to get a character, both fully offline.

---

## 1. The built-in anime character (default, no assets)

`js/avatar/anime.js` generates the whole figure at runtime from numbers in
that file. No GLB, no download, no third party. ~3,120 triangles across 80
meshes in the default configuration.

> **It shipped broken once.** In `85da348` the anime style did not render at
> all — the canvas was blank, which read as "the avatar was deleted".
>
> `_buildAnimeHead()` had replaced the legacy wire cage with a bare
> `new T.Object3D()` and a comment claiming every caller would keep working
> without a null check. That was wrong: `applyOutfit()` runs
> `headWire.material.color.copy(c)` and `_pose()` runs
> `headWire.material.opacity = …`. The first of those threw *inside* `init()`,
> so the scene was never handed to the render loop. Geometry had built fine —
> 80 meshes, 3,120 triangles — it was simply never drawn.
>
> The legacy body was never removed; it was only unreachable, because anime was
> the default and anime crashed. **The fix is three lines**: `headWire` is an
> invisible `Mesh` with a real material, and both call sites are now
> null-safe. `tests/test-avatar-styles.mjs` builds BOTH styles through
> `init()`, drives 90 frames, and exercises every style control — and it fails
> if the bare-`Object3D` form comes back.
>
> The lesson worth keeping: a comment asserting "this is compatible" is not a
> test. The compatibility claim here was false from the moment it was written.

### Why it was rebuilt

The first humanoid was **19 `CapsuleGeometry` primitives and an icosahedron**:

```js
new THREE.CapsuleGeometry(.115, .1)   // pelvis
new THREE.CapsuleGeometry(.145, .18)  // chest
new THREE.CapsuleGeometry(.068, .32)  // thigh
```

A capsule is a tube. It cannot express a deltoid, a calf, a waist taper or a
jawline — which is why the character read as a pill-man in armour. The
proportions were already correct (~7.5 heads); the *primitives* were wrong.
No amount of shading fixes a silhouette made of tubes.

### What replaced it

**Swept surfaces.** Each limb is a hand-authored cross-section profile swept
along the bone, radii interpolated between rings, so the shoulder *flows*
into the arm and the leg tapers into the ankle instead of two cylinders
intersecting. Rings are superellipses, so a forearm can be flattened and
slightly boxy while an upper arm stays round.

**A real head.** An anime head is a cranium sphere plus a tapering jaw — which
a swept profile makes exactly. Widest at the temples, narrowing hard through
the cheek, small chin. The test asserts it is widest at the temples, not the
chin, because that inversion is what makes a head look like a helmet.

**A face that sits ON the surface.** Not discs floating in front of a sphere.
The eye is a lens shape with a heavier upper lid than lower, a large iris with
a darker upper half, a pupil, **two** specular highlights offset up-and-inward,
and an outer-corner flick. That asymmetry is most of what "anime eye" means.
The mouth is a curve that opens into a lens, so lip-sync still drives it.

**Cel shading.** A quantised gradient map (hard 3-band, `NearestFilter`) on
`MeshToonMaterial`, plus an inverted-hull outline — the same technique
`mtoon.js` already used for imported VRM models.

### Why anime, specifically

Photorealism needs scanned skin, subsurface scattering and hair cards. Those
are **assets**, not code. Anime deliberately deletes every one of them: flat
colour, one clean shadow edge, a rim light, an outline. All four are shading
math. So this is the one style where procedural geometry genuinely competes
rather than looking like a compromise.

**Honest ceiling:** this will never be a photoreal human, and it is not
supposed to be. If you want that, use part 2.

### Switching back

`avatarStyle: 'anime' | 'legacy'` in config. Both drive the same 19 bones, so
every animation, gesture and pose works with either — `legacy` rebuilds the
original capsule body untouched.

---

## 2. Dropping in a real sculpted model

The pipeline is already built and tested. `assets/avatars/` is served as-is
with the correct MIME types, so there is nothing to configure in code.

### Steps

1. Put the file in `aura/assets/avatars/` — `.glb`, `.gltf` (+ `.bin`) or
   `.vrm`. Verified: `/assets/avatars/_placeholder.glb` returns
   `Content-type: model/gltf-binary`.
2. Settings → Avatar → provider **glTF / VRM**.
3. Set the model URL to `/assets/avatars/<your-file>.glb`.

If the model is a VRM, `mtoon.js` converts its materials to real cel shading
automatically (stepped diffuse, shade colour, rim light, outline).

### Blender export spec

If you are sculpting, target these numbers or the rig will fight you:

| Requirement | Value | Why |
|---|---|---|
| **Armature** | 19 bones, names below | `renderPose()` drives these by name |
| **Orientation** | Y-up, facing **−Z** | glTF convention; AURA's camera looks down −Z |
| **Scale** | 1.6 units tall, feet at y=0 | matches `frameRadius` and the ground ring |
| **Rest pose** | A-pose (arms ~40° down) | a T-pose visibly breaks the wave gesture |
| **Poly budget** | 15k–40k tris | 6k looks angular, 60k is wasted on a laptop GPU |
| **Textures** | ≤2048², embedded or in the same folder | keeps it a single drop-in file |

Bone names — exact spelling, or they will not animate:

```
hips · spine · chest · neck · head
shoulderL  upperArmL  foreArmL  handL
shoulderR  upperArmR  foreArmR  handR
thighL  shinL  footL
thighR  shinR  footR
```

Export as **glTF 2.0 Binary (.glb)**, +Y up, with the armature and skinning,
no animation clips needed (AURA supplies the animation).

### Where to get one without sculpting

- **VRoid Studio** — free, focused on exactly this style, exports `.vrm`
  directly. Closest match to the current look.
- **Ready Player Me** — already integrated as a provider; exports `.glb`.
  Note this one *is* an online service.
- **Blender + Human Generator / MakeHuman** — if you want to author it
  yourself rather than generate it.

---

## What is tested

`tests/test-avatar-anime.mjs` — 41 assertions, no browser required:

- swept geometry is watertight (every edge shared by exactly two triangles),
  indexed, has normals, contains no NaN
- all nine body profiles produce valid meshes
- head is widest at the temples and ~7.5 heads tall
- eye has two highlights and a lash darker than the sclera
- cel gradient map uses `NearestFilter` (hard bands, not a blur)
- outline is a back-face shell parented to its source mesh
- the legacy builders and `renderPose` survive
- full figure stays under 30k triangles

**Not tested:** what it looks like. There is no browser binary in this
sandbox, so I cannot render a pixel. The geometry, winding and material
contract are verified; the *aesthetic* is a judgement call you have to make.
If a proportion is off, every number lives in the profile constants at the
top of `anime.js` — no code changes needed to adjust one.
