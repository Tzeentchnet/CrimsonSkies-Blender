# PC scene archives: `gamez.zbd` and `planes.zbd`

Parser: [`formats/pc_gamez.py`](../../crimson_skies_importer/formats/pc_gamez.py), a port of
CSVM's `GameZZbd.cs`. Scene builder: [`pc_import.py`](../../crimson_skies_importer/pc_import.py).

Both files use the same format. `planes.zbd` is the model library: every aircraft, character
and prop, each as a root node. Each chapter folder (`C1`, `C1B`, `C1C`, `C2`, `C2B`, `C3`, `C4`,
`C5`) has a `gamez.zbd` that holds the chapter's world and the objects it places.

The file has five consecutive regions, and the header gives where each one starts. The parser
checks that each region ends exactly where the next one begins, and rejects the file if one
doesn't.

```
header (40 bytes)
texture-name table
material array        (dense live entries, then free slots, then texture-cycle data)
model array           (sparse: records for every slot, then the data of live slots)
node array            (fixed records, then per-node variable data)
```

## Coordinate system

Right-handed, Y up, aircraft noses pointing down −Z. A polygon's visible side is the one its
corner loop runs counter-clockwise around. The importer keeps every node's local transform as
the file stores it. It parents everything to one root empty and rotates that root +90° about X
(`blender_util.Y_UP_TO_Z_UP`), so the scene stands up in Blender's Z-up frame. Texture V is
flipped (`v' = 1 − v`) for Blender.

## Header (40 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | u32 | Signature, `0x02971222` |
| 4 | u32 | Version, `42` |
| 8 | u32 | ? |
| 12 | i32 | Texture-name count |
| 16 | u32 | ? |
| 20 | i32 | Material region offset |
| 24 | i32 | Model region offset |
| 28 | i32 | Node count |
| 32 | u32 | ? |
| 36 | i32 | Node region offset |

## Texture-name table

Starts at offset 40: `texture count` entries of 44 bytes each.

| Offset | Type | Field |
|---|---|---|
| 0 | 12 bytes | ? |
| 12 | 20 bytes | Name, as two NUL-terminated parts: stem, then extension |
| 32 | 12 bytes | ? |

