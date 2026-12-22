# Xbox compiled models (`.x`, package entry type 1)

Parser: [`formats/xbox_model.py`](../../crimson_skies_importer/formats/xbox_model.py). Scene
builder: [`xbox_import.py`](../../crimson_skies_importer/xbox_import.py).

These are the game's compiled models. They are **not** DirectX text or binary `.x` files,
despite the extension. The layout was checked against all 6,734 models on the disc, which parse to
their exact last byte, and against the loading code in the game's `default.xbe`.

Names marked † come from meowsandstuff's account of the original source. The bits exist and the
shipped data fits the names, but neither the disc nor the executable spells them out.

## Layout

```
u32        model type         0 = normal, 1 = terrain †, 2 = deformable (skinned)
f32[6]     bounds
u32        model flags
node       root node (recursive)
[type 2 only: joint tables, one per node, to end of file]
```

Type 1 is used by 18 entries, all landscape pieces (volcanoes, mesas, a tunnel, pillars, surf).
Their layout is the same as type 0.

| Model flag | Meaning |
|---|---|
| `0x001` | Visible †. Set on no model on the disc |
| `0x002` | Bounding box dirty †. Set on 2,283 models, including every deformable one |
| `0x004` | Trace boxes only †. Set on every deformable model and on no other |
| `0x008` | Casts lightmap shadows † |
| `0x010` | Receives lightmap shadows † |
| `0x100` | Static †. Only placed units have it, but 539 placed units do not |
| `0x200` | Casts a dynamic shadow † |

The importer uses none of them. In particular:

- `0x001` must not be used to hide models, because the flag is clear on all of them.
- `0x100` does not tell which units are lightmapped. Hangars, towers and cave pieces without it have
  their own part of the lightmap atlas too. The mesh's [render state](#render-states) tells.

### Node (recursive)

| Field | Type |
|---|---|
| Name | lstr |
| Local transform | f32[12]: a 4×3 Direct3D row-vector matrix with rows X axis, Y axis, Z axis, translation |
| Bounds | f32[6] |
| Node flags | u32: `0x01` visible, `0x02` uniform scale. Kept as `cs_node_flags` |
| Mesh count | u32 |
| Meshes | mesh record × count |
| Child count | u32 (the parser rejects values over 10,000) |
| Children | node × count |

The game works out `0x02` again from the matrix when it loads a node. The importer uses neither
flag: helpers are hidden by name.

### Mesh record

