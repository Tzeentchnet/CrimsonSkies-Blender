"""What follows the camera: the cards that turn to it (the PC game's facades: clouds, trees,
flames, lamp glows) and the sky, which is centred on it.

Every import has one hidden empty, the billboard target, held on the scene's camera by a Copy
Location constraint, and every card tracks that empty. The constraint names one camera, so a
handler points it at the new one when the scene's active camera changes. A file opened without
the add-on keeps facing the camera it was saved with. The sky has a Copy Location constraint of its
own, straight to the camera: without one it stays at the world's origin.
"""

from __future__ import annotations

import bpy

from . import blender_util as bu

ROLE = "Billboard Target"
CONSTRAINT = "CS Billboard"
SKY_ROLE = "Sky"
SKY_CONSTRAINT = "CS Sky"
_FOLLOWERS = {ROLE: CONSTRAINT, SKY_ROLE: SKY_CONSTRAINT}  # role -> the constraint that names the camera
# Where the target rests while the scene has no camera: far off in front, so that the cards face
# the front view.
NO_CAMERA = (0.0, -100000.0, 0.0)

_seen = {}  # scene name -> name of the camera its targets follow


def make_target(name: str, collection):
    obj = bu.new_empty(name, collection, None, size=1.0)
    obj.location = NO_CAMERA
    obj["cs_role"] = ROLE
    con = obj.constraints.new("COPY_LOCATION")
    con.name = CONSTRAINT
    con.target = bpy.context.scene.camera
    bu.hide(obj)
    return obj


def anchor_sky(obj):
    """Keeps the sky centred on the scene's camera, as the game does."""
    obj["cs_role"] = SKY_ROLE
    con = obj.constraints.new("COPY_LOCATION")
    con.name = SKY_CONSTRAINT
    con.target = bpy.context.scene.camera
    return con


def track(obj, target, mode: str, axis="TRACK_Z"):
    """Turns a card's local axis to the target: any way with its top up (SphericalY), or only
    about its own Y (CylindricalY)."""
    if mode == "SphericalY":
        con = obj.constraints.new("TRACK_TO")
        con.up_axis = "UP_Y"
    else:
        con = obj.constraints.new("LOCKED_TRACK")
        con.lock_axis = "LOCK_Y"
    con.name = CONSTRAINT
    con.track_axis = axis
    con.target = target
    return con


@bpy.app.handlers.persistent
def _follow_camera(scene, *_args):
    cam = scene.camera
    name = cam.name if cam is not None else ""
    if _seen.get(scene.name) == name:  # this runs on every update: look for targets only on a change
        return
    _seen[scene.name] = name
    for obj in scene.objects:
        follower = _FOLLOWERS.get(obj.get("cs_role")) if obj.type == "EMPTY" else None
        if follower is not None:
            con = obj.constraints.get(follower)
            if con is not None and con.target != cam:
                con.target = cam


@bpy.app.handlers.persistent
def _forget(*_args):
    _seen.clear()


def register():
    bpy.app.handlers.depsgraph_update_post.append(_follow_camera)
    bpy.app.handlers.frame_change_post.append(_follow_camera)  # cameras bound to timeline markers
    bpy.app.handlers.load_post.append(_forget)


def unregister():
    for handlers, fn in ((bpy.app.handlers.depsgraph_update_post, _follow_camera),
                         (bpy.app.handlers.frame_change_post, _follow_camera),
                         (bpy.app.handlers.load_post, _forget)):
        if fn in handlers:
            handlers.remove(fn)
    _seen.clear()
