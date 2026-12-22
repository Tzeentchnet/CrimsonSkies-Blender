"""Crimson Skies: High Road to Revenge (Xbox): build Blender scenes from resource packages."""

from __future__ import annotations

import fnmatch
import math
import os
import re
import time

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from . import blender_util as bu
from .formats import xbox_anim, xbox_model, xbox_package, xbox_texture, xbox_world

# Direct3D left-handed Y-up -> Blender right-handed Z-up: swap Y and Z. Triangles are reversed
# on the way in: measured against the stored vertex normals, their order is the back face.
C3 = np.array([[1, 0, 0], [0, 0, 1], [0, 1, 0]], dtype=np.float64)
C4 = Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))

# Helper nodes the game never draws as they are: the fast-propeller blur, effect emitter cards and
# the "hidden" group of weapon, exhaust and contrail markers.
_HIDE = re.compile(r"(^prop_fast|^fx|^hidden$)", re.I)
# Collision volumes: the collide_N cards of aircraft and the boundbox of props.
_COLLISION = re.compile(r"^(collide_?\d*|boundbox)$", re.I)
# Damage-state subtrees (<model>_dmg1.._dmgN; _dmg0 is the healthy state) and debris pieces.
_DAMAGE_NODE = re.compile(r"(_dmg[1-9]\d*$|debris|holedmg|engine_dmg|^collapse$)", re.I)
# Whole models that are damage states: debris sets, the falling fuselage of a downed aircraft,
# collapse and damaged-variant models.
_DAMAGE_MODEL = re.compile(r"(debris|_dmg\d|_fusalage|collapse|collaspe)", re.I)


# The render state whose meshes are added to the picture: neon signs, glows, the moon.
_ADDITIVE_STATE = 26  # Model_Add

# How each render state layers its textures, from the game's data.zip/ca/res/shaders.db and shaders.zip:
# (texture slot, operation) in order, over the base texture. A number is an index into the mesh's
# colour ops, which index _OPERATIONS. Slot k is mapped with UV set k. The environment maps of the
# *_Env states and the damage textures of Model_Damage_* are not reproduced.
_OPERATIONS = ("MODULATE", "MODULATE2X", "ADD", "ALPHA")
_LAYERS = {
    34: ((1, 0),),                      # Model_Grime
    35: ((1, 0),),                      # Model_Grime_LMap
    37: ((1, 0),),                      # Model_Grime_LMap_Env
    40: ((1, 0), (2, "ADD_LAST")),      # Model_Grime_LMap_Add: lit windows
    41: ((1, 0), (2, 1)),               # Model_Grime_Grime_LMap
    42: ((1, 0), (2, 1)),               # Model_Grime_Grime
    43: ((1, "MODULATE"), (2, "ADD_LAST")),  # Model_Grime_Add
    51: ((1, "ALPHA"),),                # Model_Detail_Damage: a zeppelin's insignia
    60: ((1, "MODULATE"),),             # Model_Shoreline, whose slot 1 also masks the opacity
    70: ((2, "ALPHA"),),                # Model_Detail_Bump_Env
}
_DETAIL_STATE = 49  # Model_Detail_Detail_LMap: the base's alpha chooses between two detail maps
_SHORELINE_STATE = 60
_BASE_SLOT = {70: 1}  # where it is not slot 0
# The states drawn with the level's lightmap. The game gives these no other light. (The static
# model flag doesn't tell: hangars, towers and cave pieces without it have their part of the atlas.)
_LIGHTMAP_STATES = {32, 33, 35, 37, 40, 41, 49}

ENVIRONMENT_SIZE = (1024, 512)  # reflections as equirectangular images, from 256 x 256 cube faces


def _blend_mode(mesh) -> str:
    """How a mesh is drawn over what is behind it: 'ADD', 'BLEND' or '' (opaque or cut-out).

    Glass, propeller discs, shorelines and smoke have the alpha flag without Z write. With Z write
    the flag says nothing about transparency: those textures' alpha holds a detail mix or a gloss
    mask (sh_valcano, the aircraft skins)."""
    if mesh.render_state == _ADDITIVE_STATE:
        return "ADD"
    if mesh.flags & xbox_model.MAT_ALPHA and not mesh.flags & (xbox_model.MAT_ALPHA_TEST | xbox_model.MAT_ZWRITE):
        return "BLEND"
    return ""


def _is_helper_map(name: str) -> bool:
    """Normal, bump and attribute maps: never a colour."""
    return os.path.splitext(name)[0].lower().endswith(("~n", "~b", "~a"))


def _base_slot(mesh):
    """The slot of a mesh's base texture, or None."""
    slot = _BASE_SLOT.get(mesh.render_state, 0)
    if slot in mesh.textures and not _is_helper_map(mesh.textures[slot]):
        return slot
    return next((k for k in sorted(mesh.textures) if not _is_helper_map(mesh.textures[k])), min(mesh.textures, default=None))


def _uv_sets(mesh, lightmapped):
    """The UV sets a mesh needs: those with values, and those its textures use. A set of zeros
    counts: the game draws the texture's corner texel then."""
    used = set(mesh.uv_sets) | {0}
    if mesh.render_state in _LAYERS or mesh.render_state == _DETAIL_STATE:
        used |= {k for k in (1, 2) if k in mesh.textures}
    if lightmapped and mesh.render_state in _LIGHTMAP_STATES:
        used.add(3)
    return used


