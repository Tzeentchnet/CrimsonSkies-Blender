"""Crimson Skies: High Road to Revenge (Xbox): a level's story cinematics (.cin) on the timeline.

The scenes play one after another. Each is an action, with a slot for every unit and camera, in NLA
strips that end with the scene: outside its scenes a unit is as the level import left it, which a strip
of its own ("Rest") holds.
"""

from __future__ import annotations

import math
import os
import re

import bpy
import numpy as np
from mathutils import Matrix, Quaternion

from . import blender_util as bu
from .formats import xbox_anim, xbox_cin, xbox_model, xbox_package
from .xbox_import import (_ROOT_NODE, _bone_channels, _one_hemisphere, _object_channels, build_model, is_damage_model)

FIELD_OF_VIEW = math.radians(60.0)  # vertical; a constant of the game (NormalViewFov)
# Landings, take-offs, gun mounts, stunts: played wherever the player is, not scenes of the level.
_NOT_STORY = re.compile(r"^(nathan_(land|takeoff|mount|dismount)_|default)", re.I)
# The plane the player flies is the player's choice; this one stands in for it, if the source has it.
_PLAYER, _PLAYER_PACKAGE, _PLAYER_MODEL = "player0", "PF_Devastator.bin", "airplanepf_devastator.x"
# A Blender camera looks along -Z, the game's along +Z (+Y after the conversion)
_LENS = Quaternion((1.0, 0.0, 0.0), math.pi / 2)
_SETCAM = re.compile(r"^setcam\s*(\d+)", re.I)
_VISIBILITY = re.compile(r"^(\w+)\.(show|hide|delete|showpart|hidepart)\b\s*(\S*)", re.I)
_CHANNELS = (("location", 3), ("rotation_quaternion", 4), ("scale", 3))


class _Unit:
    """Something cinematics move: its objects, and how they look outside the scenes."""

    def __init__(self, root, objs, present=True):
        self.root = root
        self.objs = {k.lower(): o for k, o in objs.items()}
        self.armature = bpy.data.objects.get(root.get("cs_armature", ""))
        self.present = present  # part of the level, not only of the scenes
        self.shown = {o: not o.hide_render for o in [root, *root.children_recursive] if o.type == "MESH"}
        if not present:
            for o in self.shown:
                bu.hide(o, True)


def _curve(bag, path, index, frames, values, interpolation):
    fc = bag.fcurves.new(path, index=index)
    if len(values) > 1 and np.ptp(values) == 0:
        frames, values = frames[:1], values[:1]
    fc.keyframe_points.add(len(frames))
    co = np.empty(len(frames) * 2, dtype=np.float32)
    co[0::2], co[1::2] = frames, values
    fc.keyframe_points.foreach_set("co", co)
    fc.keyframe_points.foreach_set("interpolation", [interpolation] * len(frames))  # 0 constant, 1 linear
    fc.update()


class _Action:
    """An action with a slot per object."""

    def __init__(self, name):
        self.action = bpy.data.actions.new(name)
        self.action.use_fake_user = True
        self.strip = self.action.layers.new("Layer").strips.new(type="KEYFRAME")
        self.slots = {}  # object -> (slot, channelbag, {path})

    def slot(self, obj):
        if obj not in self.slots:
            slot = self.action.slots.new(id_type="OBJECT", name=obj.name)
            self.slots[obj] = (slot, self.strip.channelbag(slot, ensure=True), set())
        return self.slots[obj]

    def key(self, obj, path, frames, values, interpolation=1):
        """values: one row per frame."""
        _slot, bag, paths = self.slot(obj)
        if path in paths:  # two tracks of one name: the first counts, as in the rest of the importer
            return
        paths.add(path)
        values = np.asarray(values, dtype=np.float32)
        for i in range(values.shape[1]):
            _curve(bag, path, i, frames, values[:, i], interpolation)

    def visibility(self, obj, states):
        """states: [(frame, shown)]"""
        for path in ("hide_viewport", "hide_render"):
            self.key(obj, path, [f for f, _ in states], [[0.0 if on else 1.0] for _, on in states], 0)


