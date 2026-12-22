"""Crimson Skies: High Road to Revenge (Xbox) compiled .x models (package entry type 1).

Checked against every model on the disc (each parses to its exact end) and against the loader in
the game's default.xbe:

file    u32 model type (0 normal, 1 terrain, 2 deformable), f32[6] bounds, u32 model flags, node,
        type 2 only: joint table of the root node (recursive)
node    u32 name length, name, f32[12] 4x3 matrix (rows: X, Y, Z axes, translation; D3D row
        vectors), f32[6] bounds, u32 node flags, u32 mesh count, mesh*, u32 child count, node*
mesh    material, vertices, triangles, strip, bounding tree, skin weights:
        u32 render state, u32 diffuse (ARGB), u8 material flags, u8 colour op[3], u8 alpha op[3],
        u8 texture mask, one u32-length string per set mask bit (slot 0..4),
        u16 vertex count, vertices x 32 bytes:
            f32 position[3], u32 normal (NORMPACKED3 11:11:10), s16 uv[4][2]
        f32 uv scale[4] (uv = s16 * scale, per set),
        u8 has tangent frames, [u16 count, count x 48 bytes],
        u16 index count, u16 indices (triangle list), u16 sort vertex (0xFFFF none),
        u16 strip index count, u16 strip indices (the same triangles as one strip),
        u8 has bounding tree, [u32 nodes, nodes x 16 bytes],
        type 2 only: u16 count, count x {f32 weight[3], f32 register[4]}
joints  u32 count, count x {u32 joint, f32[16] bind matrix}, then the table of each child node
Every node has a joint table, empty for most; the meshes of a node share its table. A joint is
numbered depth-first from the "Skeleton" node (which is 0), not from the root. A weight's
register r names slot (r - 3) / 3 of the table.
Coordinates are Direct3D's: left-handed, Y up.
"""

from __future__ import annotations

import struct

import numpy as np

from .binreader import FormatError, Reader

VERTEX_SIZE = 32
TEXTURE_SLOTS = 5

TYPE_NORMAL, TYPE_TERRAIN, TYPE_DEFORMABLE = 0, 1, 2
# model flags
MODEL_CASTS_LMAP_SHADOWS, MODEL_RECVS_LMAP_SHADOWS = 0x008, 0x010
MODEL_STATIC, MODEL_CASTS_DYN_SHADOW = 0x100, 0x200
# node flags
NODE_VISIBLE, NODE_UNIFORM_SCALE = 0x01, 0x02
# material flags
MAT_ALPHA, MAT_ALPHA_TEST, MAT_ZWRITE = 0x01, 0x02, 0x04


class XMesh:
    __slots__ = ("render_state", "diffuse", "flags", "color_ops", "alpha_ops", "textures", "positions",
                 "normals", "uvs", "indices", "sort_vertex", "weights", "registers", "end", "uv_sets")

    def __init__(self):
        self.textures = {}  # slot -> name
        self.weights = None
        self.registers = None


class XNode:
    __slots__ = ("name", "matrix", "bounds", "flags", "meshes", "children", "index", "parent", "joints")

    def __init__(self):
        self.meshes = []
        self.children = []
        self.parent = None
        self.joints = []  # [(joint's index in XModel.nodes, 16 floats: bind matrix)]


class XModel:
    __slots__ = ("name", "type", "flags", "bounds", "root", "nodes")

    @property
    def skinned(self):
        return self.type == TYPE_DEFORMABLE

    def all_meshes(self):
        for n in self.nodes:
            for m in n.meshes:
                yield n, m


def _decode_normals(packed: np.ndarray) -> np.ndarray:
    p = packed.astype(np.uint32)
    x = (p & 0x7FF).astype(np.int32)
    y = ((p >> 11) & 0x7FF).astype(np.int32)
    z = ((p >> 22) & 0x3FF).astype(np.int32)
    x = np.where(x >= 1024, x - 2048, x) / 1023.0
    y = np.where(y >= 1024, y - 2048, y) / 1023.0
    z = np.where(z >= 512, z - 1024, z) / 511.0
    return np.stack([x, y, z], axis=-1).astype(np.float32)


