# Xbox resource packages (`.bin`)

Parser: [`formats/xbox_package.py`](../../crimson_skies_importer/formats/xbox_package.py).
Reverse-engineered from the disc. Every package on the disc parses with this layout.

A package bundles every resource one game state needs. A level package holds its placed units,
textures, animations and world geometry. An aircraft package holds the airframe, its debris and
its skins.

| Name pattern | Content |
|---|---|
| `SH_*.bin`, `mp_*.bin`, … (disc root) | Single-player and multiplayer levels |
| `airplanes.zip/ca/res/PF_*.bin` | Aircraft (player, AI, ambient, upgrades, multiplayer team variants) |
| `default_airplane.bin` | Effect textures shared by aircraft packages |

## Layout

```
header
entries      count x { type, name, size, data }
world        (levels only) everything after the last entry
```

### Header

The second `u32` tells the two kinds apart:

| Kind | Layout | Size |
|---|---|---|
| Aircraft / other | `u32 ?`, `u32 count` | 8 bytes |
| Level | `u32 ?`, `u32 150`, `u32 count`, `u32 world mesh count` | 16 bytes |

`world mesh count` is the number of terrain and water chunks in the world section. The importer
checks the chunks it reads against it.

### Entry

| Field | Type |
|---|---|
| Type | u32 |
| Name length `n` | u32 (includes the NUL) |
| Name | char[n] |
| Data size `s` | u32 |
| Data | u8[s] |

