# Limitations

This page lists what the importer (version 1.4.0) does not do, does only approximately, or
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

- **Billboards face the scene camera, not the viewport.** Facade models (clouds, trees, flames,
  lamp glows) turn to the scene's active camera through a constraint, `CS Billboard`. While the
  scene has no camera they face the front view. The add-on re-points them when another camera
  becomes active; a file opened without the add-on keeps following the camera it was saved with.
  Mute or delete the constraint to get the authored orientation back.
- **The sky follows the scene camera, not the viewport.** The level's `horizon` node is centred on the
  active camera by a constraint, `CS Sky`, and scaled up (1.1 to 3.9 times, by chapter) so that nothing
  in the level reaches it. While the scene has no camera it stays at the world's origin. From a camera
  far outside the level or high above it, the sky can still cut into the level. The camera's clip
  end has to reach the sky, up to about 51,000 units in C5.
- **All the skies of a chapter show at once.** The game draws the one for the camera's weather zone.
  Here the nearest one covers the others: hide the `zone1`, `zone2` or `zone3` objects under
  `horizon` to choose.
- **Upright billboards turn about their own Y axis,** so the few that hang from a tilted parent (two
  hoses in C1) lean with it.
- **`CylindricalX` billboards don't turn.** These are the five muzzle flash cards of each chapter.
  They are built across the axis the other cards face along, so the rule for them is not certain.
  The mode of every facade is kept as `cs_facade_mode` on the mesh.
- **Bad polygons are dropped.** A polygon with fewer than three distinct vertices, or with a
  vertex index out of range, is left out without a warning. The game files have two, both in C4.
- **Data the shipped files don't use is not handled.** Morph vectors are stepped over, "points"
  models (type 2) would import as ordinary meshes, and only the first point of a mesh light is
  read. No archive of the game has a morph vector, a points model or a light with a second point.
- **Polygon attributes are read but unused.** Draw priority, the *no clutter* flag and polygon
  zones don't affect the import.
