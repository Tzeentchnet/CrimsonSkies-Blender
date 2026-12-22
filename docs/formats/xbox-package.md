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
uses it to check its chunk search.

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
| 3 | Cube or volume map (`.dds`) | No | — |
| 4 | `.anm` animation | Yes | [xbox-anm.md](xbox-anm.md) |
| 5 | `.cin` cinematic | No | — |
| 6 | Sound | No | — |
| 7 | Light / device state | No | — |

The parser accepts type values 1–32 and name lengths under 512, and rejects anything else as a
corrupt entry. The scanner, which decides whether a loose `.bin` is a package at all, is
stricter: the first entry must have a type of 1–7 and a name length under 256.

### Entry names

- A model's name is its file name, such as `parachute.x`.
- A **placed unit** in a level is `model.x|UnitName`. The part after the `|` is the instance
  name. In these entries the root node's matrix is the unit's world placement. Most of them have
  the static model flag (`0x100`), which is what the importer goes by to apply the lightmap.
- Texture names carry suffixes that the importer uses to decide what each slot does:

| Suffix | Meaning (inferred) |
|---|---|
| none | Base colour |
| `~n`, `~b` | Normal map |
| `~a` | Mask (not transparency) |
| `$lmap.tga` | The level's lightmap atlas |
| `_noteam` / `_Team1` / `_Team2` | Multiplayer skin variants |

Texture lookups are case-insensitive. When several packages are loaded together, the first
package that has a name wins.

## World section (levels only)

The world section is everything after the last entry. Only part of it is decoded:

```
u32                  prop count
prop count x lstr    prop (scatter model) names
...                  scatter placement grids         (not decoded)
...                  paths                           (not decoded)
chunks               terrain and water chunks
```

The prop names are stored on the level collection as `cs_scatter_props`. The importer does not
read their placements.

### Finding the terrain and water chunks

Each chunk is a small wrapper, which is not decoded, around one ordinary **mesh record** (the
same record as in models, without skin weights; see
[xbox-model.md](xbox-model.md#mesh-record)). The vertices are in world space.

Because the wrappers are undecoded, the importer finds the meshes by searching for them:

1. Search the world section for a texture-name anchor: a `u32` length between 5 and 128,
   followed by printable text ending in `.tga` or `.dds` and a NUL.
2. Back up 16 bytes from the anchor, which is where a mesh record whose first texture name sits
   there would begin. Try to parse a full mesh record at that point. The candidate must have a
   render state ≤ 512, a texture mask of 1–`0x1F`, every texture name ending in `.tga` or
   `.dds`, and a vertex, index and bounding-tree layout that parses.
3. Take the chunk's name from the last `lstr`-shaped short string in the 160 bytes before the
   record, and continue searching after the record's end.

On `SH_Tutorial` this finds exactly the 590 chunks the header declares, and no false positives.
Every level matches its declared count except `mp_CH1`, where 268 of 269 are found.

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