| Type | Content | Imported | Page |
|---|---|---|---|
| 1 | Compiled `.x` model | Yes | [xbox-model.md](xbox-model.md) |
| 2 | Texture (`.tga` / `.dds` names) | Yes | [xbox-texture.md](xbox-texture.md) |
| 3 | Cube map (`.dds`) | For water | [xbox-texture.md](xbox-texture.md#cube-maps-entry-type-3) |
| 4 | `.anm` animation | Yes | [xbox-anm.md](xbox-anm.md) |
| 5 | `.cin` cinematic | Story scenes, as an option | [xbox-cin.md](xbox-cin.md) |
| 6 | Sound | No | — |
| 7 | Light / device state | No | — |

The parser accepts type values 1–32 and name lengths under 512, and rejects anything else as a
corrupt entry. The scanner, which decides whether a loose `.bin` is a package at all, is
stricter: the first entry must have a type of 1–7 and a name length under 256.

### Entry names

- A model's name is its file name, such as `parachute.x`.
- A **placed unit** in a level is `model.x|UnitName`. The part after the `|` is the instance
  name. In these entries the root node's matrix is the unit's world placement. Whether a mesh gets the
  lightmap depends on its [render state](xbox-model.md#texture-layers).
- Texture names carry suffixes that the importer uses to decide what each slot does:

| Suffix | Meaning (inferred) |
|---|---|
| none | Base colour |
| `~n`, `~b` | Normal map, with green pointing down the image |
| `~d`, `~da` | Detail map. See [xbox-texture.md](xbox-texture.md#detail-maps-d-da) |
| `~a` | Attribute map: the surface's materials, for collision and impacts. Not drawn. See [xbox-texture.md](xbox-texture.md#attribute-maps-a) |
| `$lmap.tga` | The level's lightmap atlas |
| `_noteam` / `_Team1` / `_Team2` | Multiplayer skin variants |

Texture lookups are case-insensitive. When several packages are loaded together, the first
package that has a name wins.

## World section (levels only)

Parser: [`formats/xbox_world.py`](../../crimson_skies_importer/formats/xbox_world.py).

The world section is everything after the last entry. It reads front to back, to the last byte of
the file, on all 26 levels of the disc:

```
u32                  prop count
prop count x lstr    prop (scatter model) names, without ".x"
u32                  cell count
cells                scatter props
paths                block header, u32 path count, paths
chunks               terrain, then water, each water chunk followed by its water record
```

A **block header** starts the path section and is part of every cell and chunk:

| Field | Type |
|---|---|
| 100 | u32 |
| Bounds | f32[6]: minimum, maximum |
| ? | u32 (1), u8[5] |

### Scatter props

Trees, cacti, rocks, crates, street furniture. 14 levels have them, 11,363 in all. They are grouped
in cells of up to 1024 × 1024 units:

| Field | Type | Notes |
|---|---|---|
| Block header | | |
| ? | u32 | 1 |
| Name | lstr | Always `default1.x` |
| ? | u32[5], f32 | 0, 1, 1, 100, 0 and 5.0 |
| Prop count `n` | u32 | |
| Props | `n × 8` bytes | See below |
| Origin | f32[3] | The middle of the cell |

| Offset | Type | Prop field |
|---|---|---|
| 0 | i16[3] | Offset from the cell's origin, in tenths of a unit |
| 6 | u8 | Index into the prop names |
| 7 | u8 | Light: 255 = 1.0 |

- **There is no rotation.** Where the level needs a prop turned, the package has a turned copy of the
  model: `SH_PalmTree_Md_C`, `_C_90`, `_C_180`, `_C_270`.
- **Light** is the terrain's lightmap at that spot, doubled: over nine levels its median ratio to the
  lightmap's luminance is 1.8 to 2.1, with a correlation of 0.75 to 0.98. The importer stores it as
  the object's colour, converted from the display value to linear, and the prop materials multiply it
  in. The props get no other light.

### Paths

Routes for traffic, zeppelins and scripted aircraft. They are read but not imported.

| Field | Type | Notes |
|---|---|---|
| Name | lstr | `path_betty_intercept`, `Amb_Air_Sm_01` |
| Kind? | u32 | 0, 1 or 2 |
| Closed | u8 | 1 = a loop |
| ? | u8[2] | |
| Points | u32 count, then f32[3] each | |
| Per segment? | u32 count, then f32 each | One per point on a loop, two fewer on an open path |
| End points | f32[3], f32[3] | |
| ? | u8 | |

### Terrain and water chunks

| Field | Type | Notes |
|---|---|---|
| Name | lstr | `Terrain` or `Water` |
| ? | u32, u8 | 1, 0 |
| Block header | | |
| Mesh | [mesh record](xbox-model.md#mesh-record) | No skin weights. Vertices in world space |

One terrain chunk of `mp_CH1` has no texture at all.

### Water

Every water chunk is followed by a **water record**. The record has no block header 5 bytes after its
name, which is how the parser tells it from a chunk:

| Field | Type | Notes |
|---|---|---|
| Environment map | lstr | `sh_Redsky_morning.dds` |
| ? | u8[6] | 0 |
| Frame time? | f32 | 1/30 or 1/45 |
| ? | u8 | |
| Frames | u32 count, then lstr each | `Water!1.dds` to `Water!12.dds`, normal maps of the waves |
| Minimum reflection | f32 | 0.02 to 1 |
| Maximum reflection | f32 | 0.6 to 1 |
| Specular colour | f32[4] | R, G, B, A. Always 0.25, 0.25, 0.25, 1 |

The environment map is a [cube map](xbox-texture.md#cube-maps-entry-type-3) in the same package. A
level can have two: in `SH_Scouting`, `SH_Seaplane` and `SH_Seacave` the water of the interior reflects a
different one from the sea.

The mesh's own texture slot 0 names the first frame, but it is **not a colour**. Water has no colour
texture. It is drawn with render state 77 (`Water`), whose shader (`shaders.zip/ca/res/shaders/water.pso`)
and constants (set in `default.xbe`) work out to:

```
N       = the frame's normal, in the mesh's tangent frame (green points down the image)
E       = direction to the eye
env     = environment cube map in the direction of E mirrored in N
colour  = env.rgb + specular.rgb * env.a
opacity = minimum + (maximum - minimum) * (1 - N.E)^4 + env.a
```

The importer builds the same thing from nodes. `tests/scene_test.py xbox_water` renders it and compares
it with this formula, computed from the file.

## Sources

The importer accepts packages from any of:

| Source | How packages are named |
|---|---|
| Disc image (`.iso` / `.xiso`) | `SH_Tutorial.bin`, `airplanes.zip/ca/res/PF_Bandito.bin` |
| A `.zip` (e.g. an extracted `airplanes.zip`) | Member paths ending in `.bin` |
| A folder | Every `.bin` under it whose header looks like a package |
| A single `.bin` | That file |
| A single `.x` | One compiled model, read without any package (so without textures) |

Text-format DirectX `.x` files (starting `xof `) are the authoring format and are rejected.
