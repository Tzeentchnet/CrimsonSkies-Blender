"""Crimson Skies: High Road to Revenge (Xbox) texture entries (package entry type 2).

Header, 11 bytes:
    u16 width, u16 height, u8 mip count, u16 flags, u32 format, then per mip {u32 byte size, data}.
The format numbers are the game's own; FORMATS below maps them as the switch in its default.xbe
does. The disc uses 1, 3, 5, 6, 14, 15, 16, 17, 19 and 20.
"Swizzled" formats are stored in Morton order, "linear" ones in rows padded to 64 bytes.
P8 is followed by a 256 x BGRA palette after the last mip.

Cube maps (package entry type 3), header 16 bytes:
    u32 width, u32 height, u32 format, u32 mip count, then for each face (+X, -X, +Y, -Y, +Z, -Z)
    its mip chain as above.
"""

from __future__ import annotations

import struct

import numpy as np

from .binreader import FormatError


class XTexture:
    __slots__ = ("name", "width", "height", "mips", "format", "flags", "rgba", "has_alpha")


def _unpack565(c):
    c = c.astype(np.uint32)
    r = ((c >> 11) & 31) * 255 // 31
    g = ((c >> 5) & 63) * 255 // 63
    b = (c & 31) * 255 // 31
    return np.stack([r, g, b], axis=-1).astype(np.int32)