def _units_per_texel(mesh, uv_set: int, size: int) -> float:
    """World units a texel of a size-wide texture covers, to the nearest half mip level."""
    tri, uv = mesh.positions[mesh.indices].astype(np.float64), mesh.uvs[mesh.indices, uv_set].astype(np.float64)
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1).sum()
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    tiles = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum()
    if area <= 0 or tiles <= 0:
        return 1.0
    return 2.0 ** (round(2 * math.log2(math.sqrt(area / tiles) / size)) / 2)


def is_damage_model(name: str) -> bool:
    return bool(_DAMAGE_MODEL.search(name or ""))


class XboxOptions:
    def __init__(self, **kw):
        self.entry = kw.get("entry", "")
        self.mode = kw.get("mode", "AUTO")
        self.arrange_spacing = kw.get("arrange_spacing", 30.0)
        self.lightmaps = kw.get("lightmaps", True)
        self.hide_helpers = kw.get("hide_helpers", kw.get("hide_damage", True))
        self.import_collisions = kw.get("import_collisions", False)
        self.damage_states = kw.get("damage_states", "OFF")  # OFF | ON | HIDDEN
        self.normal_maps = kw.get("normal_maps", True)
        self.vertex_colors = kw.get("vertex_colors", True)
        self.animations = kw.get("animations", True)
        self.cinematics = kw.get("cinematics", False)  # a level's story scenes, on the timeline
        self.pack_images = kw.get("pack_images", True)
        self.image_dir = kw.get("image_dir", "")
        self.fps = kw.get("fps", 30)
        self.team_skin = kw.get("team_skin", "NOTEAM")  # NOTEAM | TEAM1 | TEAM2 (multiplayer skins)


def d3d_matrix(m12):
    """A node's 4x3 D3D row-vector matrix as a Blender-space 4x4."""
    m = Matrix(((m12[0], m12[3], m12[6], m12[9]),
                (m12[1], m12[4], m12[7], m12[10]),
                (m12[2], m12[5], m12[8], m12[11]),
                (0.0, 0.0, 0.0, 1.0)))
    return C4 @ m @ C4


