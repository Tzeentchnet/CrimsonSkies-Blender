# Xbox disc image (XDVDFS)

Reader: [`formats/xiso.py`](../../crimson_skies_importer/formats/xiso.py). It is read-only and
reads files straight from the image, with no extraction step.

XDVDFS is the original Xbox's disc filesystem. This is a standard format, documented elsewhere
in more depth. This page covers only what the reader relies on.

## Locating the partition

Sectors are 2048 bytes. The volume descriptor is at sector 32 **of the game partition**, and the
partition starts at a different byte offset depending on how the image was made. The reader
tries these offsets in order and uses the first one whose sector 32 begins with the magic:

| Offset | Image kind |
|---|---|
| `0x00000000` | Trimmed / rebuilt `.xiso` |
| `0x18300000` | Full Redump-style dump (video partition first) |
| `0x0FD90000` | Fallback for other dump layouts |
| `0x02080000` | Fallback for other dump layouts |

### Volume descriptor (at `partition + 32 × 2048`)

| Offset | Type | Field |
|---|---|---|
| 0 | char[20] | `MICROSOFT*XBOX*MEDIA` |
| 20 | u32 | Root directory sector |
| 24 | u32 | Root directory size, in bytes |

Sector numbers in the filesystem are relative to the partition start.

## Directories

A directory is one table, `size` bytes long, starting at its sector. The table holds a binary
search tree of entries. Each entry is 4-byte aligned:

| Offset | Type | Field |
|---|---|---|
| 0 | u16 | Left subtree offset, in 4-byte units (`0` = none) |
| 2 | u16 | Right subtree offset, in 4-byte units (`0` = none) |
| 4 | u32 | Start sector |
| 8 | u32 | Size, in bytes |
| 12 | u8 | Attributes. `0x10` = directory |
| 13 | u8 | Name length |
| 14 | char[len] | Name |

An entry whose left and right fields are both `0xFFFF` is padding. The reader walks the tree from
offset 0 and recurses into subdirectories. It builds a case-insensitive map from `/`-separated
paths to entries. Files are contiguous: a file's bytes are `size` bytes from
`partition + sector × 2048`.

## What the importer reads from the disc

- Loose `.bin` files at the root whose first bytes look like a package header. These are the
  levels, menus and shared packages (see [xbox-package.md](xbox-package.md)).
- `airplanes.zip`. This is an ordinary zip with stored (uncompressed) members. It is read into
  memory, and its `ca/res/*.bin` members are the aircraft packages.
