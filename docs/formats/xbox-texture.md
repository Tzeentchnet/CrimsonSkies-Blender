# Xbox textures (package entry type 2)

Parser: [`formats/xbox_texture.py`](../../crimson_skies_importer/formats/xbox_texture.py).
All 17,160 texture entries on the disc parse. The header and the format numbers were checked against
the loading code in the game's `default.xbe`.

## Layout

| Offset | Type | Field |
|---|---|---|
| 0 | u16 | Width |
| 2 | u16 | Height |
| 4 | u8 | Mip count |
| 5 | u16 | Flags (not used by the importer) |
| 7 | u32 | Format |
| 11 | per mip: u32 size, u8[size] data | Mip chain, largest first |

The importer decodes **only the top mip** and lets Blender generate its own mipmaps.

### Flags

The names come from meowsandstuff's account of the original source. They fit the shipped data.

| Flag | Name | On the disc |
|---|---|---|
| `0x002` | AMap | Every format 6 texture |
| `0x004` | Mod2xDMap | 20 textures (`~d`, DXT1) |
| `0x008` | AlphaDMap | Every format 3 texture (`~da`) |
| `0x010` | NoCompress | All of formats 14, 16 and 20, plus 24 DXT5 normal maps |
| `0x020` | BumpMap | Every format 20 texture (`~b`) |
| `0x040` | NormalMap | 38 textures, all `~n` |
| `0x080` | Dynamic | 155 textures |
| `0x100` | Linear | Every format 6 texture |

## Formats

| Code | Format | Decoded | Entries on the disc |
|---|---|---|---|
| 0 | Unknown | No | |
| 1 | DXT1 | Yes | 7,799: most colour maps; 1-bit cut-out alpha |
| 2 | DXT2 | As DXT3, like the game | |
| 3 | DXT3 | Yes | 34: explicit 4-bit alpha |
| 4 | DXT4 | As DXT5, like the game | |
| 5 | DXT5 | Yes | 6,599: interpolated alpha |
| 6 | R5G6B5, linear | Yes | 1,928: `~a` masks, apparently one per colour channel |
| 7 | X8R8G8B8, linear | Yes | |
| 8 | A8R8G8B8, linear | Yes | |
| 9 | A4R4G4B4, linear | Yes | |
| 10 | P8, linear | No | |
| 11 | Render target | No | |
| 12 | D16, linear | No | |
| 13 | D24S8, linear | No | |
| 14 | R5G6B5, swizzled | Yes | 431 |
| 15 | X8R8G8B8, swizzled | Yes, opaque | 124: the built-in `default*.tga` colours |
| 16 | A8R8G8B8, swizzled | Yes | 131: skies, HUD |
| 17 | A4R4G4B4, swizzled | Yes | 31: a blank placeholder, `__TextSurface__` |
| 18 | A8L8, swizzled | Yes | |
| 19 | P8, swizzled | Yes | 31: lightmap atlases (`$lmap.tga`) |
| 20 | Q8W8V8U8, swizzled | Yes, see [Bump maps](#bump-maps-format-20) | 52: `droplets~b`, `hud_shimmer~b` |
| 21 | Q8W8V8U8, linear | No | |

Codes without a count are not on the disc, so their decoding is untested. A code marked *No* is an
error, and the texture is treated as missing.

In linear formats the rows are padded to a multiple of 64 bytes (pitch = data size ÷ height). 32-bit
texels are stored as bytes B, G, R, A.

### DXT

These are standard S3TC blocks. DXT1 uses its three-colour-plus-transparent mode when
`c0 ≤ c1`. DXT3 stores 4-bit explicit alpha (×17). DXT5 stores two endpoints and 3-bit indices
(8 or 6 interpolated values).

### Swizzle (NV2A Morton order)

Swizzled formats are stored in Morton order. The texel at `(x, y)`
is at the index formed by interleaving the bits of `x` and `y`, starting with x's bit 0, for as
many bits as both dimensions have. The leftover high bits of the longer dimension follow in
order. This works for non-square power-of-two sizes.

### P8 (lightmaps)

```
u8[w*h]       swizzled palette indices (top mip)
...           smaller mips
u8[1024]      256-entry palette, B, G, R, A, the last 1024 bytes of the entry
```

The palette's alpha is ignored and the result is opaque.

### Bump maps (format 20)

The four bytes of a texel are 0, the vertical slope, the horizontal slope (both signed) and an
unsigned mask. The importer turns them into a normal-map colour: red is the horizontal slope + 128,
green the vertical slope + 128, blue 255, and alpha the mask. No model on the disc uses these two
textures.

## Alpha

A texture reports alpha when any decoded texel has alpha below 255. How a material then uses
that alpha is described in
[xbox-model.md › Materials](xbox-model.md#materials-inferred).
