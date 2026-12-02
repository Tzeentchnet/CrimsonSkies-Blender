# Xbox compiled models (`.x`, package entry type 1)

Parser: [`formats/xbox_model.py`](../../crimson_skies_importer/formats/xbox_model.py). Scene
builder: [`xbox_import.py`](../../crimson_skies_importer/xbox_import.py).

These are the game's compiled models. They are **not** DirectX text or binary `.x` files,
despite the extension. The layout was reverse-engineered from the disc, and all 6,734 models
parse to their exact last byte (version 0 files), or to the end of their joint tables
(version 2).

## Layout

```
u32        version            0 = rigid, 2 = skinned
f32[6]     bounds
u32        flags              0x100 = lightmapped unit instance
node       root node (recursive)
[version 2 only: padding, then joint tables to end of file]
```

### Node (recursive)

| Field | Type |
|---|---|
| Name | lstr |
| Local transform | f32[12]: a 4×3 Direct3D row-vector matrix with rows X axis, Y axis, Z axis, translation |
| Bounds | f32[6] |
| Kind | u32 (kept as `cs_kind`; values not interpreted) |
| Mesh count | u32 |
| Meshes | mesh record × count |
| Child count | u32 (the parser rejects values over 10,000) |
| Children | node × count |

Nodes are numbered depth-first, starting at 0 for the root. The joint tables refer to nodes by
this number.

### Mesh record

| Field | Type | Notes |
|---|---|---|
| Shader | u32 | Kept as `cs_shader`. Observed values are ≤ 512 |
| Colour | u32 | ARGB. Tints the material when it is not `0` or `0xFFFFFFFF` |
| Vertex format | u8 | Not interpreted |
| ? | u8 | |
| ? | u8 | |
| Anim rate | u32 | Not interpreted |
| Texture mask | u8 | Bit `k` set = texture slot `k` is used |
| Texture names | lstr per set bit | In slot order, 0–7 |
| Vertex count `V` | u16 | |
| Vertices | `V × 32` bytes | See below |
| UV scale | f32[4] | One per UV set |
| Has tangent frames | u8 | |
| Tangent frames | u16 count (= `V`), then `V × 48` bytes | Skipped |
| Index count `I` | u16 | A multiple of 3 |
| Indices | u16[I] | Triangle list |
| ? | u16 | |
| Strip/remap count `n` | u16 | |
| Strip/remap list | u16[n] | Skipped |
| Has bounding tree | u8 | |
| Bounding tree | u32 node count, then `count × 16` bytes | Skipped |
| Skin weights (version 2 only) | u16 count, then `count × 28` bytes | See [Skinning](#skinning-version-2) |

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
values in it, and it becomes the Blender UV map `UV<set>`. In levels, set 3 is the lightmap UV.

## Skinning (version 2)

Each skinned mesh ends with per-vertex weights:

```
u16 count
count x { f32 weight[3], f32 register[4] }
```

The fourth weight is `1 − (w0 + w1 + w2)`. Each `register` value is a vertex-shader constant
register. Every joint matrix takes three registers, starting at `c3`, so the value names joint
slot `(register − 3) / 3` in that mesh's joint table.

After the root node comes a run of padding, then one joint table for each mesh in the file,
taken in depth-first node order. The tables run exactly to the end of the file:

```
u32 count
count x { u32 node index (depth-first), f32[16] inverse bind matrix }
```

The padding length is not stored. The parser searches 4-byte-aligned positions, up to 64 KiB
past the node tree, for the first position from which a chain of tables (each count ≤ 256)
ends exactly at EOF.

The importer builds an armature with one bone per node, posed at the node tree's own transforms,
and makes one vertex group per joint. It does not use the inverse bind matrices.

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

## Materials (inferred)

The file stores only texture names and a shader id. The importer infers each slot's role:

- **Base colour**: the lowest slot whose name has no `~` suffix. If every name has one, slot
  0 is used. For multiplayer team skins, a `_noteam` base is swapped for its `_Team1` / `_Team2`
  variant when that variant exists.
- **Normal map**: the first `~n` or `~b` texture, wired into a Normal Map node.
- **Lightmap** (level units and world chunks): the level's `$lmap.tga` atlas on `UV3`,
  multiplied in at 2×.
- **Every other slot** (damage overlays, `~a` masks, detail maps): an image node that is
  added but not connected, on `UV<slot>` when that set exists.
- **Transparency**: only DXT1's 1-bit alpha and the uncompressed formats (14, 15, 16, 20) count
  as cut-out alpha, and only when more than 0.5% of texels are below 64. DXT3/5 alpha is
  treated as a blend weight or mask and is ignored.

## Names the importer interprets

| Pattern | Treated as |
|---|---|
| `prop_fast*`, `fx*`, `hidden` | Helper. Hidden by default |
| `collide`, `collide_<N>`, `boundbox` | Collision volume |
| `*_dmg<N>` (N ≥ 1), `*debris*`, `*holedmg*`, `*engine_dmg*`, `collapse` | Damage-state subtree. `_dmg0` is the healthy state |
| Model names containing `debris`, `_dmg<N>`, `_fusalage`, `collapse`, `collaspe` | Whole-model damage state |