def read_mesh(r: Reader, skinned: bool) -> XMesh:
    m = XMesh()
    m.render_state = r.u32()
    m.diffuse = r.u32()
    m.flags = r.u8()
    m.color_ops = tuple(r.take(3))
    m.alpha_ops = tuple(r.take(3))
    mask = r.u8()
    if mask >> TEXTURE_SLOTS:
        raise FormatError(f"bad texture mask {mask:#x} at {r.pos - 1}")
    for slot in range(TEXTURE_SLOTS):
        if mask >> slot & 1:
            m.textures[slot] = r.lstr()
    nv = r.u16()
    raw = np.frombuffer(r.take(nv * VERTEX_SIZE, "vertices"), dtype=np.uint8).reshape(nv, VERTEX_SIZE)
    scales = r.floats(4)
    m.positions = raw[:, 0:12].copy().view("<f4").reshape(nv, 3)
    m.normals = _decode_normals(raw[:, 12:16].copy().view("<u4").reshape(nv))
    uv = raw[:, 16:32].copy().view("<i2").reshape(nv, 4, 2).astype(np.float32)
    uv *= np.asarray(scales, dtype=np.float32)[None, :, None]
    m.uvs = uv
    m.uv_sets = [k for k in range(4) if nv and np.any(raw[:, 16 + 4 * k:20 + 4 * k])]
    if r.u8():
        if r.u16() != nv:
            raise FormatError(f"tangent count mismatch at {r.pos}")
        r.skip(48 * nv)
    ni = r.u16()
    idx = np.asarray(r.u16s(ni), dtype=np.int32)
    if ni % 3 or (ni and idx.max() >= nv):
        raise FormatError(f"bad index list at {r.pos}")
    m.indices = idx.reshape(-1, 3)
    m.sort_vertex = r.u16()
    r.skip(2 * r.u16())  # the same triangles as a strip
    if r.u8():
        n = r.u32()
        if n > 1_000_000:
            raise FormatError("implausible bounding tree")
        r.skip(16 * n)
    if skinned:
        nw = r.u16()
        w = np.frombuffer(r.take(28 * nw, "weights"), dtype="<f4").reshape(nw, 7)
        m.weights = w[:, :3].copy()
        m.registers = w[:, 3:7].copy()
    m.end = r.pos
    return m


def try_read_mesh(data: bytes, offset: int, skinned=False):
    """A mesh record at offset, or None when the bytes there are not one."""
    try:
        r = Reader(data, offset)
        render_state = r.u32_at(offset)
        mask = data[offset + 15]
        if render_state > 512 or mask == 0 or mask >> TEXTURE_SLOTS:
            return None
        m = read_mesh(r, skinned)
        if not all(t.lower().endswith((".tga", ".dds")) for t in m.textures.values()):
            return None
        return m
    except (FormatError, struct.error, ValueError, IndexError):
        return None


def _read_node(r: Reader, model: XModel, skinned: bool, depth=0) -> XNode:
    if depth > 200:
        raise FormatError("node tree too deep")
    n = XNode()
    n.index = len(model.nodes)
    model.nodes.append(n)
    n.name = r.lstr()
    n.matrix = r.floats(12)
    n.bounds = r.floats(6)
    n.flags = r.u32()
    for _ in range(r.u32()):
        n.meshes.append(read_mesh(r, skinned))
    count = r.u32()
    if count > 10000:
        raise FormatError(f"implausible child count at {r.pos}")
    for _ in range(count):
        c = _read_node(r, model, skinned, depth + 1)
        c.parent = n
        n.children.append(c)
    return n


def read(data: bytes, name: str = "") -> XModel:
    r = Reader(data)
    model = XModel()
    model.name = name
    model.type = r.u32()
    model.bounds = r.floats(6)
    model.flags = r.u32()
    model.nodes = []
    model.root = _read_node(r, model, model.skinned)
    if model.skinned:
        _read_joint_tables(r, model)
    if r.pos != len(data):
        raise FormatError(f"model {name}: {len(data) - r.pos} unread bytes")
    return model


def _depth_first(node: XNode):
    yield node
    for c in node.children:
        yield from _depth_first(c)


def _read_joint_tables(r: Reader, model: XModel):
    """One table per node, in the order of the node tree."""
    skeleton = next((n for n in model.nodes if n.name.lower() == "skeleton"), None)
    joints = list(_depth_first(skeleton)) if skeleton is not None else []
    for n in model.nodes:
        for _ in range(r.u32()):
            j = r.u32()
            if j >= len(joints):
                raise FormatError(f"model {model.name}: node {n.name} uses joint {j} of {len(joints)}")
            n.joints.append((joints[j].index, r.floats(16)))