class Context:
    """Images and materials shared by everything one import builds."""

    def __init__(self, opts: XboxOptions):
        self.opts = opts
        self.images = bu.ImageCache("", pack=opts.pack_images, save_dir=opts.image_dir or None)
        self.textures = {}  # lower name -> Entry, first package wins
        self.cubes = {}  # lower name -> Entry
        self.materials = {}
        self.alpha_info = {}
        self.has_alpha = {}
        self.opaque_images = set()  # images whose alpha is something else than transparency
        self.lightmap = None
        self.grid_index = 0
        self.stats = {"objects": 0, "meshes": 0, "damage": 0, "colliders": 0}
        self.aux = {}

    def aux_collection(self, kind: str, base):
        """The Damage / Collision collection next to an import collection."""
        key = (kind, base.name)
        col = self.aux.get(key)
        if col is None:
            col = bu.new_collection(f"{base.name} {kind}", base)
            col["cs_role"] = kind
            if kind == "Damage" and self.opts.damage_states == "HIDDEN":
                bu.set_collection_hidden(col, True)
            self.aux[key] = col
        return col

    def summary(self):
        extra = [f"{self.stats[k]} {k}" for k in ("damage", "colliders") if self.stats[k]]
        return (", " + ", ".join(extra)) if extra else ""

    def add_package(self, pkg):
        for k, e in pkg.textures().items():
            self.textures.setdefault(k, e)
        for e in pkg.of_type(xbox_package.TYPE_CUBE):
            self.cubes.setdefault(e.name.lower(), e)

    def image(self, name):
        if not name:
            return None
        e = self.textures.get(name.lower())
        if e is None:
            return None

        def load():
            t = xbox_texture.parse(e.data(), e.name)
            a = t.rgba[..., 3]
            self.has_alpha[name.lower()] = t.has_alpha
            # Only DXT1's 1-bit punch-through alpha (and the uncompressed effect formats) is
            # transparency; DXT3/5 alpha carries blend weights and masks (sh_valcano: detail mix).
            cutout = t.format == 1 or t.format in (14, 15, 16)
            self.alpha_info[name.lower()] = float(np.mean(a < 64)) if (t.has_alpha and cutout) else 0.0
            return t.rgba, t.has_alpha
        return self.images.get(name, load)

    def _alpha_mode(self, img, transparency: bool):
        """Blender blackens a colour by a transparent alpha. Where the alpha is a mask instead, the
        image has to say so; that wins over another material that uses it as transparency."""
        if img is None or img.alpha_mode == "NONE":
            return
        if not transparency:
            self.opaque_images.add(img.name)
        img.alpha_mode = "CHANNEL_PACKED" if img.name in self.opaque_images else "STRAIGHT"

    def material(self, mesh: xbox_model.XMesh, lightmapped: bool, object_tint=False):
        """lightmapped: the mesh is part of a level, so its render state may ask for the lightmap.
        object_tint: a scatter prop, lit by its object's colour."""
        tex, state = mesh.textures, mesh.render_state
        mode = _blend_mode(mesh)
        lightmapped = lightmapped and self.lightmap is not None and state in _LIGHTMAP_STATES and mode != "ADD"
        units = _units_per_texel(mesh, 1, 512) if state == _DETAIL_STATE and 1 in tex else None
        key = (tuple(sorted(tex.items())), mesh.diffuse, state, mesh.color_ops, units,
               self.lightmap.name if lightmapped else None, mode, object_tint)
        mat = self.materials.get(key)
        if mat is not None:
            return mat
        slot0 = _base_slot(mesh)
        base = tex.get(slot0)
        if base and self.opts.team_skin in ("TEAM1", "TEAM2") and "_noteam" in base.lower():
            # multiplayer aircraft ship <name>_noteam / _Team1 / _Team2 variants of the same skin
            i = base.lower().rindex("_noteam")
            variant = base[:i] + ("_Team1" if self.opts.team_skin == "TEAM1" else "_Team2") + base[i + 7:]
            if variant.lower() in self.textures:
                base = variant
        spec = bu.MaterialSpec(os.path.splitext(base)[0] if base else "untextured")
        spec.display_math = True
        spec.image = self.image(base) if base else None
        missing = bool(base) and spec.image is None
        if spec.image is not None:
            frac = self.alpha_info.get(base.lower(), 0.0)
            spec.use_alpha = frac > 0.005 or (mode == "BLEND" and self.has_alpha.get(base.lower(), False))
            self._alpha_mode(spec.image, spec.use_alpha)
        spec.additive = mode == "ADD"
        spec.object_tint = object_tint
        c = mesh.diffuse
        if missing:
            spec.color = (1.0, 0.0, 1.0)
        elif c != 0xFFFFFFFF and c != 0:
            spec.color = (((c >> 16) & 255) / 255.0, ((c >> 8) & 255) / 255.0, (c & 255) / 255.0)
        if mode == "BLEND":
            spec.blend = True
            spec.alpha = (c >> 24) / 255.0
        spec.base_uv = f"UV{slot0 or 0}"
        spec.double_sided = False
        used = {slot0}
        if not missing:
            used |= self._layers(mesh, spec, units)
        for slot in sorted(tex):
            if slot in used:
                continue
            img = self.image(tex[slot])
            if img is None:
                continue
            stem = os.path.splitext(tex[slot])[0].lower()
            if self.opts.normal_maps and stem.endswith(("~n", "~b")) and spec.normal_image is None:
                spec.normal_image = img
                self._alpha_mode(img, False)
                continue
            # ~a maps say what a surface is made of, for collision and bullet impacts
            kind = "attribute map, " if stem.endswith("~a") else ""
            uv = f"UV{slot}" if slot in mesh.uv_sets else "UV0"
            spec.extra_images.append((f"{kind}slot {slot}: {tex[slot]}", img, uv))
        if lightmapped:
            spec.lightmap = self.lightmap
            spec.lightmap_uv = "UV3"
        # What the level's baked light lies on gets no other light, like the water. The shoreline
        # does in the game (sun and ambient), but it has to match the water and sand around it.
        spec.unlit = lightmapped or object_tint or (state == _SHORELINE_STATE and self.lightmap is not None)
        mat = bu.build_material(spec)
        if spec.unlit and hasattr(mat, "cycles"):
            mat.cycles.emission_sampling = "NONE"  # not lamps: don't slow Cycles down with them
        mat["cs_render_state"] = state
        if mode:
            mat["cs_blend"] = mode
        mat["cs_textures"] = ", ".join(f"{k}:{v}" for k, v in sorted(tex.items()))
        self.materials[key] = mat
        return mat

    def _layers(self, mesh, spec, units):
        """Fills in what the mesh's render state lays over the base; returns the slots it used."""
        tex, state = mesh.textures, mesh.render_state
        used = set()
        if state == _DETAIL_STATE and spec.image is not None:
            near = self.image(tex.get(1))
            if near is not None:
                far = self.image(tex.get(2))
                spec.detail = (near, far, "UV1", units)
                for img in (spec.image, near, far):
                    self._alpha_mode(img, False)
                used |= {1, 2}
            return used
        for slot, operation in _LAYERS.get(state, ()):
            img = self.image(tex.get(slot))
            if img is None:
                continue
            if isinstance(operation, int):
                operation = _OPERATIONS[min(mesh.color_ops[operation], 3)]
            self._alpha_mode(img, False)
            spec.layers.append((operation, img, f"UV{slot}"))
            if state == _SHORELINE_STATE:
                spec.alpha_mask = (img, f"UV{slot}")
            used.add(slot)
        return used

    def environment(self, water: xbox_world.Water):
        """What water reflects, as two equirectangular images: the colour (the cube map plus its
        highlights in the specular colour) and the highlights alone (the cube map's alpha), which
        make the water opaque. (None, None) without the cube map."""
        e = self.cubes.get(water.environment.lower())
        if e is None:
            return None, None
        stem = os.path.splitext(e.name)[0]
        tint = "".join(f"{round(255 * min(1.0, max(0.0, c))):02x}" for c in water.specular[:3])
        baked = []

        def bake():
            if not baked:
                w, h = ENVIRONMENT_SIZE
                # the directions Blender's Environment Texture node shows at each pixel, top row first
                phi = np.pi * (1.0 - 2.0 * (np.arange(w) + 0.5) / w)
                theta = np.pi * (0.5 - (np.arange(h) + 0.5) / h)[:, None]
                d = np.stack([np.cos(phi) * np.cos(theta), np.sin(phi) * np.cos(theta),
                              np.sin(theta) * np.ones(w)], axis=-1)
                baked.append(xbox_texture.sample_cube(xbox_texture.parse_cube(e.data(), e.name), d @ C3))
            return baked[0]

        def load(rgb):
            out = np.full(rgb.shape[:2] + (4,), 255, dtype=np.uint8)
            out[..., :3] = np.clip(np.rint(rgb), 0, 255)
            return out, False

        color = self.images.get(f"{stem} reflection {tint}",
                                lambda: load(bake()[..., :3] + bake()[..., 3:] * np.asarray(water.specular[:3])))
        shine = self.images.get(f"{stem} highlights", lambda: load(np.repeat(bake()[..., 3:], 3, axis=-1)))
        if shine is not None:
            shine.colorspace_settings.name = "Non-Color"
        return color, shine

    def water_material(self, mesh: xbox_model.XMesh, water: xbox_world.Water, uv_names):
        """The game's water shader: the environment reflected in the waves of a normal map, over what
        is under the water. Opacity goes from the minimum reflection, seen from above, to the maximum
        at a grazing angle."""
        frame = water.frames[0] if water.frames else mesh.textures.get(0)
        key = ("water", frame, water.environment.lower(), water.min_reflection, water.max_reflection, water.specular)
        mat = self.materials.get(key)
        if mat is not None:
            return mat
        color, shine = self.environment(water)
        mat = bu.build_reflection_material(f"Water {os.path.splitext(water.environment)[0]}", self.image(frame), uv_names[0],
                                           color, shine, water.min_reflection, water.max_reflection)
        mat["cs_render_state"] = mesh.render_state
        mat["cs_blend"] = "BLEND"
        mat["cs_textures"] = ", ".join(f"{k}:{v}" for k, v in sorted(mesh.textures.items()))
        mat["cs_environment"] = water.environment
        self.materials[key] = mat
        return mat