- **Meshes without any normals are smooth shaded.** In a mesh that has some, the polygons without
  them are flat shaded, as in CSVM.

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
  each become one Blender point light. Their energy is a fixed 50 W. Blink period, fade distance and fade slope are not applied (the blink period is kept as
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
| 3 | Cube maps | Used for water reflections only |
| 5 | `.cin` cinematics | A level's story scenes, with the *Cinematics* option. See [below](#cinematics) |
| 6 | Sounds | Not imported |
| 7 | Light / device states | Not imported |

### Levels and the world section

- **Scatter props are lit by their object colour.** The file stores one brightness per prop (palm
  trees, rocks, crates…), taken from the lightmap under it. The importer puts it in the object's
  colour, which the prop materials multiply in. Changing that colour changes the prop's
  brightness.
- **Paths in the world section are read but not imported** (as curves, for example).
- **Water doesn't move.** Only the first of its twelve wave frames is imported.
- **Water reflects the level's environment map only**, as in the game: not the scene's objects, lights
  or world. The map is fixed in world space, so it doesn't turn with a rotated level.
- **Water is a plain colour in Solid view**, the mean colour of the sky it reflects. Use Material
  Preview or Rendered.
- **Script-placed units sit at the origin.** Units that the game positions from mission scripts
  (boss segments, explosion effects) are imported at the world origin.
- **Level animations are matched to units heuristically** (see
  [xbox-anm.md](formats/xbox-anm.md#which-objects-an-animation-drives)). A unit can miss an
  animation it should have, or pick up one meant for a similar model. A level package holds
  every animation its mission may play, so many are not keyed at all.
- **Lightmapped surfaces, scatter props and shorelines do not react to lamps.** They show the level's
  baked light, as emission. Turn *Lightmaps* off to light a level yourself.
- **The level's own sun and ambient light are not imported.** They are in the scene databases
  (`data.zip/ca/res/*.sdb`). Units that the game lights with them (aircraft, zeppelins, vehicles) need
  lamps in Blender. An option to import them is in the [backlog](backlog.md).
- **Shorelines are drawn at full brightness.** The game lights them with its sun.
- **Colours match the game with the *Standard* view transform.** Blender's default, AgX, shows them
  paler.

### Cinematics

- **Only story scenes are imported.** Landings, take-offs, gun mounts and stunts are played wherever the
  player is, so they have no place of their own in the level.
- **13 story scenes are left out**, and named in the import log: eight have no camera, and five are relative to
  a unit that the file doesn't name (see [xbox-cin.md](formats/xbox-cin.md#what-the-importer-does-with-a-levels-cinematics)).
- **Units that the mission spawns are empties**, for example enemy aircraft and Betty's plane. The boss of
  `AX_Boss` stays where the level has it: its movement is one of the scenes without a camera.
- **The player's aircraft is always the Devastator**, and an empty when the source is a single `.bin`.
- **Sounds, effects, fades, camera shake and animations started by a command are not reproduced.** They
  are listed in a text for each scene.

### Materials

Each mesh names one of the game's render states. The importer reproduces how these
[layer their textures](formats/xbox-model.md#texture-layers) (grime, detail maps, lightmap, lit windows,
insignia), and the water. The rest is approximate:

- **No environment maps**, apart from water. Polished metal and glass (the `*_Env` states) lack their
  reflections.
- **Damage textures are not connected.** The game chooses them at run time. They are added as
  unconnected image nodes, and so is every other slot that a state does not use.
- **Detail fades with distance as at 1,080 lines and a 50° field of view.** To match another
  picture, change the value `CS Detail Pixels` in the node group `CS Detail Fade`.
- `~a` maps are [attribute maps](formats/xbox-texture.md#attribute-maps-a) for the game's collision
  and impact system. They play no part in the look of a surface.
- Transparency comes from the material flags. A mesh with alpha but neither alpha test nor Z write
  is alpha blended (glass, propeller discs, shorelines, smoke), and the `Model_Add` state is
  additive (neon signs, glows). On every other mesh only DXT1's 1-bit alpha and the uncompressed
  formats count, as cut-outs: DXT3/5 alpha there carries a detail mix or a gloss mask (for example
  in `sh_valcano` and the aircraft skins).
- Two kinds of effect still come in opaque: light cones (`Model_Spotlight`), and the few blended
  textures on meshes that do write Z (`Expedition_Trans` on an ambient zeppelin).
- Meshes whose colour has zero alpha (the boxes in `Fireballs.x`) are invisible.
- The render state is kept as `cs_render_state`; its names are listed in
  [xbox-model.md](formats/xbox-model.md#render-states).
- Every material has backface culling on (single-sided). Apart from water, none has specular or
  environment-map shading. The Principled BSDF uses a fixed roughness of 0.8.
- The mesh colour's alpha byte is used only on blended meshes.

### Textures

- Only the top mip is decoded. The fade that `~da` detail maps keep in their mips is rebuilt from the
  distance to the camera.
- Formats that are not on the disc (linear P8, depth, render target and linear bump maps) are
  rejected, and the texture is treated as missing.
- P8 lightmap palettes lose their alpha.

### Models and skinning

- The triangle strip, the sort vertex and the per-mesh bounding tree are skipped. The tangent frames are
  read but not used: Blender computes its own tangents for normal maps.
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
- Every Xbox level's world section reads to the end of the file and gives its declared mesh count
  (26 levels), and its 11,363 scatter props name models that are in the package
  (`tests/scene_test.py`).
- Xbox texture layers and lightmaps render as the game's shader definitions compute them, for render
  states 32, 34, 35, 37 (without its reflection), 40, 41, 42, 43, 49, 51 and 70, in six levels
  (`tests/scene_test.py`).
- The green channel of Xbox normal maps points down: with it inverted, the shaded normals are a median
  of 0.4° from those the game's tangent frames give, and 25.3° without (`tests/scene_test.py`).
- Xbox water renders as the game's water shader computes it from the file, in two levels and four
  directions each (`tests/scene_test.py`).
- PC billboards face the active camera, and stored PC normals survive the import, both compared
  with the game files (`tests/scene_test.py`).
- In C1 and C4, nothing in the level reaches the sky from six cameras, corners of the map included
  (`tests/scene_test.py`).
- The PC readers are ports of CSVM's readers, and they check region boundaries and the script
  pool's end against the file.

**Inferred, and may be wrong in places:**

- Xbox materials: which flags mean blending, and that scatter props get only their stored light.
- The brightness and opacity of shorelines, which no test compares with the game's formula.
- The names of some Xbox model and texture flags, marked in the format pages.
- Every name-based rule: damage states, helpers, hidden parts, collision nodes, browser
  categories.
- Which units or models an animation belongs to, on both platforms.
- PC livery default colours and decals, which come from CSVM's transcription.

The test scripts in `tests/` import the main cases headless and render previews to compare by
eye. They don't compare the output against the games pixel for pixel.
