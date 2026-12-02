# PC texture archives: `texture.zbd`, `rtextureN.zbd`, `rimage.zbd`

Parser: [`formats/pc_texture.py`](../../crimson_skies_importer/formats/pc_texture.py), a port of
CSVM's `TextureZbd.cs`.

| File | Content |
|---|---|
| `ZBD\<chapter>\texture.zbd` | The chapter's textures at full quality |
| `ZBD\<chapter>\rtexture<N>.zbd` | Lower-quality tiers of the same set |
| `ZBD\rimage.zbd` | Shared images, including UI and decal art |

## Layout

```
header (24 bytes)
entry table           count x 40 bytes
global palettes       palette count x 512 bytes
texture records       at the offsets the entries give
```

### Header (24 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | i32 | `0` |
| 4 | i32 | `1` |
| 8 | i32 | Global palette count |
| 12 | i32 | Texture count |
| 16 | 8 bytes | ? |

A file whose first two fields are not `0, 1` is rejected.

### Entry (40 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | char[32] | Name, without extension |
| 32 | i32 | Absolute offset of the texture record |
| 36 | i32 | Global palette index, or `−1` when the texture carries its own palette |

Names can repeat. As CSVM does, the importer renames the second `foo` to `foo-1`, the third to
`foo-2`, and so on.

### Global palettes

Each palette is 256 `u16` RGB565 colours (512 bytes).

### Texture record

A 16-byte header, then the pixels.

| Offset | Type | Field |
|---|---|---|
| 0 | u8 | Flags: `0x04` no alpha; `0x08` full 8-bit alpha; neither = colour-key ("simple") alpha |
| 4 | u16 | Width |
| 6 | u16 | Height |
| 12 | u16 | Palette size. `0` = direct RGB565 pixels |
| 14 | u16 | Render flags (kept, not interpreted) |

Pixels are stored **top row first**.

**Direct colour** (palette size 0):

```
u16[w*h]  RGB565 colour
u8[w*h]   alpha plane        (full-alpha textures only)
```

With simple alpha, a texel whose RGB565 value is exactly `0` is transparent and every other
texel is opaque.

**Paletted** (palette size > 0):

```
u8[w*h]                 palette indices
u8[w*h]                 alpha plane             (full-alpha textures only)
u16[palette size]       local RGB565 palette    (only when the entry's global index is -1 / out of range)
```

Paletted textures with *simple* alpha decode as opaque. This matches CSVM's reader. The game
may key them differently, but nothing that ships depends on it in a way the importer has
found.

### RGB565 expansion

Each 5- or 6-bit channel becomes `round(v × 255 / 31)` or `round(v × 255 / 63)`.

## Lookup

Materials in `gamez.zbd` name textures with an extension (`sky1.tif`), and the archives store
names without one. The lookup tries the full name, then the name without its extension (and
without a trailing dot), case-insensitively.

The importer searches archives in this order, and the first hit wins:

1. The chapter's own `texture.zbd` (level imports only).
2. Every other chapter's `texture.zbd`, in folder order.
3. `ZBD\rimage.zbd`.

The `rtextureN` tiers are not searched, because `texture.zbd` holds the same images at full
quality. A texture found nowhere becomes a magenta material.

## Alpha in Blender

| Alpha class | Blender material |
|---|---|
| None | Opaque |
| Simple | Alpha wired in, *Dithered* render method (cut-out look) |
| Full | Alpha wired in, *Blended* render method |