def build_mesh_data(name, meshes, ctx: Context, lightmapped: bool, object_tint=False, water=None):
    """One Blender mesh from a node's mesh records (one material slot per record). water: the water
    record of a water chunk."""
    pos, loops, sizes, pmat = [], [], [], []
    uv_sets = sorted({k for m in meshes for k in _uv_sets(m, lightmapped)})
    uv_names = [f"UV{k}" for k in uv_sets]
    uvs = {k: [] for k in uv_sets}
    normals = []
    mats = []
    offset = 0
    for mi, m in enumerate(meshes):
        p = (m.positions.astype(np.float64) @ C3.T).astype(np.float32)
        pos.append(p)
        ind = m.indices
        ok = (ind[:, 0] != ind[:, 1]) & (ind[:, 1] != ind[:, 2]) & (ind[:, 0] != ind[:, 2])
        ind = ind[ok][:, ::-1]  # the game's front faces wind the other way (matches its normals)
        tri = ind + offset
        loops.append(tri.ravel())
        sizes.append(np.full(len(tri), 3, dtype=np.int32))
        pmat.append(np.full(len(tri), mi, dtype=np.int32))
        corner = ind.ravel()
        for k in uv_sets:
            uv = m.uvs[corner, k].copy()
            uv[:, 1] = 1.0 - uv[:, 1]
            uvs[k].append(uv)
        normals.append((m.normals[corner].astype(np.float64) @ C3.T).astype(np.float32))
        mats.append(ctx.water_material(m, water, uv_names) if water else
                    ctx.material(m, lightmapped, object_tint))
        offset += len(p)
    if not pos:
        return None
    me = bu.build_mesh(name, np.concatenate(pos), np.concatenate(loops), np.concatenate(sizes),
                       np.concatenate(pmat), {f"UV{k}": np.concatenate(uvs[k]) for k in uv_sets},
                       None, np.concatenate(normals), mats)
    ctx.stats["meshes"] += 1
    return me


def _classify(name: str, opts: XboxOptions, in_damage: bool):
    """'collision', 'damage', 'skip' (filtered out by the options) or None for a plain node."""
    if _COLLISION.match(name):
        return "collision" if opts.import_collisions else "skip"
    if not in_damage and _DAMAGE_NODE.search(name):
        return "damage" if opts.damage_states != "OFF" else "skip"
    return None


def build_model(model: xbox_model.XModel, ctx: Context, collection, parent=None, label=None,
                lightmapped=False, in_damage=False):
    """Objects for a model's node tree; returns (root object, {node name: object}, node objects).
    in_damage: the whole model is a damage state (a debris or wreck model), so nothing in it is
    filtered or moved as damage."""
    objs = {}
    by_index = {}
    skinned = model.skinned
    base = collection

    def make(node, parent_obj, depth, hidden=False, coll=collection, damage=in_damage):
        name = node.name or f"node{node.index}"
        role = _classify(name, ctx.opts, damage) if depth > 0 and not skinned else None
        if role == "skip":
            return None
        if role == "collision":
            coll, hidden = ctx.aux_collection("Collision", base), False
        elif role == "damage":
            damage, hidden = True, False
            ctx.stats["damage"] += 1
            if ctx.opts.damage_states == "HIDDEN":
                coll = ctx.aux_collection("Damage", base)
        data = None
        if node.meshes and not skinned:
            data = build_mesh_data(f"{label or model.name}:{name}", node.meshes, ctx, lightmapped)
        if data is None:
            obj = bu.new_empty(name, coll, parent_obj, size=0.3)
        else:
            obj = bu.new_object(name, data, coll, parent_obj)
        obj.matrix_basis = d3d_matrix(node.matrix)
        obj["cs_node_flags"] = node.flags
        obj["cs_node_index"] = node.index
        if role == "collision":
            obj["cs_collision"] = True
            obj.display_type = "WIRE"
            obj.hide_render = True
            ctx.stats["colliders"] += 1
        elif damage:
            obj["cs_damage_state"] = True
        if ctx.opts.hide_helpers and depth > 0 and role != "collision" and _HIDE.search(name):
            hidden = True
        if hidden:
            bu.hide(obj, True)
        ctx.stats["objects"] += 1
        objs.setdefault(name, obj)
        by_index[node.index] = obj
        for c in node.children:
            make(c, obj, depth + 1, hidden, coll, damage)
        return obj

    root = make(model.root, parent, 0)
    if label:
        root.name = label
    root["cs_model"] = model.name
    if skinned:
        _build_skin(model, ctx, collection, root, label or model.name, in_damage)
    return root, objs, by_index