def _track(obj, name):
    ad = obj.animation_data or obj.animation_data_create()
    track = ad.nla_tracks.get(name)
    if track is None:
        track = ad.nla_tracks.new()
        track.name = name
    return track


def _add_strip(obj, track, name, action, slot, start, length, extrapolation):
    st = _track(obj, track).strips.new(name, start, action)
    st.action_slot = slot
    st.action_frame_start, st.action_frame_end = 1.0, 1.0 + length
    st.frame_end = start + length
    st.extrapolation = extrapolation


class _Builder:
    def __init__(self, pkg, ctx, collection, root, level_units, player, report):
        self.pkg, self.ctx, self.root, self.report, self.player = pkg, ctx, root, report, player
        self.collection = bu.new_collection(f"{collection.name.removeprefix('CS_Xbox_')}_cinematics", collection)
        self.rate = ctx.opts.fps / xbox_anim.FPS
        self.level = {k.lower(): v for k, v in level_units.items()}
        self.placed = {k: v[0].matrix_basis.copy() for k, v in self.level.items()}
        self.units = {}
        self.entries = {}  # the package's models, by unit name; placed ones first
        for e in sorted(pkg.of_type(xbox_package.TYPE_MODEL), key=lambda e: e.instance_name is None):
            self.entries.setdefault((e.instance_name or os.path.splitext(e.base_name)[0]).lower(), e)
        self.rest = _Action(f"{collection.name.removeprefix('CS_Xbox_')} Rest")
        self.strips = []
        self.absent = set()
        self.cameras = 0

    # ------------------------------------------------------------------------------ units

    def unit(self, name, create=True):
        key = name.lower()
        u = self.units.get(key)
        if u is None:
            if key in self.level:
                u = _Unit(*self.level[key])
            elif create:
                u = self._extra(name)
            else:
                return None
            self.units[key] = u
        return u

    def _extra(self, name):
        """A unit that is not standing in the level: a model of the package, the player's plane, or
        an empty where the mission would spawn something or play an effect."""
        entry, player = self.entries.get(name.lower()), False
        if entry is None and name.lower() == _PLAYER:
            entry, player = self.player(), True
        if entry is not None:
            try:
                model = xbox_model.read(entry.data(), entry.name)
                root, objs, _ = build_model(model, self.ctx, self.collection, self.root, label=name,
                                            in_damage=is_damage_model(entry.base_name))
                root["cs_model"] = entry.base_name
                if player:
                    root["cs_stand_in"] = True
                return _Unit(root, objs, present=False)
            except Exception as exc:
                self.report(f"  {entry.name}: {exc}")
        self.absent.add(name.lower())
        root = bu.new_empty(name, self.collection, self.root, size=5.0, display="ARROWS")
        root["cs_absent"] = True
        return _Unit(root, {_ROOT_NODE: root}, present=False)

    def _space(self, cin):
        """The world matrix of the unit a relative cinematic belongs to, or None if the file doesn't tell.
        It does when a unit of the level stands at the origin of that space."""
        for a in cin.units():
            t = next((t for t in a.tracks if t.target == _ROOT_NODE), None)
            hit = self.level.get(a.name.lower())
            if t is None or hit is None or np.abs(t.pos).max() > 1e-3 or np.abs(t.quat[:, :3]).max() > 1e-3:
                continue
            loc, rot, _ = self.placed[a.name.lower()].decompose()
            if loc.length > 1.0:  # units that scripts place stand at the world's origin
                return Matrix.LocRotScale(loc, rot, None)
        return None

    # --------------------------------------------------------------------------- one scene

    def add(self, name, cin, start):
        """Puts a cinematic at a frame of the timeline; returns its length in frames, or 0."""
        cameras = cin.cameras()
        space = self._space(cin) if cin.is_relative else None
        if cin.is_relative and space is None:
            return 0
        act = _Action(name)
        length = max(1.0, (cin.frame_count - 1) * self.rate)
        col = bu.new_collection(name, self.collection)
        lenses = {}
        for n, t in sorted(cameras.items()):
            data = bpy.data.cameras.new(f"{name} camera{n}")
            data.sensor_fit, data.angle_y = "VERTICAL", FIELD_OF_VIEW
            data.clip_start, data.clip_end = 0.1, 20000.0
            cam = bu.new_object(data.name, data, col, self.root)
            cam.rotation_mode = "QUATERNION"
            pos, quats, _ = self._world(t, space)
            quats = [tuple(Quaternion(q) @ _LENS) for q in quats]
            frames = 1.0 + t.frames * self.rate
            act.key(cam, "location", frames, pos)
            act.key(cam, "rotation_quaternion", frames, _one_hemisphere(quats))
            cam.location, cam.rotation_quaternion = pos[0], quats[0]
            lenses[n] = cam
        self.cameras += len(lenses)
        moved = set()
        for a in cin.units():
            u = self.unit(a.name)
            moved.add(u)
            for t in a.tracks:
                self._key_track(act, u, t, space)
        self._visibility(act, cin, moved, length)
        for obj, (slot, _bag, _paths) in act.slots.items():
            self.strips.append((obj, "Cinematics", name, act.action, slot, start, length,
                                "HOLD" if obj.type == "CAMERA" else "NOTHING"))
        self._cuts(name, cin, lenses, start)
        self._command_list(name, cin, start)
        return math.ceil(length)

    def _world(self, t, space):
        pos, quats, scale = _object_channels(t)
        if space is not None:
            turn = space.to_quaternion()
            pos = np.array([space @ Matrix.Translation(p).translation for p in pos])
            quats = np.array([turn @ Quaternion(q) for q in quats])
        return pos, _one_hemisphere(quats), scale

    def _key_track(self, act, u, t, space):
        frames = 1.0 + t.frames * self.rate
        arm = u.armature
        if arm is not None and t.target in arm.pose.bones:
            bone = arm.pose.bones[t.target]
            bone.rotation_mode = "QUATERNION"
            values = _bone_channels(t, arm)
            obj, prefix, rest = arm, f'pose.bones["{t.target}"].', bone
        else:
            obj = u.objs.get(t.target.lower())
            if obj is None:  # a damage state that wasn't imported, or a collision volume
                return
            obj.rotation_mode = "QUATERNION"
            values = self._world(t, space if t.target == _ROOT_NODE else None)
            prefix, rest = "", obj
        self._hold(obj, prefix, rest)
        for (path, _n), v in zip(_CHANNELS, values):
            act.key(obj, prefix + path, frames, v)

    def _hold(self, obj, prefix, rest):
        """Keys what the scenes change, as it is without them."""
        for path, _n in _CHANNELS:
            self.rest.key(obj, prefix + path, [1.0], [tuple(getattr(rest, path))])

    def _visibility(self, act, cin, moved, length):
        """The show and hide commands. Models that only exist for the scenes are shown in them."""
        states, whole = {}, {}
        parts = {}
        for u in moved:
            if not u.present:
                states[u] = {o: [(1.0, on)] for o, on in u.shown.items()}
        for f, c in cin.commands():
            m = _VISIBILITY.match(c)
            u = m and self.unit(m[1], create=m[1].lower() in self.units)
            frame = 1.0 + max(f, 0) * self.rate
            if not u or frame > 1.0 + length or not (u.present or u in moved):
                continue
            verb, on = m[2].lower(), m[2].lower().startswith("show")
            mine = states.setdefault(u, {o: [(1.0, on_)] for o, on_ in u.shown.items()})
            if verb.endswith("part"):
                node = u.objs.get(m[3].lower())
                if node is None:
                    continue
                for o in [node, *node.children_recursive]:
                    if o in mine:
                        parts[o] = on
            else:
                whole[u] = on
            for o, keys in mine.items():
                now = whole.get(u, True) and parts.get(o, u.shown[o])
                if keys[-1][0] == frame:
                    keys[-1] = (frame, now)
                elif keys[-1][1] != now:
                    keys.append((frame, now))
        for u, objs in states.items():
            for o, keys in objs.items():
                self.rest.visibility(o, [(1.0, u.present and u.shown[o])])
                act.visibility(o, keys)

    def _cuts(self, name, cin, lenses, start):
        cuts = {0: min(lenses)}
        for f, c in cin.commands():
            m = _SETCAM.match(c)
            if m and int(m[1]) in lenses and f < cin.frame_count:
                cuts[max(f, 0)] = int(m[1])
        last = None
        for f, n in sorted(cuts.items()):
            if n != last:
                marker = bpy.context.scene.timeline_markers.new(f"{name} camera{n}", frame=start + round(f * self.rate))
                marker.camera = lenses[n]
            last = n

    def _command_list(self, name, cin, start):
        lines = [f"{start + round(max(f, 0) * self.rate):6}  {max(f, 0) / xbox_anim.FPS:7.2f}s  {c}"
                 for f, c in cin.commands()]
        text = bpy.data.texts.new(f"{name}.cin")
        text.write(" frame      time  command\n" + "\n".join(lines) + "\n")
        text.cursor_set(0)

    def finish(self):
        """Lays the strips: the rest of every unit under its animation from the level, under its scenes."""
        for obj, (slot, _bag, _paths) in self.rest.slots.items():
            _add_strip(obj, "Rest", "Rest", self.rest.action, slot, 1, 1.0, "HOLD")
            ad = obj.animation_data
            if ad.action is not None:  # as the active action it would play over the scenes
                loop, loop_slot = ad.action, ad.action_slot
                ad.action = None
                _add_strip(obj, "Level", loop.name, loop, loop_slot, 1, max(1.0, loop.frame_range[1] - 1.0), "HOLD")
        for strip in self.strips:
            _add_strip(*strip)


