# Xbox textures (package entry type 2)

Parser: [`formats/xbox_texture.py`](../../crimson_skies_importer/formats/xbox_texture.py).
All 17,158 texture entries on the disc parse.

## Layout

| Offset | Type | Field |
|---|---|---|
| 0 | u16 | Width |
| 2 | u16 | Height |
| 4 | u8 | Mip count |
| 5 | u8 | Flags (not interpreted) |
| 6 | u8 | Flags 2 (not interpreted) |
| 7 | u32 | Format. The importer reads only the low byte |
| 11 | per mip: u32 size, u8[size] data | Mip chain, largest first |

The importer decodes **only the top mip** and lets Blender generate its own mipmaps.

## Formats

| Code | Decoded as | Bytes per texel | Layout | Typical use |
|---|---|---|---|---|
| 1 | DXT1 | 0.5 | 4×4 blocks | Most colour maps; 1-bit cut-out alpha |
| 3 | DXT3 | 1 | 4×4 blocks | Explicit 4-bit alpha |
| 5 | DXT5 | 1 | 4×4 blocks | Interpolated alpha |
| 6 | Two 8-bit channels, linear | 2 | Rows padded (pitch = data size ÷ height) | `~a` masks. The high byte is the mask, shown as greyscale |
| 14 | R5G6B5, swizzled | 2 | Morton order | |
| 15, 16, 20 | A8R8G8B8, swizzled | 4 | Morton order, bytes B, G, R, A | Effects, UI |
| 17 | R5G6B5, linear | 2 | Rows padded | |
| 19 | P8, swizzled | 1 | Morton-order indices | Lightmap atlases (`$lmap.tga`) |

> The module docstring lists format 14 as A4R4G4B4. The decoder treats it as R5G6B5, which is
> what the README states and what the shipped textures look right with.

A format code not in this table is guessed from the top mip's size per texel: 0.5 is DXT1, 1 is
DXT5, 2 is A4R4G4B4 (swizzled), and 4 is A8R8G8B8 (swizzled). Any other size is an error.

### DXT

These are standard S3TC blocks. DXT1 uses its three-colour-plus-transparent mode when
`c0 ≤ c1`. DXT3 stores 4-bit explicit alpha (×17). DXT5 stores two endpoints and 3-bit indices
(8 or 6 interpolated values).

### Swizzle (NV2A Morton order)

Uncompressed formats, other than the "linear" ones, are stored swizzled. The texel at `(x, y)`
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

## Alpha

A texture reports alpha when any decoded texel has alpha below 255. How a material then uses
that alpha is described in
[xbox-model.md › Materials](xbox-model.md#materials-inferred).