def _build_skin(model, ctx, collection, root, label, in_damage=False):
    """Armature over every node, skinned meshes deformed by it."""
    bpy.context.view_layer.update()
    arm_data = bpy.data.armatures.new(f"{label}_armature")
    arm = bu.new_object(f"{label}_armature", arm_data, collection, root)
    arm.matrix_parent_inverse = Matrix.Identity(4)
    arm.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.objects.active = arm
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    # node transforms in the root's space, from the file: Blender leaves matrix_world stale on the
    # hidden helper nodes
    placed = {}
    for n in model.nodes:
        placed[n.index] = Matrix.Identity(4) if n.parent is None else placed[n.parent.index] @ d3d_matrix(n.matrix)
    edit = {}
    for n in model.nodes:
        if n.index == 0:
            continue
        eb = arm_data.edit_bones.new(n.name or f"node{n.index}")
        loc, rot, _sc = placed[n.index].decompose()
        eb.head = (0, 0, 0)
        eb.tail = (0, 0.1, 0)
        eb.matrix = Matrix.Translation(loc) @ rot.to_matrix().to_4x4()
        edit[n.index] = eb
    for n in model.nodes:
        if n.index in edit and n.parent is not None and n.parent.index in edit:
            edit[n.index].parent = edit[n.parent.index]
    bpy.ops.object.mode_set(mode="OBJECT")
    names = {n.index: (n.name or f"node{n.index}") for n in model.nodes}
    for n in model.nodes:
        if not n.meshes:
            continue
        role = _classify(n.name or "", ctx.opts, in_damage)
        if role == "skip":
            continue
        coll = collection
        if role == "collision":
            coll = ctx.aux_collection("Collision", collection)
        elif role == "damage" and ctx.opts.damage_states == "HIDDEN":
            coll = ctx.aux_collection("Damage", collection)
        me = build_mesh_data(f"{label}:{n.name}", n.meshes, ctx, False)
        obj = bu.new_object(f"{n.name}_skin", me, coll, arm)
        if role == "collision":
            obj.display_type = "WIRE"
            obj.hide_render = True
        elif ctx.opts.hide_helpers and _HIDE.search(n.name or ""):
            bu.hide(obj, True)
        # skinned parts sit at the model's origin; rigid ones (a hammer, effect cards) don't
        obj.matrix_basis = placed[n.index]
        if not n.joints and n.index:  # no joints: the part moves with its own node
            obj.vertex_groups.new(name=names[n.index]).add(range(len(me.vertices)), 1.0, "ADD")
        offset = 0
        for m in n.meshes:
            if n.joints:
                groups = {}
                w = np.concatenate([m.weights, (1.0 - m.weights.sum(axis=1))[:, None]], axis=1)
                for vi in range(len(m.positions)):
                    for k in range(4):
                        wt = float(w[vi, k])
                        if wt <= 1e-4:
                            continue
                        slot = int(round((m.registers[vi, k] - 3) / 3))
                        if not (0 <= slot < len(n.joints)):
                            continue
                        jn = names.get(n.joints[slot][0])
                        if jn is None:
                            continue
                        g = groups.get(jn) or obj.vertex_groups.get(jn) or obj.vertex_groups.new(name=jn)
                        groups[jn] = g
                        g.add([offset + vi], wt, "ADD")
            offset += len(m.positions)
        mod = obj.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
    root["cs_armature"] = arm.name


# ------------------------------------------------------------------------------- animation

def _scene_frame(frame, opts: XboxOptions):
    """The scene frame of an animation frame: the game's 15 frames a second at the scene's rate."""
    return 1.0 + frame * (opts.fps / xbox_anim.FPS)


def _one_hemisphere(quats):
    """Signs flipped so that neighbours are less than half a turn apart: keys are interpolated."""
    q = np.array(quats, dtype=np.float64)
    if len(q) > 1:
        flips = np.where(np.einsum("ij,ij->i", q[1:], q[:-1]) < 0.0, -1.0, 1.0)
        q[1:] *= np.cumprod(flips)[:, None]
    return q


def _object_channels(t):
    """A track's positions, quaternions (w, x, y, z) and scales in Blender's frame."""
    q = t.quat.astype(np.float64)  # x, y, z, w in the D3D frame
    return (t.pos.astype(np.float64) @ C3.T, np.stack([q[:, 3], -q[:, 0], -q[:, 2], -q[:, 1]], axis=1),
            t.scale[:, [0, 2, 1]])


def _bone_channels(t, arm):
    """The same for the pose bone of the track's name, relative to its rest position."""
    pos, quats, scale = _object_channels(t)
    bone = arm.pose.bones[t.target].bone
    rest_local = bone.matrix_local if bone.parent is None else bone.parent.matrix_local.inverted() @ bone.matrix_local
    rest_inv = rest_local.inverted()
    locs, rots, scs = [], [], []
    for i in range(len(pos)):
        l, r, s = (rest_inv @ Matrix.LocRotScale(Vector(pos[i]), Quaternion(quats[i]), Vector(scale[i]))).decompose()
        locs.append(tuple(l))
        rots.append(tuple(r))
        scs.append(tuple(s))
    return locs, _one_hemisphere(rots), scs


