# PC resource archive (`crimson.rof`) and paint skins (`.BM`)

Parser: [`formats/pc_rof.py`](../../crimson_skies_importer/formats/pc_rof.py). Painting:
[`pc_paint.py`](../../crimson_skies_importer/pc_paint.py). Based on CSVM's `rof.md` and
`paint.md`.

The aircraft skins in `texture.zbd` are unpainted **key textures**. The game paints each
aircraft when it loads, using a pattern's `.BM` layers and three colours, and it swaps the
chosen nose, tail and wing decals onto placeholder textures. The importer reproduces this.

## ROF archive

`GOSDATA\ASSETS\crimson.rof` holds the game's UI resources, including the `.BM` skins.
`crimptch.rof`, the patch archive, has the same layout. Where both contain a path, the patch's
copy wins.

The archive is a tree of directory nodes, and the root node is at offset 0.

**Directory node:**

```
u32            entry count
u32            name-pool length
entry[count]   24 bytes each
u8[pool len]   name pool
```

**Entry (24 bytes):**

| Offset | Type | Field |
|---|---|---|
| 0 | u32 | Offset (of the data, or of the child directory node) |
| 4 | u32 | Uncompressed size |
| 8 | u32 | Stored size |
| 12 | u32 | Kind: `0` stored, `1` directory, `2` zlib-compressed |
| 16 | u32 | Name length, including the NUL |
| 20 | u32 | Name offset within this node's pool |

Paths are formed by joining names with `/`. Names are upper case, and the importer matches them
case-insensitively. A zlib member is a plain zlib stream of `stored size` bytes.

## Skin paths

```
ASSETS/GRAPHICS/<PATTERN>/<PREFIX>_<PART>.BM
```

**Patterns**, in the engine's own order:

| # | Folder | Livery |
|---|---|---|
| 0 | `BLACKHAT` | Black Hats |
| 1 | `BLCKSWAN` | Black Swans |
| 2 | `BLAKE` | Blake's Bandits |
| 3 | `BRITISH` | British (RAF) |
| 4 | `FORTUNE` | Fortune Hunters |
| 5 | `HOLLYWD` | Hollywood Knights |
| 6 | `HUGHES` | Hughes Aircraft |
| 7 | `MEDUSAS` | Medusas |
| 8 | `CCCP` | Red Army |
| 9 | `SACTRUST` | Sacred Trust |
| 10 | `GERMAN` | German (Luftwaffe) |
| 11 | `STUDIO` | Studio Security |
| 12 | `BROADWAY` | Broadway |
| 13 | `ITSTAXI` | ITS Taxi |

**Aircraft prefixes:** `agyro` Hoplite, `hel` Hellhound, `bal` Balmoral, `blo` Bloodhawk, `bri`
Brigand, `dev` Devastator, `fir` Firebrand, `fur` Fury, `kes` Kestrel, `pea` Peacemaker, `war`
Warhawk.

Not every aircraft has every pattern. The importer lists the patterns that have at least one
`<PREFIX>_*.BM` file. Fortune Hunters is the only pattern every aircraft has.

A material's texture name (from `gamez`/`planes`) selects its skin. The stem of `dev_fusalage`
is the one exception: its skin is `DEV_FUSALAGE1.BM`.

## `.BM` skin

```
u16 height
u16 width
u8  planes[10 * width * height]
```

With `n = width × height`, the planes are, in order:

| Bytes | Plane |
|---|---|
| `[0, 3n)` | RGB shading map: near-greyscale panel lines and baked shading |
| `[3n, 6n)` | Three 8-bit paint-region weights, for slots 1, 2 and 3. Planar: all of slot 1, then all of slot 2, then all of slot 3. They sum to about 255 |
| `[6n, 10n)` | RGBA decoration overlay (stripes, flashes), interleaved, alpha in the fourth channel |

All planes store their rows **bottom-up**. The importer flips them to top-down to match
`texture.zbd`.

### Painting

For each texel, with colours `c1`, `c2`, `c3` on a 0–255 scale:

```
tint  = (w1·c1 + w2·c2 + w3·c3) / 255
paint = shading · tint / 255
out   = paint · (1 − a) + overlay.rgb · a        where a = overlay.alpha / 255
```

The output alpha is the key texture's alpha when it has one, and 255 otherwise.

### Default colours and decals

The game keeps each pattern's default colours as indices into hangar swatch tables in
`crimson.exe`, not in the ROF. The importer carries the resolved RGB triples in
`pc_rof.PATTERN_COLOURS`, transcribed from CSVM's `hangar_patterns.json` and
`hangar_swatches.json`. Default decals (`pc_rof.PATTERN_DECALS`) come from CSVM's AI schemes.

## Decals

Three textures on each aircraft are 16×16 placeholders: `<prefix>_noselogo`, `<prefix>_taillogo`
and `<prefix>_winglogo`. Painting replaces each with one of 50 numbered decal textures, looked
up by name in the texture archives:

- `00`–`20`: squadron and faction logos (`00BBomber_logo1` … `20Dixie_logo1`)
- `21`–`49`: nose art (`21Ace_star` … `49Ace_Star2`)

The full list is `pc_rof.DECALS`. The decal goes onto the placeholder's own UVs, so its size and
position on the aircraft are fixed by the model.
