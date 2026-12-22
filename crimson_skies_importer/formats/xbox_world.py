"""Crimson Skies: High Road to Revenge (Xbox): the world section at the end of a level package.

Read front to back, to the last byte of the file, on every level of the disc:

props    u32 count, count x lstr: the scatter models, without their ".x"
cells    u32 count, then per cell: block header, u32 1, lstr "default1.x", u32 0, u32 1, u32 1,
         u32 100, u32 0, f32 5.0, u32 prop count, prop count x 8 bytes, f32[3] origin
prop     i16[3] offset from the cell's origin in tenths of a unit, u8 index into the prop names,
         u8 light: the terrain's lightmap there, doubled (props have no rotation: the packages
         carry turned copies of a model instead, SH_PalmTree_Md_C_90 and so on)
paths    block header, u32 count, then per path: lstr name, u32 kind, u8 closed, u8[2],
         u32 count and as many f32[3] points, u32 count and as many f32 (one per segment),
         f32[3] first and f32[3] last control point, u8 ?
chunks   as many as the package header declares: lstr name ("Terrain", "Water"), u32 1, u8 0,
         block header, mesh record (see xbox_model.read_mesh). A water chunk is followed by its
         water record.
water    lstr environment map (a cube map, package entry type 3), u8[6], f32 frame time?, u8 ?,
         u32 count, count x lstr normal map frames, f32 minimum and f32 maximum reflection,
         f32[4] specular colour

A block header is u32 100, f32[6] bounds, u32 1, u8[5]. lstr is a u32 length that counts the NUL,
then the characters. Coordinates are Direct3D's: left-handed, Y up.
"""

from __future__ import annotations

import numpy as np

from .binreader import FormatError, Reader

BLOCK_MAGIC = 100
PROP_SCALE = 0.1
_PROP = np.dtype([("offset", "<i2", 3), ("prop", "u1"), ("light", "u1")])


class Water:
    """How a water chunk is drawn: the inputs of the game's water shader."""

    __slots__ = ("environment", "frames", "min_reflection", "max_reflection", "specular")


class World:
    __slots__ = ("props", "placements", "paths", "chunks", "water")

    def __init__(self):
        self.props = []  # scatter model names
        self.placements = []  # (prop index, (x, y, z), light 0..1)
        self.paths = []  # (name, kind, closed, points (n, 3))
        self.chunks = []  # (chunk name, XMesh)
        self.water = {}  # index into chunks -> Water


def _count(r: Reader, size: int, what: str) -> int:
    n = r.u32()
    if n * size > r.remaining():
        raise FormatError(f"implausible {what} count {n} at {r.pos - 4}")
    return n


def _block(r: Reader):
    if r.u32() != BLOCK_MAGIC:
        raise FormatError(f"no block header at {r.pos - 4}")
    r.skip(24 + 4 + 5, "block header")


def _read_cells(r: Reader, w: World):
    for _ in range(_count(r, 97, "scatter cell")):
        _block(r)
        r.skip(4)
        r.lstr()
        r.skip(24, "scatter cell")
        n = _count(r, _PROP.itemsize, "scatter prop")
        rec = np.frombuffer(r.take(n * _PROP.itemsize, "scatter props"), dtype=_PROP)
        origin = np.asarray(r.floats(3))
        if n and int(rec["prop"].max()) >= len(w.props):
            raise FormatError(f"scatter prop {int(rec['prop'].max())} of {len(w.props)}")
        pos = origin + rec["offset"] * PROP_SCALE
        for i in range(n):
            w.placements.append((int(rec["prop"][i]), tuple(pos[i].tolist()), int(rec["light"][i]) / 255.0))


def _read_paths(r: Reader, w: World):
    _block(r)
    for _ in range(_count(r, 48, "path")):
        name = r.lstr()
        kind, closed = r.u32(), r.u8()
        r.skip(2)
        n = _count(r, 12, "path point")
        points = np.asarray(r.floats(3 * n), dtype=np.float32).reshape(n, 3)
        r.skip(4 * _count(r, 4, "path segment"))
        r.skip(24 + 1, "path end")
        w.paths.append((name, kind, bool(closed), points))


def _read_water(r: Reader, environment: str) -> Water:
    water = Water()
    water.environment = environment
    r.skip(6 + 4 + 1, "water record")
    water.frames = [r.lstr() for _ in range(_count(r, 5, "water frame"))]
    water.min_reflection, water.max_reflection = r.floats(2)
    water.specular = r.floats(4)
    return water


def read(pkg) -> World:
    """The world section of a level package (xbox_package.Package)."""
    from . import xbox_model

    w = World()
    r = Reader(pkg.data, pkg.world_offset)
    w.props = [r.lstr() for _ in range(_count(r, 5, "scatter model"))]
    _read_cells(r, w)
    _read_paths(r, w)
    # A water record starts with a name, as a chunk does; what tells them apart is the block
    # header 5 bytes after a chunk's name.
    while r.remaining():
        name = r.lstr()
        if r.remaining() >= 9 and r.u32_at(r.pos + 5) == BLOCK_MAGIC:
            r.skip(5)
            _block(r)
            w.chunks.append((name, xbox_model.read_mesh(r, skinned=False)))
        elif w.chunks:
            w.water[len(w.chunks) - 1] = _read_water(r, name)
        else:
            raise FormatError(f"{pkg.name}: a water record without a chunk at {r.pos}")
    if len(w.chunks) != pkg.declared_meshes:
        raise FormatError(f"{pkg.name}: {len(w.chunks)} world chunks, {pkg.declared_meshes} declared")
    return w