def apply_animation(anim: xbox_anim.Animation, objs: dict, opts: XboxOptions, armature=None):
    """Keys every track whose target exists. Returns the number of tracks applied."""
    applied = 0
    for t in anim.tracks:
        frames = _scene_frame(t.frames, opts)
        if armature is not None and t.target in armature.pose.bones:
            _key_pose_bone(anim, t, armature, frames)
            applied += 1
            continue
        obj = objs.get(t.target)
        if obj is None:
            continue
        bu.make_action(f"{anim.name}|{t.target}"[:60], obj, frames, *_object_channels(t))
        applied += 1
    return applied


def _key_pose_bone(anim, t, arm, frames):
    pb = arm.pose.bones[t.target]
    locs, rots, scs = _bone_channels(t, arm)
    act = arm.animation_data.action if arm.animation_data and arm.animation_data.action else None
    if act is None or act.get("cs_anim") != anim.name:
        act = bpy.data.actions.new(anim.name)
        act.use_fake_user = True
        act["cs_anim"] = anim.name
        slot = act.slots.new(id_type="OBJECT", name=arm.name)
        layer = act.layers.new("Layer")
        layer.strips.new(type="KEYFRAME")
        bu.attach_action(arm, act, slot, None)
    slot = act.slots[0]
    bag = act.layers[0].strips[0].channelbag(slot, ensure=True)
    base = f'pose.bones["{t.target}"]'
    pb.rotation_mode = "QUATERNION"
    for path, vals in (("location", locs), ("rotation_quaternion", rots), ("scale", scs)):
        v = np.asarray(vals, dtype=np.float32)
        for i in range(v.shape[1]):
            fc = bag.fcurves.new(f"{base}.{path}", index=i)
            fc.keyframe_points.add(len(frames))
            co = np.empty(len(frames) * 2, dtype=np.float32)
            co[0::2] = frames
            co[1::2] = v[:, i]
            fc.keyframe_points.foreach_set("co", co)
            fc.keyframe_points.foreach_set("interpolation", [1] * len(frames))  # LINEAR
            fc.update()


# ---------------------------------------------------------------------------------- imports

def _models_in(pkg, instances: bool):
    out = []
    for e in pkg.of_type(xbox_package.TYPE_MODEL):
        if ("|" in e.name) == instances:
            out.append(e)
    return out


def _filter(entries, pattern):
    if not pattern:
        return entries
    pats = [p.strip().lower() for p in pattern.split(",") if p.strip()]
    return [e for e in entries if any(fnmatch.fnmatch(e.name.lower(), p) or fnmatch.fnmatch(e.base_name.lower(), p)
                                      or e.base_name.lower() == p or e.base_name.lower() == p + ".x" for p in pats)]


_ROOT_NODE = "Model_Root"
# Maya's default names (pCube7, pCylinder18, polySurface3, group2, result1): most models have
# some, so they say nothing about which model an animation was made for.
_GENERIC_NODE = re.compile(r"^(p(cube|cylinder|sphere|plane|cone|torus|pipe)|polysurface|group|transform|"
                           r"result|curve|locator|null)_?\d*$", re.I)


def _level_anim_units(anim, units):
    """The {target: object} maps a level animation is keyed onto, one per unit it belongs to.

    units: {instance: (objs, node names)}: the built objects by node name, and the names of every
    node of the unit's model, the ones the import filtered out included.
    Levels carry every animation the mission may play, the player weapons' (Plane_Detonator:
    pCube1, body...) included, and models share node names, so one shared name is no evidence.
    The animation goes to the units with the most of its distinctive targets (neither Maya
    default names nor the animation's own group node), at least two of them or all there are
    (several instances of one model tie and all take it); an animation without distinctive
    targets goes to the units that have all of its targets. A Model_Root track is a world
    placement (Beacon_Falling, Talon_Falling), so it goes only to the unit placed where the
    track starts."""
    stem = os.path.splitext(anim.name or "")[0].lower()
    names = {t.target for t in anim.tracks if t.target != _ROOT_NODE and t.target.lower() != stem}
    distinct = {n for n in names if not _GENERIC_NODE.match(n)}
    if distinct:
        score = {k: len(distinct & nn) for k, (_o, nn) in units.items()}
        need = max(min(2, len(distinct)), max(score.values(), default=0))
        chosen = [k for k, s in score.items() if s >= need]
    else:
        chosen = [k for k, (_o, nn) in units.items() if len(names) > 1 and names <= nn]
    out = []
    for k in chosen:
        objs = units[k][0]
        hit = names & objs.keys()
        if hit:
            out.append({n: objs[n] for n in hit})
    for t in anim.tracks:
        if t.target != _ROOT_NODE or not len(t.pos):
            continue
        start = Vector(C3 @ t.pos[0].astype(np.float64))
        best, dist = None, 0.5
        for objs, _names in units.values():
            root = objs.get(_ROOT_NODE)
            if root is not None and (root.matrix_basis.translation - start).length < dist:
                best, dist = root, (root.matrix_basis.translation - start).length
        if best is not None:
            out.append({_ROOT_NODE: best})
    return out


