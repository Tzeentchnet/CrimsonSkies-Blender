# File formats

These pages describe the binary formats the importer reads, as the importer reads them. They
are written from the parsers in [`crimson_skies_importer/formats/`](../../crimson_skies_importer/formats/)
and the scene builders that consume them ([`pc_import.py`](../../crimson_skies_importer/pc_import.py),
[`xbox_import.py`](../../crimson_skies_importer/xbox_import.py), [`pc_paint.py`](../../crimson_skies_importer/pc_paint.py)).

Where the importer skips a block without decoding it, the page says so. Those bytes are not
explained here. For the PC game, the CSVM project's format notes (`CrimsonSkies-csvm/docs/formats`)
go further than this importer needs. The Xbox layouts were reverse-engineered for this project,
and these pages and the module docstrings are their only write-up. **meowsandstuff** reviewed the
Xbox model and texture pages and supplied corrections, flag names and format names.

## Crimson Skies (PC, 2000)

| File | Where | Page |
|---|---|---|
| `planes.zbd`, `gamez.zbd` | `ZBD\planes.zbd`, `ZBD\<chapter>\gamez.zbd` | [pc-gamez-zbd.md](pc-gamez-zbd.md) |
| `texture.zbd`, `rtextureN.zbd`, `rimage.zbd` | `ZBD\<chapter>\`, `ZBD\rimage.zbd` | [pc-texture-zbd.md](pc-texture-zbd.md) |
| `cam_anim.zbd`, `mis_anim.zbd` | `ZBD\<chapter>\cam_anim.zbd`, `ZBD\<chapter>\<mission>\mis_anim.zbd` | [pc-anim-zbd.md](pc-anim-zbd.md) |
| `crimson.rof`, `crimptch.rof` and their `.BM` paint skins | `GOSDATA\ASSETS\` | [pc-rof-and-bm.md](pc-rof-and-bm.md) |

## Crimson Skies: High Road to Revenge (Xbox, 2003)

| File | Where | Page |
|---|---|---|
| XDVDFS disc image (`.iso`, `.xiso`) | — | [xbox-xiso.md](xbox-xiso.md) |
| Resource package (`.bin`), `airplanes.zip` | Disc root; `airplanes.zip/ca/res/` | [xbox-package.md](xbox-package.md) |
| Compiled model (`.x`, package entry type 1) | Inside packages | [xbox-model.md](xbox-model.md) |
| Texture (package entry type 2) | Inside packages | [xbox-texture.md](xbox-texture.md) |
| Animation (`.anm`, package entry type 4) | Inside packages | [xbox-anm.md](xbox-anm.md) |
| Cinematic (`.cin`, package entry type 5) | Inside packages | [xbox-cin.md](xbox-cin.md) |

## Conventions used on these pages

- Every value is **little-endian**.
- Types: `u8`, `u16`, `u32` unsigned; `i8`, `i16`, `i32` signed; `f32` IEEE single. `T[n]` is an
  array of `n` values. `char[n]` is a fixed-size, NUL-padded Latin-1 string.
- `lstr` (Xbox) is a `u32` byte length, which counts the terminating NUL, followed by that many
  bytes. The importer rejects lengths over 4096.
- Offsets written `@0x10` or `+16` are relative to the start of the record being described.
- `?` marks a field whose meaning is unknown. The importer neither reads nor needs it.
- "Skipped" means the importer steps over the bytes by size without interpreting them.

## Coordinate systems at a glance

| Source | Handedness | Up | Forward | How the importer converts |
|---|---|---|---|---|
| PC (`gamez`, `planes`, anim scripts) | Right-handed | +Y | −Z (aircraft nose) | Nodes keep their local transforms. One root empty is rotated +90° about X. |
| Xbox (models, world chunks, `.anm`) | Left-handed (Direct3D) | +Y | — | Swap Y and Z on every position, matrix, quaternion and scale. Reverse the triangle winding. |

The details are on each format's page.