| Field | Type | Notes |
|---|---|---|
| Render state | u32 | Kept as `cs_render_state`. See [Render states](#render-states) |
| Diffuse | u32 | ARGB. Tints the material when it is not `0` or `0xFFFFFFFF`. Its alpha counts on [blended](#materials) meshes |
| Material flags | u8 | `0x01` alpha, `0x02` alpha test, `0x04` Z write. See [Materials](#materials) |
| Colour ops | u8[3] | 0 modulate, 1 modulate 2×, 2 add, 3 blend by texture alpha. See [Texture layers](#texture-layers) |
| Alpha ops | u8[3] | Same values. Always 0 on the disc. Not used |
| Texture mask | u8 | Bit `k` set = texture slot `k` is used (0–4) |
| Texture names | lstr per set bit | In slot order, 0–4 |
| Vertex count `V` | u16 | |
| Vertices | `V × 32` bytes | See below |
| UV scale | f32[4] | One per UV set |
| Has tangent frames | u8 | |
| Tangent frames | u16 count (= `V`), then `V × 48` bytes | See [Tangent frames](#tangent-frames-48-bytes) |
| Index count `I` | u16 | A multiple of 3 |
| Indices | u16[I] | Triangle list |
| Sort vertex | u16 | The vertex whose position the game sorts the mesh by, or `0xFFFF` for none. The disc has only 0 and `0xFFFF`. Not used |
| Strip index count `n` | u16 | |
| Strip indices | u16[n] | The same triangles as one triangle strip, which is what the game draws. Skipped |
| Has bounding tree | u8 | |
| Bounding tree | u32 node count, then `count × 16` bytes | Skipped |
| Skin weights (type 2 only) | u16 count, then `count × 28` bytes | See [Skinning](#skinning-type-2) |

#### Vertex (32 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | f32[3] | Position |
| 12 | u32 | Normal, NORMPACKED3 |
| 16 | i16[4][2] | Four UV sets, each `(u, v)` |

**NORMPACKED3** is the Xbox packed-normal format:

| Bits | Component | Decode |
|---|---|---|
| 0–10 | X | signed 11-bit ÷ 1023 |
| 11–21 | Y | signed 11-bit ÷ 1023 |
| 22–31 | Z | signed 10-bit ÷ 511 |

**UVs:** `uv = i16 × scale[set]`. A set is treated as present when any vertex has non-zero raw
values in it, and it becomes the Blender UV map `UV<set>`. A set that one of the mesh's textures
uses is imported even when it is all zeros: the game then draws the texture's corner texel. In
levels, set 3 is the lightmap UV.

#### Tangent frames (48 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | f32[3] | Direction in which the texture's `u` grows |
| 12 | f32[3] | Direction in which `v` grows, which is **down** the image |
| 24 | f32[3] | Normal. Up to about 9° from the vertex normal |
| 36 | f32[3] | 0 |

The second vector follows `v` on 98.9% of 18,682 aircraft triangles. So the green channel of the
game's normal maps points down the image, and Blender, where it points up, needs it inverted. The
parser reads the frames, but the importer does not use them: Blender computes its own tangents.
`tests/scene_test.py` (`xbox_normals`) compares the result with these frames.

#### Render states

The first field of a mesh picks one of the game's named render states. The names and numbers are in
a table in `default.xbe`. These are the ones the models use:

| Value | Name | Value | Name | Value | Name |
|---|---|---|---|---|---|
| 25 | Model | 37 | Model_Grime_LMap_Env | 60 | Model_Shoreline |
| 26 | Model_Add | 40 | Model_Grime_LMap_Add | 63 | Model_Spotlight |
| 29 | Model_Unlit | 41 | Model_Grime_Grime_LMap | 66 | Model_Damage_Env |
| 30 | Model_Env | 42 | Model_Grime_Grime | 67 | Model_Damage_Bump_Env |
| 31 | Model_EnvGlass | 43 | Model_Grime_Add | 70 | Model_Detail_Bump_Env |
| 32 | Model_LMap | 49 | Model_Detail_Detail_LMap | 72 | Skin |
| 33 | Model_LMap_Env | 51 | Model_Detail_Damage | 74 | Skin_Env |
| 34 | Model_Grime | 55 | Model_CloudLayer | 75 | Skin_Tornado |
| 35 | Model_Grime_LMap | 59 | Model_Skybox | 77 | Water (level water chunks only) |

#### Texture layers

What each state draws is defined on the disc, in `data.zip/ca/res/shaders.db` and in the compiled
shaders of `shaders.zip`. Texture slot `k` is mapped with UV set `k`, and the lightmap with set 3.
`op[n]` is the mesh's colour op `n`: `op[0]` applies to slot 1 and `op[1]` to slot 2.

| State | Colour | Light |
|---|---|---|
| 32 LMap | slot 0 × diffuse | lightmap × 2 |
| 34 Grime | slot 0 `op[0]` slot 1 | dynamic |
| 35 Grime_LMap | slot 0 `op[0]` slot 1 | lightmap × 2 |
| 37 Grime_LMap_Env | as 35, plus the environment map | lightmap × 2 |
| 40 Grime_LMap_Add | slot 0 `op[0]` slot 1, then + slot 2 after the light (lit windows) | lightmap × 2 |
| 41 Grime_Grime_LMap | slot 0 `op[0]` slot 1 `op[1]` slot 2 | lightmap × 2 |
| 42 Grime_Grime | as 41 | dynamic |
| 43 Grime_Add | slot 0 × slot 1, then + slot 2 after the light | dynamic |
| 49 Detail_Detail_LMap | `d = lerp(slot 2, slot 1, slot 0 alpha)`, then `lerp(slot 0, d, slot 1 alpha)`. Both detail maps use set 1 | lightmap × 2 |
| 51 Detail_Damage | `lerp(slot 0, slot 1, slot 1 alpha)`: the insignia of a zeppelin | dynamic |
| 60 Shoreline | slot 0 × slot 1, opacity = slot 0 alpha × slot 1 alpha × 2 | dynamic |
| 63 Spotlight | added to the picture | none |
| 66, 67 Damage_* | the game picks the damage textures at run time | dynamic |
| 70 Detail_Bump_Env | slot 0 is a normal map, slot 1 the base, slot 2 a detail map blended by its alpha | dynamic |

- **The arithmetic is done on the stored (display) values**, not on linear light, and each step is
  clamped to 1. Doing it in linear light makes the 2× steps far too dark.
- **Lightmapped states get no other light.** The sun and the ambient light do not reach them.
- On the state 49 meshes, slot 1 is a [`~da` map](xbox-texture.md#detail-maps-d-da), whose alpha makes
  the detail fade out with distance.

## Skinning (type 2)

Each mesh ends with per-vertex weights:

```
u16 count
count x { f32 weight[3], f32 register[4] }
```

The fourth weight is `1 − (w0 + w1 + w2)`. Each `register` value is a vertex-shader constant
register. Every joint matrix takes three registers, starting at `c3`, so the value names joint
slot `(register − 3) / 3` in the joint table of the node that holds the mesh.

After the root node come the joint tables: one for **every node**, in the order of the node tree
(depth-first). The tables run exactly to the end of the file:

```
u32 count
count x { u32 joint, f32[16] bind matrix }
```

- Nodes without a mesh have an empty table, which is just a zero count. Most tables are empty.
- All the meshes of a node share its table.
- **Joints are numbered depth-first from the node called `Skeleton`**, which is joint 0, and not
  from the root. The name is matched without regard to case.
- The matrix takes a vertex from the space of the mesh's node to that of the joint, in the bind
  pose: `v' = Σ weight · v · bind · joint` (row vectors).
- A mesh whose node has an empty table is rigid and moves with its node (the tornado's effect
  cards).

The importer builds an armature with one bone per node, posed at the node tree's own transforms,
and makes one vertex group per joint. It does not need the bind matrices: in all 14 skinned models
the bind pose is the pose of the node tree. `tests/skin_test.py` checks the result against the
formula above.

## Coordinate conversion

Models are Direct3D: **left-handed, Y up**. The importer converts to Blender (right-handed, Z up)
by swapping Y and Z everywhere:

| Data | Conversion |
|---|---|
| Position, normal | `(x, y, z) → (x, z, y)` |
| Node matrix | Build the 4×4 `M` with the four stored rows as columns, then `C · M · C`, where `C` swaps rows/columns Y and Z |
| Triangles | Reverse each triangle's index order. With the axes swapped, the stored order faces away from the stored normals |
| Texture V | `v' = 1 − v` |

The stored per-vertex normals are applied as custom split normals.

## Materials

The importer rebuilds the [texture layers](#texture-layers) from nodes, in display values, with the
shared `CS …` node groups. What the render state does not say is inferred from the texture names:

- **Base colour**: slot 0, or slot 1 in state 70. If that slot holds a `~n`, `~b` or `~a` map, the lowest
  slot that doesn't. For multiplayer team skins, a `_noteam` base is swapped for its `_Team1` /
  `_Team2` variant when that variant exists.
- **Normal map**: the first `~n` or `~b` texture, with green inverted, wired into a Normal Map node.
- **Lightmap** (level units and world chunks in a lightmapped state): the level's `$lmap.tga` atlas on
  `UV3`, at 2×. These materials are emission, so they look the same with or without lamps in the
  scene. With the *Lightmaps* option off they are ordinary lit materials.
- **Scatter props** are emission too, multiplied by the [light stored with each
  prop](xbox-package.md). That they get no other light is inferred.
- **Shorelines** (state 60) are emission when the level has a lightmap, to match the sand and water
  around them. The game lights them with its sun.
- **Every other slot** (damage textures, environment maps, [`~a` attribute
  maps](xbox-texture.md#attribute-maps-a), which the game never draws): an image node that is
  added but not connected, on `UV<slot>` when that set exists.
- **Additive**: render state 26 (`Model_Add`): neon signs, glows, the moon. Emission plus a
  transparent shader, without the lightmap. Kept as `cs_blend = "ADD"` on the material.
- **Blended**: the alpha flag without alpha test or Z write: canopy glass, propeller discs,
  shorelines, smoke. Opacity is the base texture's alpha × the diffuse alpha. Kept as
  `cs_blend = "BLEND"`.
- **Everything else** is opaque or cut out: only DXT1's 1-bit alpha and the uncompressed formats
  (14, 15, 16) count, and only when more than 0.5% of texels are below 64. DXT3/5 alpha on a mesh
  that writes Z is a detail mix or a gloss mask (a constant 210 on the aircraft skins) and does not
  make it transparent. Such images are set to *Channel Packed* alpha. With *Straight* alpha, Blender
  returns black wherever the alpha is 0.

## Names the importer interprets

| Pattern | Treated as |
|---|---|
| `prop_fast*`, `fx*`, `hidden` | Helper. Hidden by default |
| `collide`, `collide_<N>`, `boundbox` | Collision volume |
| `*_dmg<N>` (N ≥ 1), `*debris*`, `*holedmg*`, `*engine_dmg*`, `collapse` | Damage-state subtree. `_dmg0` is the healthy state |
| Model names containing `debris`, `_dmg<N>`, `_fusalage`, `collapse`, `collaspe` | Whole-model damage state |