def place_props(pkg, world, ctx: Context, parent_col, root, label, report):
    """The scatter props (trees, rocks, crates): one object per placement and mesh node, all the
    placements of a prop sharing its meshes."""
    if not world.placements:
        return 0
    col = bu.new_collection(f"{label}_props", parent_col)
    models = {e.name.lower(): e for e in reversed(_models_in(pkg, False))}
    parts = {}
    missing = set()
    count = 0
    for index, pos, light in world.placements:
        name = world.props[index]
        if index not in parts:
            parts[index] = []
            e = models.get(f"{name.lower()}.x")
            try:
                if e is None:
                    raise ValueError("not in the package")
                model = xbox_model.read(e.data(), e.name)
            except Exception as exc:
                report(f"  scatter prop {name}: {exc}")
                missing.add(index)
                continue
            placed = {}
            for n in model.nodes:
                placed[n.index] = (placed[n.parent.index] if n.parent else Matrix.Identity(4)) @ d3d_matrix(n.matrix)
                if n.meshes and not _COLLISION.match(n.name or ""):
                    me = build_mesh_data(f"{label}:{name}", n.meshes, ctx, False, object_tint=ctx.opts.lightmaps)
                    parts[index].append((me, placed[n.index]))
        if index in missing:
            continue
        at = Matrix.Translation((pos[0], pos[2], pos[1]))
        tint = bu.srgb_to_linear(light)  # the terrain's lightmap value there, doubled: a display value
        for me, m in parts[index]:
            obj = bu.new_object(name, me, col, root)
            obj.matrix_basis = at @ m
            obj.color = (tint, tint, tint, 1.0)
            obj["cs_model"] = f"{name}.x"
            ctx.stats["objects"] += 1
        count += 1
    return count


def import_level(pkg, ctx: Context, parent_col, report, source=None):
    """source: where the package came from, for the aircraft that cinematics need from another one."""
    t0 = time.time()
    label = os.path.splitext(os.path.basename(pkg.name))[0]
    col = bu.new_collection(f"CS_Xbox_{label}", parent_col)
    root = bu.new_empty(f"{label}_root", col, None, size=20.0, display="ARROWS")
    if ctx.opts.lightmaps:
        for k, e in ctx.textures.items():
            if k.endswith("$lmap.tga") and e.package is pkg:
                ctx.lightmap = ctx.image(e.name)
                break
    # placed unit instances: their root matrix is the world placement
    units_col = bu.new_collection(f"{label}_units", col)
    n_units = 0
    objs_by_model, roots = {}, {}
    for e in _models_in(pkg, True):
        damage_model = is_damage_model(e.base_name)
        if damage_model and ctx.opts.damage_states == "OFF":
            continue
        try:
            model = xbox_model.read(e.data(), e.name)
        except Exception as exc:
            report(f"  {e.name}: {exc}")
            continue
        target = units_col
        if damage_model and ctx.opts.damage_states == "HIDDEN":
            target = ctx.aux_collection("Damage", units_col)
        r, objs, _ = build_model(model, ctx, target, root, label=e.instance_name,
                                 lightmapped=True, in_damage=damage_model)
        r["cs_model"] = e.base_name
        objs_by_model[e.instance_name] = (objs, {n.name for n in model.nodes})
        roots[e.instance_name] = r
        n_units += 1
    # terrain and water chunks of the world section (world-space vertices)
    world_col = bu.new_collection(f"{label}_world", col)
    groups = {}
    try:
        world = xbox_world.read(pkg)
    except Exception as exc:
        report(f"  world section: {exc}")
        world = xbox_world.World()
    for i, (name, mesh) in enumerate(world.chunks):
        groups.setdefault(name, []).append((mesh, world.water.get(i)))
    n_chunks = 0
    for name, meshes in groups.items():
        sub = bu.new_collection(f"{label}_{name}", world_col)
        for i, (m, water) in enumerate(meshes):
            me = build_mesh_data(f"{label}:{name}{i:03d}", [m], ctx, True, water=water)
            if me is None:
                continue
            bu.new_object(f"{name}{i:03d}", me, sub, root)
            ctx.stats["objects"] += 1
            n_chunks += 1
    n_props = place_props(pkg, world, ctx, col, root, label, report)
    # level animations (doors, turrets, falling buildings...) onto the units they belong to
    n_anim = longest = 0
    if ctx.opts.animations:
        for e in pkg.of_type(xbox_package.TYPE_ANIM):
            try:
                anim = xbox_anim.read(e.data())
            except Exception:
                continue
            for objs in _level_anim_units(anim, objs_by_model):
                applied = apply_animation(anim, objs, ctx.opts)
                n_anim += applied
                if applied:
                    longest = max(longest, anim.frame_count)
        if n_anim:
            bu.set_scene_range(math.ceil(_scene_frame(longest, ctx.opts)), ctx.opts.fps)
    ctx.lightmap = None
    scenes = ""
    if ctx.opts.cinematics:
        from . import xbox_cinematics
        count, cameras, absent = xbox_cinematics.import_cinematics(
            pkg, ctx, col, root, {k: (roots[k], v[0]) for k, v in objs_by_model.items()},
            lambda: xbox_cinematics.player_entry(source, ctx), report)
        scenes = f"{count} cinematics with {cameras} cameras" + (f" ({absent} units not in the level)" if absent else "") + ", "
    report(f"Crimson Skies Xbox level {label}: {n_units} units, {n_chunks} terrain/water chunks, {n_props} props, "
           f"{n_anim} animation tracks{ctx.summary()}, {scenes}{len(ctx.images.images)} textures "
           f"in {time.time() - t0:.1f}s")
    return col


