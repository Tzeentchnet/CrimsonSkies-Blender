# Limitations

This page lists what the importer (version 1.2.1) does not do, does only approximately, or
decides by heuristic. The README has a short summary. This page gives the detail and points to
the code responsible, so that each item can be checked or picked up as work.

The file layouts behind these items are in [formats/](formats/README.md).

## Contents

- [Scope](#scope)
- [PC: Crimson Skies](#pc-crimson-skies)
- [Xbox: High Road to Revenge](#xbox-high-road-to-revenge)
- [Asset browser and scan cache](#asset-browser-and-scan-cache)
- [Performance and memory](#performance-and-memory)
- [What is verified, and what is not](#what-is-verified-and-what-is-not)

## Scope

- **Import only.** Nothing can be exported or written back to game formats. Edited models,
  liveries or levels can't be put back into either game.
- **Visual data only.** Sound, music, UI screens, mission scripts and logic, AI, physics and
  flight-model parameters are not imported. Neither are trigger zones, apart from the helper
  volumes listed below.
- **Blender 4.4 or later.** The animation code uses the layered action API (action slots,
  layers, strips and channel bags), which was added in 4.4.
- **No game data is included.** You need your own copies of the games. PC imports need the
  install's folder structure, because textures, animations and liveries are found relative to
  the folder that holds `ZBD`.

## PC: Crimson Skies

### Geometry

- **Morph targets are skipped.** Morph data in the model records is stepped over and not
  turned into shape keys (`pc_gamez._read_model`).
- **Facade billboards don't face the camera.** Facade models (`CylindricalY`, `SphericalY`,
  …) are imported in their authored orientation. The mode is stored as `cs_facade_mode` on the
  mesh, but no Track To constraint or driver is added.
- **Points models** (model type 2) are imported as ordinary meshes.
- **Bad polygons are dropped.** A polygon with fewer than three distinct vertices, or with a
  vertex index out of range, is left out without a warning.
- **Polygon attributes are read but unused.** Draw priority, the *no clutter* flag and polygon
  zones don't affect the import.
- **Custom normals need full data.** A mesh gets custom split normals only when every corner of
  every polygon has a valid normal index. Otherwise the whole mesh falls back to smooth
  shading.

### Materials and textures

- **Overlay passes are not rendered.** A polygon can layer several materials: a base pass plus
  overlay passes such as decals and detail. Only the base pass becomes the material. The first
  overlay's UVs are kept as a UV map called `Overlay`, and the overlay materials themselves are
  dropped. Overlays after the first are dropped completely.
- **Animated textures don't animate.** Each frame of a texture-cycling material is added to
  the material as an unconnected image node (`cycle frame N`). The cycle speed and loop flag
  are not turned into an image sequence or driver.
- **Texture scrolling** (water, clouds) is reproduced with a driver on a Mapping node. It runs
  off the scene frame rate at the time of import, so it plays at the wrong speed if the frame
  rate is changed afterwards.
- **Lit/fog flags are ignored.** The model's *lit* and *fog* flags have no effect. The *Unlit*
  option makes everything emission-based instead, which matches the game's fullbright world.
- **Paletted colour-key textures decode as opaque.** This matches CSVM's reader. If the game
  does key them, those textures will look solid where they should have holes.
- **Lower-quality tiers are never used.** Lookups use `texture.zbd` (full quality) and
  `rimage.zbd`. The `rtextureN.zbd` tiers are not read.
- **Missing textures show as magenta.** This also happens to every textured material when an
  archive is imported from outside an install, because no texture archives can be found then.

### Nodes, lights and cameras

- **Camera, Window and Display nodes are skipped.** Only cameras driven by cutscene scripts are
  created (see Animation).
- **Light nodes are empties.** The 260-byte light node data is not decoded, so these nodes
  become sphere-display empties, not Blender lights.
- **Mesh lights are simplified.** The point lights built into a mesh (runway lights, beacons)
  each become one Blender point light at the light's *first* point. Their energy is a fixed
  50 W. Blink period, fade distance and fade slope are not applied (the blink period is kept as
  `cs_blink_period`).
- **LOD switching is not reproduced.** Lower LODs go to a hidden `<model> LODs` collection. The
  switch distance is stored as `cs_lod_range`, but nothing switches between levels by distance.
- **Collision is reported, not built.** A node that collides with its own polygons only gets
  `cs_collision = "surface"`. Bounding-box colliders get a wireframe box computed from the
  imported meshes, which may not exactly match the box the game computes.

### Name-based heuristics

The format has no flags for damage states, starting visibility or helper volumes, so the
importer goes by node names (regular expressions at the top of `pc_import.py`). The patterns
were tuned against the shipped data, but they are not definitive:

- **Damage states:** `pdp*`, `pcdp*`, `destroyed*`, `player_damage_on/off`, `bullet<N>`,
  `partial_damage*`, and anything containing `destroy`, `dstry`, `_damage`, `broken` or
  `wreck`. A non-damage node whose name happens to match is filtered with them.
- **Flight-ready state:** the shadow, propeller spin frames and `piece<N>` are hidden by name.
- **Helper volumes:** `fvol*`, `dzpath*` and `fogvol*` become wireframe objects hidden from
  renders. They are not turned into Blender volumes or curves.
- **Effects and destroyed states** in the browser's categories also come from name patterns
  (`catalog.py`).

### Animation

- **Only SI scripts are imported.** The keyframe scripts in `cam_anim.zbd` and `mis_anim.zbd`
  become actions. Motion that the game's code drives directly is not imported: propeller spin,
  `OBJECT_MOTION_FROM_TO` cars, hangar doors and similar.
- **Animation definitions are walked, not decoded.** Paths, sound, light and puffer (particle)
  bindings, activation prerequisites and the event sequences are skipped. This means:
  - nothing is triggered, and every script simply starts at frame 1;
  - sounds and particle effects are not placed;
  - when two scripts drive the same node, the first is the active action and the rest are muted
    NLA tracks. Their order in the game's timeline is not recovered.
- **Splines are baked.** Each script is sampled at the scene frame rate (30 fps by default) and
  stored as linear keys. The original cubic splines are not kept as Bézier handles.
- **Target matching is by name.** A script drives the node with the same name. When several
  nodes share it, the importer uses the AnimDef's root to choose. A script whose target isn't in
  the import is skipped without a warning.
- **Cutscene cameras have a fixed field of view.** The camera scripts carry no lens data, so
  every created camera uses 1.2 rad with a 20,000-unit clip distance. Cameras are created only
  on full level imports, not when objects are picked individually.
- **`planes.zbd` imports apply all chapters' animations.** With no chapter to go by, every
  chapter's `cam_anim.zbd` is read. A model that appears in more than one chapter's scripts can
  pick up actions from all of them.

### Liveries

- **Only aircraft from `planes.zbd` are painted.** Aircraft are tagged for painting during a
  `planes.zbd` import, and only for the 11 known skin prefixes. Aircraft placed in a chapter's
  `gamez.zbd`, and any other model, keep the unpainted key textures, and the livery panel
  doesn't offer them.
- **Default colours and decals come from CSVM data,** transcribed from `crimson.exe`. They are
  not read from the executable at import time. A modified executable's colours won't be picked
  up.
- **A missing pattern falls back** to Fortune Hunters, with a warning.
- **Decals can only be swapped.** A decal replaces a 16×16 placeholder texture on the model's
  own UVs, so its size and position can't be changed.
- **Painted images are snapshots.** Each repaint generates new images. Earlier images stay in
  the file until it is saved and reloaded, or purged.

### Levels

- **The chapter comes from the folder name.** It is the name of the folder holding the
  `gamez.zbd`. A `gamez.zbd` copied elsewhere loses its chapter's textures and animations.
- ***World Content Only*** imports exactly the World node's partition members. Objects that the
  game spawns from templates at run time, such as AI aircraft and effects, are not placed.
  Turning the option off imports every root, templates included, each at its stored position.

## Xbox: High Road to Revenge

### Package contents not imported

| Entry type | Content | Status |
|---|---|---|
| 3 | Cube and volume maps | Not imported (no sky or reflection maps) |
| 5 | `.cin` cinematics | Not imported |
| 6 | Sounds | Not imported |
| 7 | Light / device states | Not imported |

### Levels and the world section

- **Scatter props are not placed.** Palm trees, rocks, crates and similar props are listed by
  name in the level collection's `cs_scatter_props` property. Their placement grids are
  compressed and not decoded, so none of them appear.
- **Paths in the world section** are not decoded.
- **The terrain and water chunks are found by searching,** not by decoding their wrappers (see
  [xbox-package.md](formats/xbox-package.md#finding-the-terrain-and-water-chunks)). All levels
  give the declared chunk count except **`mp_CH1`, which is missing one chunk** (268 of 269).
  Chunk names are recovered heuristically, and a chunk whose name can't be found is called
  `chunk`.
- **Script-placed units sit at the origin.** Units that the game positions from mission scripts
  (boss segments, explosion effects) are imported at the world origin.
- **Level animations are matched to units heuristically** (see
  [xbox-anm.md](formats/xbox-anm.md#which-objects-an-animation-drives)). A unit can miss an
  animation it should have, or pick up one meant for a similar model. A level package holds
  every animation its mission may play, so many are not keyed at all.
- **Lightmaps** are multiplied in at a fixed 2× on `UV3`. That is the usual Xbox lightmap
  convention, not a value read from the data.

### Materials

Each mesh names one of the game's render states, which the importer does not reproduce, so every
Xbox material is an approximation:

- The base texture is the lowest slot without a `~` suffix. `~n` and `~b` are treated as normal
  maps. Every other slot (damage overlays, `~a` masks, detail maps) is added as an unconnected
  image node.
- `~a` maps are treated as masks, not as transparency.
- Only DXT1's 1-bit alpha and the uncompressed formats count as cut-out transparency. DXT3/5
  alpha is ignored, because on the disc it carries blend weights (for example, the detail mix
  in `sh_valcano`). Real alpha-blended effects therefore come in opaque.
- The render state, the material flags (alpha, alpha test, Z write) and the colour and alpha ops
  are read but not used. The render state is kept as `cs_render_state`; its names are listed in
  [xbox-model.md](formats/xbox-model.md#render-states).
- Every material has backface culling on (single-sided). None has specular, environment-map or
  water shading. The Principled BSDF uses a fixed roughness of 0.8.
- The mesh colour's alpha byte is ignored.

### Textures

- Only the top mip is decoded.
- Formats that are not on the disc (linear P8, depth, render target and linear bump maps) are
  rejected, and the texture is treated as missing.
- P8 lightmap palettes lose their alpha.

### Models and skinning

- Tangent frames, the triangle strip, the sort vertex and the per-mesh bounding tree are skipped. Blender
  computes its own tangents for normal maps.
- **Skinned models** (characters, parachutes, the whale, the chicken, the menu flag, a hangar and
  the boss tornado) are bound in the pose of their node tree. The stored bind matrices are read
  but not used. The two poses agree in all 14 skinned models on the disc.
- The node flags (visible, uniform scale) are not used. Helpers are hidden by name.
- Bone keys on skinned models use Blender's default Bézier interpolation. Object keys use
  linear interpolation. The source keys are dense, so the difference is small.
- **No LODs.** The Xbox game ships none, so *Import LODs* has no effect.

### Animation

- **Shear is dropped.** `.anm` keys carry a shear vector that Blender transforms can't hold.
- **Commands are ignored.** Frame-stamped commands (sounds, effects, script hooks) are parsed
  but not applied, for example as markers.
- **Model imports keep one target per animation.** Each `.anm` goes only to the imported model
  sharing the most node names with it. When several imported models are equally good targets,
  only one gets it.

### Sources

- **A lone `.x` file has no textures.** It is read without its package, so every material is
  magenta. Import the package entry instead (`Package.bin:model.x`).
- **A lone `.bin` misses shared effect textures.** Picked by itself, an aircraft package doesn't
  pull in `default_airplane.bin`. Its shared effect textures then show magenta. Import from
  the disc image or a folder instead.
- **Text `.x` files** (`xof `) are rejected. Only the compiled game format is supported.

## Asset browser and scan cache

- **Categories are guesses** from name patterns (`catalog.py`). Some assets land in a
  surprising category, or in *Other Packages*.
- **Staleness is checked by size and time.** Only file sizes and modification times (whole
  seconds) of the scanned files are compared. A change that keeps both looks current. Use
  *Clear Scan Cache* and rescan if in doubt.
- **The PC scan covers `planes.zbd` and every chapter's `gamez.zbd`.** Textures, animations
  and liveries are resolved at import time, not during the scan.
- **Duplicate level objects are listed once.** A level object template repeated across chapters
  appears once, so the browser imports it from the first chapter that has it.

## Performance and memory

- **Whole files are loaded into memory.** Each package, `planes.zbd`/`gamez.zbd`, texture
  archive and `crimson.rof` is read whole. Reading `airplanes.zip` from a disc image loads
  the entire zip into memory first.
- **Some steps are slow Python loops.** PC mesh building walks every polygon corner in Python,
  and Xbox skin weights are assigned one vertex at a time. Large chapters and skinned models
  take noticeably longer than simple aircraft.
- **Images are packed by default.** With *Pack Images* on, every decoded texture is stored in
  the .blend, so level imports make large files. Set a *Texture Folder* to write PNGs instead.

## What is verified, and what is not

**Verified against the full disc or install:**

- Every Xbox model (6,734), animation (674) and texture (17,160) parses to its exact end.
- The Xbox model and texture layouts, the joint numbering, the render-state names and the texture
  format codes agree with the loading code in the game's `default.xbe`.
- Skinned models deform as the game's formula says, with every bone posed (`tests/skin_test.py`).
- Every Xbox level's world section gives its declared mesh count, except `mp_CH1` (268/269).
- The PC readers are ports of CSVM's readers, and they check region boundaries and the script
  pool's end against the file.

**Inferred, and may be wrong in places:**

- Xbox material semantics: slot roles, alpha handling, lightmap strength.
- The names of some Xbox model and texture flags, marked in the format pages.
- Every name-based rule: damage states, helpers, hidden parts, collision nodes, browser
  categories.
- Which units or models an animation belongs to, on both platforms.
- PC livery default colours and decals, which come from CSVM's transcription.

The test scripts in `tests/` import the main cases headless and render previews to compare by
eye. They don't compare the output against the games pixel for pixel.