The name is `stem + "." + extension`, or the stem alone when the extension part is empty
(`sky1` + `tif` gives `sky1.tif`). The texture archives store names without the extension, and
the lookup handles that (see [pc-texture-zbd.md](pc-texture-zbd.md#lookup)).

## Material region

```
i32  array size          (slots, live and free)
i32  live count
u8[8] ?
live count  x 44-byte entries
(array size - live count) x 44-byte free entries   (skipped)
cycle data for each cycling material, in material order
```

Each 44-byte entry is a 40-byte material record followed by two `u16` free-list links.

| Offset | Type | Field |
|---|---|---|
| 0 | u8 | Alpha, 0–255 (untextured materials only) |
| 1 | u8 | Flags. `0x01` = textured |
| 4 | f32[3] | Colour R, G, B on a 0–255 scale (untextured only) |
| 16 | i32 | Texture index into the name table (textured only) |
| 32 | u32 | Soil type (surface kind; kept as `cs_soil` on the material) |
| 36 | u32 | Non-zero = the texture cycles (animated texture) |

A textured material whose cycle field is non-zero has a variable-size block after the slot
array. The blocks appear in material order:

| Offset | Type | Field |
|---|---|---|
| 0 | i32 | Loop (non-zero = loops) |
| 4 | 8 bytes | ? |
| 12 | f32 | Speed |
| 16 | i32 | Frame count `F` |
| 20 | 8 bytes | ? |
| 28 | i32[F] | Texture index for each frame |

## Model region

```
i32  array size          (slots)
i32  live count
u32  ?
array size x 104-byte slot entries
model data of each live slot, in slot order
```

Each slot entry is a 100-byte model record followed by an `i32` data offset at +100. A slot is
live when the `u32` at +12 is non-zero. The model data of the live slots follows the slot
array, contiguous and in slot order. Each data block must start at the offset its slot names.

Nodes refer to models by **slot** index. The parser maps slots to a dense mesh list, and a node
that names a free slot is an error.

### Model record (100 bytes + data offset)

| Offset | Type | Field |
|---|---|---|
| 0 | u32 | Model type: `0` Default, `1` Facade (billboard), `2` Points |
| 4 | u32 | Facade mode: `0` CylindricalY, `1` SphericalY, `2` CylindricalX, `3` CylindricalZ |
| 8 | u32 | Flags. `0x01` lit, `0x02` fogged |
| 12 | u32 | Non-zero = live slot |
| 16 | i32 | Polygon count `P` |
| 20 | i32 | Vertex count `V` |
| 24 | i32 | Normal count `N` |
| 28 | i32 | Morph count `M` |
| 32 | i32 | Light count `L` |
| 40 | f32[2] | Texture scroll rate U, V (UV units per second) |
| 92 | i32 | Material-reference count `R` |
| 100 | i32 | Absolute offset of this model's data |

The game turns a facade's local +Z to the eye: `SphericalY` any way with its top up, `CylindricalY`
only about the vertical. The importer does this with a Track To or Locked Track constraint. A card
that isn't built around its node's origin is moved into a child object, `<node>_card`, so that it
turns about its own centre. `CylindricalX` cards (muzzle flashes) are left as they are, and
`CylindricalZ` is not used. The facade mode means nothing on models of another type.

### The sky

Each chapter has one `horizon` node under the world, with a `zone<n>` child per weather zone that
holds its domes, sun and moon. The game keeps the node centred on the camera and draws the zone the
camera is in. The domes are built about the node's origin, which is a corner of the map, and most
are too small to hold the level. The importer centres the node on the scene's camera and scales it
up until they do (`PcScene.anchor_sky`).

### Model data

| Block | Size | Content |
|---|---|---|
| Vertices | `V × 12` | `f32[3]` positions |
| Normals | `N × 12` | `f32[3]` normals, indexed per polygon corner |
| Morphs | `M × 12` | Skipped |
| Light records | `L × 76` | See below |
| Light points | variable | For each light, `point count × f32[3]` |
| Polygon info | `P × 40` | See below |
| Polygon data | variable | For each polygon, in order |
| Material refs | `R × 12` | Skipped |

**Light record (76 bytes).** These are the point lights built into a mesh (runway lights,
beacons).

| Offset | Type | Field |
|---|---|---|
| 4 | i32 | Type. `1` = blinking |
| 8 | f32 | Blink period (blinking lights only) |
| 12 | i32 | Point count |
| 28 | f32[3] | Colour, 0–255 |
| 52 | f32 | Fade distance (far) |
| 56 | f32 | Fade slope, 0–255 |

The importer makes one Blender point light per record, at the light's **first** point. It
ignores the other points.

**Polygon info (40 bytes).**

| Offset | Type | Field |
|---|---|---|
| 0 | u32 | Flags: bits 0–9 corner count `C`; `0x0400` show back face (double-sided); `0x0800` no clutter; `0x2000` the corners form a triangle strip |
| 4 | i32 | Draw priority |
| 12 | u32 | Non-zero = per-corner normal indices follow. Polygons without them are flat shaded |
| 16 | i32 | Pass count `K` (number of materials layered on this polygon) |
| 24 | u32 | Non-zero = per-pass UVs follow |
| 36 | u32 | Zone set: when the low byte is non-zero, bits 8–15 are a signed zone number |

**Polygon data**, read in the order the info records list:

| Content | Size |
|---|---|
| Vertex indices | `C × i32` |
| Normal indices (if flagged) | `C × i32` |
| Material index per pass | `K × i32` |
| UVs (if flagged), for each pass | `K × C × f32[2]` |
| Corner colours | `C × f32[3]`, 0–255 |

Pass 0 is the base material. Passes 1 and up are overlays (decals, detail layers). The importer
keeps the first overlay's UVs as a second UV map called `Overlay` and drops the overlay
materials themselves.

A **strip** polygon's corners make triangles `(i, i+1, i+2)`, and every odd triangle swaps its
last two corners to keep the winding consistent. Any other polygon is one n-gon. The importer
drops polygons with fewer than three distinct vertices or with an out-of-range vertex index.

## Node region

```
node count x 212-byte node records
for each node, in order: kind data, parent list, child list
```

Each 212-byte entry is a 208-byte node record followed by a 4-byte tagged index.

### Node record (208 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | char[36] | Name |
| 36 | u32 | Flags: `0x04` active (visible at start); `0x10` collides with its polygons; `0x20` collides with a bounding box |
| 48 | i8 | Zone |
| 52 | u32 | Kind (see below) |
| 60 | i32 | Model slot, or `−1` for none |
| 84 | u16 | Parent count |
| 86 | u16 | Child count |

| Kind | Name | Kind data size | Imported as |
|---|---|---|---|
| 1 | Camera | 488 | Not imported |
| 2 | World | 208 + partition cells | Imported, with its partitioned scenery under it |
| 3 | Window | 248 | Not imported |
| 4 | Display | 28 | Not imported (never counts as a root) |
| 5 | Object3d | 144 | Imported with its transform |
| 6 | Lod | 92 | Imported. Lower levels go to the LODs collection |
| 9 | Light | 260 | Imported with sphere display. The light parameters are not decoded |

An imported node becomes a mesh object when it names a model slot, and an empty otherwise.

After each node's kind data come `parent count × 4` bytes, which the importer skips because it
rebuilds parents from the child lists, and then `child count × i32` child node indices.

**Roots** are the nodes that no other node lists as a child, Display nodes excluded. In
`planes.zbd` each root is one model. In a chapter they are the world plus every template,
effect and placed object.

### Object3d data (144 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | u32 | Flags. `0x08` = no transform (identity) |
| 24 | f32[3] | Rotation (Euler; kept for reference, the matrix is what gets used) |
| 36 | f32[3] | Scale |
| 48 | f32[12] | Local transform, stored transposed: X axis, Y axis, Z axis, translation |

The importer builds the 4×4 matrix with those four vectors as its columns and sets it as the
object's `matrix_basis`.

### Lod data (92 bytes)

`f32` at +4 is the **squared** switch distance. The importer stores its square root as
`cs_lod_range`. A Lod node whose range is greater than zero is a lower level of detail and is
imported only when *Import LODs* is on.

### World data (208 bytes + cells)

| Offset | Type | Field |
|---|---|---|
| 52, 56 | f32 | Area minimum X, Z |
| 68, 72 | f32 | Area maximum X, Z |
| 152 | i32 | Partition columns |
| 156 | i32 | Partition rows |

`rows × cols` partition cells follow. Each cell is 88 bytes, then its member entries:

| Offset | Type | Field |
|---|---|---|
| 58 | u16 | Member count `n` |
| 88 | `n × 12` bytes | Members. The first `i32` of each is a node index |

The union of all members, in first-seen order, is the chapter's partitioned scenery. *World
Content Only* imports exactly this set: the World node and its members.

## How the importer uses names

The format has no flags for damage states, the blob shadow or propeller blur frames, so the
importer recognises them by node name. The patterns are in `pc_import.py`:

| Pattern | Meaning |
|---|---|
| `pdp*`, `pcdp*`, `destroyed*`, `player_damage_on/off`, `bullet<N>`, `partial_damage*`, and anything containing `destroy`, `dstry`, `_damage`, `broken`, `wreck` | Damage state |
| `shadow`, `prop<N>`, `prop<N>b`, `prop2*`, `nitroprop*`, `staticrotor*`, `piece<N>` | Hidden at start (*Flight-Ready State*) |
| `fvol*`, `dzpath*`, `fogvol*` | Helper volume (wireframe, hidden in renders) |
| `cockpit<N>` | Cockpit interior (*Cockpit Interior* option) |
| `camera*` (animation targets only) | Cutscene camera, created from its script |