def import_cinematics(pkg, ctx, collection, root, level_units, player, report):
    """Every story scene of a level package, one after another from frame 1. level_units: {unit name:
    (root, {node name: object})}. player: a function that returns the stand-in's model entry or None."""
    b = _Builder(pkg, ctx, collection, root, level_units, player, report)
    scene = bpy.context.scene
    start, count, skipped = 1, 0, []
    for e in sorted(pkg.of_type(xbox_package.TYPE_CINEMATIC), key=lambda e: e.name.lower()):
        name = os.path.splitext(e.name)[0]
        if _NOT_STORY.match(name):
            continue
        try:
            cin = xbox_cin.read(e.data())
        except Exception as exc:
            report(f"  {e.name}: {exc}")
            continue
        length = b.add(name, cin, start) if cin.cameras() else 0
        if not length:
            skipped.append(f"{name} ({'relative to a unit the file does not name' if cin.cameras() else 'no camera'})")
            continue
        start += length + 1
        count += 1
    b.finish()
    if skipped:
        report(f"  cinematics left out: {', '.join(skipped)}")
    if count:
        bu.set_scene_range(start - 1, ctx.opts.fps)
        if scene.camera is None:
            scene.camera = min(scene.timeline_markers, key=lambda m: m.frame).camera
        scene.frame_set(scene.frame_current)
    else:
        bpy.data.actions.remove(b.rest.action)
        bpy.data.collections.remove(b.collection)
    return count, b.cameras, len(b.absent)


def player_entry(source, ctx):
    """The stand-in for the player's aircraft from the import's source, or None."""
    for name in source.resolve(_PLAYER_PACKAGE) if source is not None else ():
        pkg = source.package(name)
        ctx.add_package(pkg)
        return pkg.find(_PLAYER_MODEL, xbox_package.TYPE_MODEL)
    return None