def _dxt_color_blocks(blocks: np.ndarray, dxt1: bool):
    """blocks: (N, 8) uint8 colour halves -> (N, 16, 4) RGBA uint8."""
    c0 = blocks[:, 0].astype(np.uint16) | (blocks[:, 1].astype(np.uint16) << 8)
    c1 = blocks[:, 2].astype(np.uint16) | (blocks[:, 3].astype(np.uint16) << 8)
    bits = (blocks[:, 4].astype(np.uint32) | (blocks[:, 5].astype(np.uint32) << 8) |
            (blocks[:, 6].astype(np.uint32) << 16) | (blocks[:, 7].astype(np.uint32) << 24))
    p0, p1 = _unpack565(c0), _unpack565(c1)
    four = (c0 > c1) | (not dxt1)
    four = np.asarray(four)
    if four.ndim == 0:
        four = np.full(len(blocks), bool(four))
    p2 = np.where(four[:, None], (2 * p0 + p1) // 3, (p0 + p1) // 2)
    p3 = np.where(four[:, None], (p0 + 2 * p1) // 3, 0)
    pal = np.stack([p0, p1, p2, p3], axis=1)  # (N, 4, 3)
    alpha = np.full((len(blocks), 4), 255, dtype=np.int32)
    if dxt1:
        alpha[~four, 3] = 0
    idx = (bits[:, None] >> (2 * np.arange(16, dtype=np.uint32))[None, :]) & 3  # (N, 16)
    rows = np.arange(len(blocks))[:, None]
    rgb = pal[rows, idx]  # (N, 16, 3)
    a = alpha[rows, idx]
    return np.concatenate([rgb, a[..., None]], axis=-1).astype(np.uint8)


def _dxt5_alpha(blocks: np.ndarray):
    a0 = blocks[:, 0].astype(np.int32)
    a1 = blocks[:, 1].astype(np.int32)
    bits = np.zeros(len(blocks), dtype=np.uint64)
    for i in range(6):
        bits |= blocks[:, 2 + i].astype(np.uint64) << np.uint64(8 * i)
    idx = ((bits[:, None] >> (3 * np.arange(16, dtype=np.uint64))[None, :]) & np.uint64(7)).astype(np.int32)
    pal = np.zeros((len(blocks), 8), dtype=np.int32)
    pal[:, 0], pal[:, 1] = a0, a1
    big = a0 > a1
    for i in range(1, 7):
        pal[:, 1 + i] = np.where(big, ((7 - i) * a0 + i * a1) // 7, 0)
    for i in range(1, 5):
        pal[:, 1 + i] = np.where(big, pal[:, 1 + i], ((5 - i) * a0 + i * a1) // 5)
    pal[:, 6] = np.where(big, pal[:, 6], 0)
    pal[:, 7] = np.where(big, pal[:, 7], 255)
    return pal[np.arange(len(blocks))[:, None], idx].astype(np.uint8)


def _dxt3_alpha(blocks: np.ndarray):
    nib = np.empty((len(blocks), 16), dtype=np.uint8)
    nib[:, 0::2] = blocks[:, :8] & 0x0F
    nib[:, 1::2] = blocks[:, :8] >> 4
    return nib * 17


def decode_dxt(data: bytes, w: int, h: int, kind: str) -> np.ndarray:
    bw, bh = max(1, (w + 3) // 4), max(1, (h + 3) // 4)
    bsize = 8 if kind == "DXT1" else 16
    need = bw * bh * bsize
    raw = np.frombuffer(data, dtype=np.uint8, count=min(need, len(data)))
    if len(raw) < need:
        raw = np.concatenate([raw, np.zeros(need - len(raw), dtype=np.uint8)])
    blk = raw.reshape(bw * bh, bsize)
    if kind == "DXT1":
        px = _dxt_color_blocks(blk, True)
    else:
        px = _dxt_color_blocks(blk[:, 8:], False)
        px[:, :, 3] = _dxt5_alpha(blk[:, :8]) if kind == "DXT5" else _dxt3_alpha(blk[:, :8])
    img = px.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return np.ascontiguousarray(img[:h, :w])


def unswizzle(raw: np.ndarray, w: int, h: int) -> np.ndarray:
    """Xbox (NV2A) swizzle: texel (x, y) lives at the interleave of x and y bits, x first,
    for the bits both dimensions share; leftover bits of the longer side come after."""
    xs = np.arange(w, dtype=np.int64)
    ys = np.arange(h, dtype=np.int64)
    ox = np.zeros(w, dtype=np.int64)
    oy = np.zeros(h, dtype=np.int64)
    bit = 0
    xb = yb = 0
    wb, hb = (w - 1).bit_length(), (h - 1).bit_length()
    while xb < wb or yb < hb:
        if xb < wb:
            ox |= ((xs >> xb) & 1) << bit
            xb += 1
            bit += 1
        if yb < hb:
            oy |= ((ys >> yb) & 1) << bit
            yb += 1
            bit += 1
    idx = oy[:, None] + ox[None, :]
    return raw[idx]


def _argb8888(raw: np.ndarray):
    # memory order B, G, R, A
    return np.stack([raw[..., 2], raw[..., 1], raw[..., 0], raw[..., 3]], axis=-1)


def _argb4444(v: np.ndarray):
    v = v.astype(np.uint16)
    return np.stack([((v >> 8) & 15) * 17, ((v >> 4) & 15) * 17, (v & 15) * 17, ((v >> 12) & 15) * 17],
                    axis=-1).astype(np.uint8)


def _rgb565(v: np.ndarray):
    v = v.astype(np.uint32)
    return np.stack([((v >> 11) & 31) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31,
                     np.full(v.shape, 255)], axis=-1).astype(np.uint8)


def _a8l8(v: np.ndarray):
    lum = (v & 0xFF).astype(np.uint8)
    return np.stack([lum, lum, lum, (v >> 8).astype(np.uint8)], axis=-1)


def _bump(raw: np.ndarray):
    """Signed bump map as a normal-map colour. Bytes: 0, vertical slope, horizontal slope (both
    signed), mask (unsigned)."""
    slope = raw[..., 1:3] ^ 0x80  # signed -> 128-biased
    return np.stack([slope[..., 1], slope[..., 0], np.full(raw.shape[:-1], 255, np.uint8), raw[..., 3]], axis=-1)


# FLAG_AMAP: an attribute map (~a). Its colours name the surface's materials (materials.db) for the
# game's collision and projectile impacts; nothing of it is drawn.
FLAG_AMAP, FLAG_MOD2X_DMAP, FLAG_ALPHA_DMAP, FLAG_NO_COMPRESS = 0x002, 0x004, 0x008, 0x010
FLAG_BUMP_MAP, FLAG_NORMAL_MAP, FLAG_DYNAMIC, FLAG_LINEAR = 0x020, 0x040, 0x080, 0x100

# format -> (pixel layout, swizzled). The game loads 2 as DXT3 and 4 as DXT5. The formats left out
# (0 unknown, 10 linear P8, 11 render target, 12/13 depth, 21 linear bump) aren't on the disc.
FORMATS = {
    1: ("DXT1", False), 2: ("DXT3", False), 3: ("DXT3", False), 4: ("DXT5", False), 5: ("DXT5", False),
    6: ("R5G6B5", False), 7: ("X8R8G8B8", False), 8: ("A8R8G8B8", False), 9: ("A4R4G4B4", False),
    14: ("R5G6B5", True), 15: ("X8R8G8B8", True), 16: ("A8R8G8B8", True), 17: ("A4R4G4B4", True),
    18: ("A8L8", True), 19: ("P8", True), 20: ("Q8W8V8U8", True),
}
_WORD = {"R5G6B5": _rgb565, "A4R4G4B4": _argb4444, "A8L8": _a8l8}


def _texels(payload, w, h, bpp, swizzled):
    """The top mip as (h, w, bpp) bytes in row order."""
    if swizzled:
        return unswizzle(np.frombuffer(payload, np.uint8, count=w * h * bpp).reshape(-1, bpp), w, h)
    pitch = len(payload) // h
    return np.frombuffer(payload, np.uint8, count=pitch * h).reshape(h, pitch)[:, :w * bpp].reshape(h, w, bpp)


def _decode(payload, w, h, layout, swizzled) -> np.ndarray:
    """One mip of any layout but P8 as (h, w, 4) RGBA."""
    if layout.startswith("DXT"):
        return decode_dxt(payload, w, h, layout)
    if layout in _WORD:
        return _WORD[layout](_texels(payload, w, h, 2, swizzled).copy().view("<u2")[..., 0])
    if layout == "Q8W8V8U8":
        return _bump(_texels(payload, w, h, 4, swizzled))
    rgba = _argb8888(_texels(payload, w, h, 4, swizzled))
    if layout == "X8R8G8B8":
        rgba[..., 3] = 255
    return rgba


def parse(data: bytes, name: str = "") -> XTexture:
    if len(data) < 15:
        raise FormatError(f"texture {name}: too short")
    w, h, mips, flags, fmt, size = struct.unpack_from("<HHBHII", data, 0)
    payload = data[15:15 + size]
    layout, swizzled = FORMATS.get(fmt, (None, False))
    if layout is None:
        raise FormatError(f"texture {name}: unsupported format {fmt}")
    if layout == "P8":
        # the 256-colour B,G,R,A palette follows the mip chain
        pal = np.frombuffer(data, dtype=np.uint8, count=1024, offset=len(data) - 1024).reshape(256, 4)
        rgba = _argb8888(pal[_texels(payload, w, h, 1, swizzled)[..., 0]])
        rgba[..., 3] = 255
    else:
        rgba = _decode(payload, w, h, layout, swizzled)
    t = XTexture()
    t.name, t.width, t.height, t.mips, t.format, t.flags = name, w, h, mips, fmt, flags
    t.rgba = rgba
    t.has_alpha = bool((rgba[..., 3] < 255).any())
    return t


def parse_cube(data: bytes, name: str = "") -> np.ndarray:
    """The top mip of a cube map's faces, (6, h, w, 4) RGBA: +X, -X, +Y, -Y, +Z, -Z."""
    if len(data) < 20:
        raise FormatError(f"cube map {name}: too short")
    w, h, fmt, mips = struct.unpack_from("<4I", data, 0)
    layout, swizzled = FORMATS.get(fmt, (None, False))
    if layout in (None, "P8"):
        raise FormatError(f"cube map {name}: unsupported format {fmt}")
    if w != h or not 0 < w <= 4096 or not 0 < mips <= 13:
        raise FormatError(f"cube map {name}: {w} x {h}, {mips} mips")
    faces, off = [], 16
    for _ in range(6):
        for mip in range(mips):
            if off + 4 > len(data):
                raise FormatError(f"cube map {name}: cut off")
            size = struct.unpack_from("<I", data, off)[0]
            if off + 4 + size > len(data):
                raise FormatError(f"cube map {name}: cut off")
            if mip == 0:
                faces.append(_decode(data[off + 4:off + 4 + size], w, h, layout, swizzled))
            off += 4 + size
    if off != len(data):
        raise FormatError(f"cube map {name}: {len(data) - off} unread bytes")
    return np.stack(faces)


def sample_cube(faces: np.ndarray, d: np.ndarray) -> np.ndarray:
    """The texels a Direct3D cube map shows in the directions d (..., 3), bilinear within a face."""
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    ax, ay, az = np.abs(x), np.abs(y), np.abs(z)
    on_x, on_y = (ax >= ay) & (ax >= az), (ay > ax) & (ay >= az)
    face = np.where(on_x, np.where(x > 0, 0, 1), np.where(on_y, np.where(y > 0, 2, 3), np.where(z > 0, 4, 5)))
    s = np.choose(face, [-z, z, x, x, x, -x])
    t = np.choose(face, [-y, -y, z, -z, -y, -y])
    major = np.where(on_x, ax, np.where(on_y, ay, az))
    n = faces.shape[1]
    u = np.clip((s / major + 1.0) * n / 2.0 - 0.5, 0, n - 1)
    v = np.clip((t / major + 1.0) * n / 2.0 - 0.5, 0, n - 1)
    u0, v0 = u.astype(int), v.astype(int)
    u1, v1 = np.minimum(u0 + 1, n - 1), np.minimum(v0 + 1, n - 1)
    fu, fv = (u - u0)[..., None], (v - v0)[..., None]
    top = faces[face, v0, u0] * (1 - fu) + faces[face, v0, u1] * fu
    bottom = faces[face, v1, u0] * (1 - fu) + faces[face, v1, u1] * fu
    return top * (1 - fv) + bottom * fv