def import_models(pkg, ctx: Context, parent_col, report, pattern="", with_anims=True):
    t0 = time.time()
    label = os.path.splitext(os.path.basename(pkg.name))[0]
    col = bu.new_collection(f"CS_Xbox_{label}", parent_col)
    if pattern and pattern.lower().endswith(".bin"):
        pattern = ""
    entries = _filter(_models_in(pkg, False), pattern)
    if not entries:
        entries = _filter(_models_in(pkg, True), pattern)
    built = []
    for e in entries:
        # a damage model named in the pattern is imported whatever the damage setting
        damage_model = is_damage_model(e.base_name)
        if damage_model and ctx.opts.damage_states == "OFF" and not pattern:
            continue
        try:
            model = xbox_model.read(e.data(), e.name)
        except Exception as exc:
            report(f"  {e.name}: {exc}")
            continue
        sub = bu.new_collection(os.path.splitext(e.base_name)[0], col)
        if damage_model and ctx.opts.damage_states == "HIDDEN" and not pattern:
            sub["cs_role"] = "Damage"
            bu.set_collection_hidden(sub, True)
        holder = bu.new_empty(os.path.splitext(e.base_name)[0], sub, None, size=1.0, display="ARROWS")
        r, objs, _ = build_model(model, ctx, sub, holder, lightmapped=False, in_damage=damage_model)
        if "|" in e.name:
            r.matrix_basis = Matrix.Identity(4)
        built.append((e, model, holder, objs))
    # lay out in a grid
    spacing = ctx.opts.arrange_spacing
    if spacing > 0:
        per_row = 8
        for _e, model, holder, _o in built:
            i = ctx.grid_index
            ctx.grid_index += 1
            holder.location = ((i % per_row) * spacing, -(i // per_row) * spacing, 0.0)
    n_anim = 0
    if with_anims and ctx.opts.animations:
        anims = []
        for e in pkg.of_type(xbox_package.TYPE_ANIM):
            try:
                anims.append(xbox_anim.read(e.data()))
            except Exception:
                pass
        for anim in anims:
            targets = {t.target for t in anim.tracks}
            best = max(built, key=lambda b: len(targets & set(b[3])), default=None)
            if best is None or not (targets & set(best[3])):
                continue
            arm = None
            an = best[2].children[0].get("cs_armature") if best[2].children else None
            if an:
                arm = bpy.data.objects.get(an)
            n_anim += apply_animation(anim, best[3], ctx.opts, arm)
        if n_anim:
            longest = max((a.frame_count for a in anims), default=0)
            bu.set_scene_range(math.ceil(_scene_frame(longest, ctx.opts)), ctx.opts.fps)
    report(f"Crimson Skies Xbox {label}: {len(built)} models, {ctx.stats['objects']} objects, "
           f"{n_anim} animation tracks{ctx.summary()}, {len(ctx.images.images)} textures "
           f"in {time.time() - t0:.1f}s")
    return col


def options_from_prefs(p) -> dict:
    """XboxOptions keywords from the add-on preferences (the Xbox game ships no LODs)."""
    return dict(import_collisions=p.import_collisions, damage_states=p.damage_states, animations=p.animations,
                cinematics=p.cinematics, pack_images=p.pack_images, team_skin=p.team_skin)


def import_path(path: str, opts: XboxOptions, report=print):
    ctx = Context(opts)
    low = path.lower()
    if low.endswith(".x"):
        data = open(path, "rb").read()
        if data[:4] == b"xof ":
            raise RuntimeError("authoring-format (xof) .x files are not supported; use the compiled packages")
        folder = os.path.dirname(path)
        model = xbox_model.read(data, os.path.basename(path))
        col = bu.new_collection(f"CS_Xbox_{os.path.basename(path)}")
        build_model(model, ctx, col, None)
        return col
    src = xbox_package.Source(path)
    try:
        if low.endswith(".bin") and not os.path.isdir(path):
            names = [os.path.basename(path)]
            pkgs = [xbox_package.Package(names[0], open(path, "rb").read())]
        else:
            entry = opts.entry.strip()
            if entry:
                pkg_pattern, _, model_pattern = entry.partition(":")
                names = src.resolve(pkg_pattern) or src.resolve(f"*{pkg_pattern}*")
            else:
                names, model_pattern = [], ""
                report("No package given: listing packages. Set 'Package / Entry', e.g. SH_Tutorial.bin or PF_Bandito.bin")
                for n in src.package_names():
                    report(f"  {n}")
                return None
            if not names:
                raise RuntimeError(f"no package matches {entry!r}")
            pkgs = [src.package(n) for n in names]
        model_pattern = ""
        if ":" in opts.entry:
            model_pattern = opts.entry.split(":", 1)[1]
        for pkg in pkgs:
            ctx.add_package(pkg)
        # aircraft packages share effect textures with the default aircraft package
        if not low.endswith(".bin"):
            try:
                for extra in src.resolve("default_airplane.bin"):
                    ctx.add_package(src.package(extra))
            except Exception:
                pass
        cols = []
        for pkg in pkgs:
            mode = opts.mode
            if mode == "AUTO":
                mode = "LEVEL" if pkg.is_level and not model_pattern else "ANIMS"
            if mode == "LEVEL":
                cols.append(import_level(pkg, ctx, None, report, src))
            else:
                cols.append(import_models(pkg, ctx, None, report, model_pattern, with_anims=(mode != "MODELS")))
        return cols
    finally:
        src.close()
