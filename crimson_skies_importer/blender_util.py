"""Blender-side helpers shared by the PC and Xbox importers."""

from __future__ import annotations

import math
import os

import bpy
import numpy as np
from mathutils import Matrix

# Game Y-up (x, y, z) -> Blender Z-up (x, -z, y): a +90 degree turn about X on the import root.
Y_UP_TO_Z_UP = Matrix.Rotation(math.radians(90.0), 4, "X")


# --------------------------------------------------------------------------- collections / objects

def new_collection(name: str, parent=None):
    col = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(col)
    return col


def new_object(name: str, data, collection, parent=None):
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def new_empty(name: str, collection, parent=None, size=0.5, display="PLAIN_AXES"):
    obj = new_object(name, None, collection, parent)
    obj.empty_display_size = size
    obj.empty_display_type = display
    return obj


def hide(obj, hidden=True):
    obj.hide_viewport = hidden
    obj.hide_render = hidden


def _layer_collection(layer_col, col):
    if layer_col.collection == col:
        return layer_col
    for child in layer_col.children:
        found = _layer_collection(child, col)
        if found is not None:
            return found
    return None


def set_collection_hidden(col, hidden=True):
    """Turns a collection's visibility (the outliner eye, in every view layer) off or on, and
    keeps it out of renders while hidden."""
    for vl in bpy.context.scene.view_layers:
        lc = _layer_collection(vl.layer_collection, col)
        if lc is not None:
            lc.hide_viewport = hidden
    col.hide_render = hidden


def box_object(name: str, lo, hi, collection, parent=None):
    """A wireframe box mesh from lo to hi in the parent's space (a collision volume)."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    obj = new_object(name, me, collection, parent)
    obj.matrix_parent_inverse = Matrix.Identity(4)
    obj.display_type = "WIRE"
    obj.hide_render = True
    return obj


# --------------------------------------------------------------------------- images

class ImageCache:
    """bpy images keyed by texture name; created once, optionally packed or written to disk."""

    def __init__(self, prefix: str, pack: bool = True, save_dir: str | None = None):
        self.prefix = prefix
        self.pack = pack
        self.save_dir = save_dir
        self.images = {}

    def get(self, key: str, loader):
        """loader() -> (rgba uint8 (h, w, 4) top row first, has_alpha) or None."""
        k = key.lower()
        if k in self.images:
            return self.images[k]
        img = None
        try:
            res = loader()
        except Exception as exc:  # a broken texture must not stop a whole import
            print(f"[CrimsonSkies] texture {key}: {exc}")
            res = None
        if res is not None:
            rgba, has_alpha = res
            img = make_image(f"{self.prefix}{key}", rgba, has_alpha, self.pack, self.save_dir)
        self.images[k] = img
        return img


def make_image(name: str, rgba: np.ndarray, has_alpha: bool, pack=True, save_dir=None):
    h, w = rgba.shape[:2]
    img = bpy.data.images.new(name, width=w, height=h, alpha=has_alpha)
    flipped = np.ascontiguousarray(rgba[::-1])  # Blender rows run bottom-up
    img.pixels.foreach_set((flipped.astype(np.float32) / 255.0).ravel())
    img.alpha_mode = "STRAIGHT" if has_alpha else "NONE"
    if save_dir:
        os.makedirs(save_dir, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
        path = os.path.join(save_dir, safe + ".png")
        img.filepath_raw = path
        img.file_format = "PNG"
        img.save()
        img.source = "FILE"
    elif pack:
        img.pack()
    return img


# --------------------------------------------------------------------------- materials

class MaterialSpec:
    __slots__ = ("name", "image", "color", "alpha", "use_alpha", "blend", "double_sided",
                 "vertex_colors", "unlit", "extra_images", "uv_scroll", "normal_image", "base_uv",
                 "lightmap", "lightmap_uv", "additive", "object_tint", "display_math", "layers", "detail",
                 "alpha_mask")

    def __init__(self, name):
        self.name = name
        self.image = None
        self.color = (1.0, 1.0, 1.0)
        self.alpha = 1.0
        self.use_alpha = False
        self.blend = False  # alpha blend (vs. dithered/clip)
        self.double_sided = True
        self.vertex_colors = None  # color attribute name to multiply in, or None
        self.unlit = False
        self.extra_images = []  # (label, image, uv_map) shown unlinked for reference
        self.uv_scroll = None
        self.normal_image = None
        self.base_uv = None  # UV map name for the base texture (None = the active one)
        self.lightmap = None  # image multiplied in at 2x (needs display_math)
        self.lightmap_uv = None
        self.additive = False  # added to what is behind it (glows, neon signs)
        # multiply in the object's own colour, Object Properties > Viewport Display (needs display_math)
        self.object_tint = False
        # Xbox: color is a display (sRGB) value, and the layers are combined in display space as the
        # game's texture stages do, not in Blender's linear space
        self.display_math = False
        self.layers = []  # (operation, image, uv_map) over the base: MODULATE, MODULATE2X, ADD, ALPHA, or
        #                   ADD_LAST: added on top of the lightmap
        self.detail = None  # (image where the base's alpha is 1, image where it is 0, uv_map, units per texel)
        self.alpha_mask = None  # (image, uv_map): opacity x 2 x this image's alpha


def build_material(spec: MaterialSpec):
    mat = bpy.data.materials.new(spec.name)
    mat.use_backface_culling = not spec.double_sided
    tree = mat.node_tree
    nodes, links = tree.nodes, tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (700, 0)
    if spec.additive:
        shader = nodes.new("ShaderNodeEmission")
        shader.location = (250, -50)
        color_in, alpha_in = shader.inputs["Color"], None
        transp = nodes.new("ShaderNodeBsdfTransparent")
        transp.location = (250, 150)
        add = nodes.new("ShaderNodeAddShader")
        add.location = (480, 0)
        links.new(transp.outputs[0], add.inputs[0])
        links.new(shader.outputs[0], add.inputs[1])
        links.new(add.outputs[0], out.inputs["Surface"])
    elif spec.unlit:
        shader = nodes.new("ShaderNodeEmission")
        color_in, alpha_in = shader.inputs["Color"], None
        mix = nodes.new("ShaderNodeMixShader")
        transp = nodes.new("ShaderNodeBsdfTransparent")
        mix.location, transp.location = (480, 0), (250, 150)
        shader.location = (250, -50)
        links.new(transp.outputs[0], mix.inputs[1])
        links.new(shader.outputs[0], mix.inputs[2])
        links.new(mix.outputs[0], out.inputs["Surface"])
        alpha_in = mix.inputs[0]
        alpha_in.default_value = spec.alpha
    else:
        shader = nodes.new("ShaderNodeBsdfPrincipled")
        shader.location = (300, 0)
        shader.inputs["Roughness"].default_value = 0.8
        links.new(shader.outputs[0], out.inputs["Surface"])
        color_in, alpha_in = shader.inputs["Base Color"], shader.inputs["Alpha"]
        alpha_in.default_value = spec.alpha
    base_rgb = (*spec.color, 1.0)
    color_src = None
    alpha_src = None
    base_tex = None
    if spec.image is not None:
        tex = base_tex = nodes.new("ShaderNodeTexImage")
        tex.name = tex.label = "CS Base Texture"
        tex.image = spec.image
        tex.location = (-400, 100)
        tex.interpolation = "Linear"
        color_src = tex.outputs["Color"]
        if spec.use_alpha:
            alpha_src = tex.outputs["Alpha"]
        if spec.uv_scroll and any(spec.uv_scroll):
            mapping = _scroll_mapping(tree, spec.uv_scroll)
            links.new(mapping.outputs[0], tex.inputs["Vector"])
        elif spec.base_uv:
            uvn = nodes.new("ShaderNodeUVMap")
            uvn.uv_map = spec.base_uv
            uvn.location = (-600, 100)
            links.new(uvn.outputs[0], tex.inputs["Vector"])
    if spec.display_math:
        base_rgb = (*(srgb_to_linear(c) for c in spec.color), 1.0)
        if color_src is None or spec.color != (1.0, 1.0, 1.0) or spec.layers or spec.detail or spec.lightmap \
                or spec.object_tint:
            color_src = _display_layers(tree, spec, base_tex)
    elif spec.image is None or spec.color != (1.0, 1.0, 1.0):
        if color_src is None:
            color_in.default_value = base_rgb
        else:
            mul = _mix_multiply(nodes, (-100, 150))
            _sock(mul.inputs, "B_Color").default_value = base_rgb
            links.new(color_src, _sock(mul.inputs, "A_Color"))
            color_src = _sock(mul.outputs, "Result_Color")
    if spec.vertex_colors:
        vc = nodes.new("ShaderNodeVertexColor")
        vc.layer_name = spec.vertex_colors
        vc.location = (-400, -200)
        mul = _mix_multiply(nodes, (50, 0))
        if color_src is None:
            _sock(mul.inputs, "A_Color").default_value = base_rgb
        else:
            links.new(color_src, _sock(mul.inputs, "A_Color"))
        links.new(vc.outputs["Color"], _sock(mul.inputs, "B_Color"))
        color_src = _sock(mul.outputs, "Result_Color")
    if color_src is not None:
        links.new(color_src, color_in)
    if alpha_src is not None and alpha_in is not None:
        if spec.alpha < 1.0:
            m = nodes.new("ShaderNodeMath")
            m.operation = "MULTIPLY"
            m.inputs[1].default_value = spec.alpha
            links.new(alpha_src, m.inputs[0])
            alpha_src = m.outputs[0]
        if spec.alpha_mask is not None:
            mask = _image_node(tree, *spec.alpha_mask, "opacity mask", (-400, 400))
            twice = nodes.new("ShaderNodeMath")
            twice.operation, twice.location = "MULTIPLY", (-250, 500)
            twice.inputs[1].default_value = 2.0
            links.new(mask.outputs["Alpha"], twice.inputs[0])
            m = nodes.new("ShaderNodeMath")
            m.operation, m.location, m.use_clamp = "MULTIPLY", (-100, 400), True
            links.new(alpha_src, m.inputs[0])
            links.new(twice.outputs[0], m.inputs[1])
            alpha_src = m.outputs[0]
        links.new(alpha_src, alpha_in)
    if spec.normal_image is not None and not spec.unlit and not spec.additive:
        spec.normal_image.colorspace_settings.name = "Non-Color"
        nt = _image_node(tree, spec.normal_image, spec.base_uv, "normal map", (-1000, -450))
        links.new(_d3d_normal(tree, nt.outputs["Color"], spec.base_uv, (-700, -450)), shader.inputs["Normal"])
    y = -700 if not spec.display_math else -1600
    for label, img, uvmap in spec.extra_images:
        _image_node(tree, img, uvmap, label, (-700, y))
        y -= 280
    if base_tex is not None:
        nodes.active = base_tex  # what Solid/Workbench texture mode displays
    transparent = spec.additive or (spec.use_alpha and spec.image is not None) or spec.alpha < 1.0
    if transparent:
        mat.surface_render_method = "BLENDED" if spec.blend or spec.additive else "DITHERED"
    return mat


def srgb_to_linear(v: float) -> float:
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _image_node(tree, image, uv_map, label, location):
    t = tree.nodes.new("ShaderNodeTexImage")
    t.image, t.label, t.location = image, label, location
    if uv_map:
        uvn = tree.nodes.new("ShaderNodeUVMap")
        uvn.uv_map, uvn.location = uv_map, (location[0] - 200, location[1])
        tree.links.new(uvn.outputs[0], t.inputs["Vector"])
    return t


def _d3d_normal(tree, color, uv_map, location):
    """The normal of a Direct3D normal map: its green points down the image, Blender's up."""
    nodes, links = tree.nodes, tree.links
    x, y = location
    split = nodes.new("ShaderNodeSeparateColor")
    split.location = (x, y)
    links.new(color, split.inputs[0])
    flip = nodes.new("ShaderNodeMath")
    flip.operation, flip.label, flip.location = "SUBTRACT", "flip green", (x + 180, y - 100)
    flip.inputs[0].default_value = 1.0
    links.new(split.outputs[1], flip.inputs[1])
    join = nodes.new("ShaderNodeCombineColor")
    join.location = (x + 350, y)
    links.new(split.outputs[0], join.inputs[0])
    links.new(flip.outputs[0], join.inputs[1])
    links.new(split.outputs[2], join.inputs[2])
    bump = nodes.new("ShaderNodeNormalMap")
    bump.location = (x + 520, y)
    if uv_map:
        bump.uv_map = uv_map
    links.new(join.outputs[0], bump.inputs["Color"])
    return bump.outputs["Normal"]


# ------------------------------------------- the Xbox game's texture stages, in display space

def _vmath(tree, operation, a, b=None, c=None, x=0):
    n = tree.nodes.new("ShaderNodeVectorMath")
    n.operation, n.location = operation, (x, 0)
    for sock, v in zip(n.inputs, (a, b, c)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            sock.default_value = (v, v, v)
        else:
            tree.links.new(v, sock)
    return n.outputs["Vector"]


def _power(tree, color, exponent, x):
    n = tree.nodes.new("ShaderNodeGamma")
    n.location = (x, 0)
    n.inputs[1].default_value = exponent
    tree.links.new(color, n.inputs[0])
    return n.outputs[0]


def _above(tree, value, limit, low, high, x):
    """Per channel: high where value is above limit, else low."""
    n = tree.nodes.new("ShaderNodeMix")
    n.data_type, n.factor_mode, n.clamp_factor, n.location = "VECTOR", "NON_UNIFORM", True, (x + 200, 0)
    step = _vmath(tree, "MULTIPLY_ADD", value, 1e6, -1e6 * limit, x)
    tree.links.new(step, _sock(n.inputs, "Factor_Vector"))
    tree.links.new(low, _sock(n.inputs, "A_Vector"))
    tree.links.new(high, _sock(n.inputs, "B_Vector"))
    return _sock(n.outputs, "Result_Vector")


def _to_display(tree, c, _):
    curve = _vmath(tree, "MULTIPLY_ADD", _power(tree, c, 1 / 2.4, 200), 1.055, -0.055, 400)
    return _above(tree, c, 0.0031308, _vmath(tree, "MULTIPLY", c, 12.92, x=400), curve, 600)


def _to_linear(tree, c, _):
    curve = _power(tree, _vmath(tree, "MULTIPLY_ADD", c, 1 / 1.055, 0.055 / 1.055, 200), 2.4, 400)
    return _above(tree, c, 0.04045, _vmath(tree, "MULTIPLY", c, 1 / 12.92, x=400), curve, 600)


def _modulate2x(tree, a, b):
    return _vmath(tree, "MINIMUM", _vmath(tree, "MULTIPLY", _vmath(tree, "ADD", a, a, x=200), b, x=400), 1.0, x=600)


def _add(tree, a, b):
    return _vmath(tree, "MINIMUM", _vmath(tree, "ADD", a, b, x=200), 1.0, x=400)


_GROUPS = {
    "CS Linear to Display": (("Color",), _to_display),
    "CS Display to Linear": (("Color",), _to_linear),
    "CS Modulate 2x": (("A", "B"), _modulate2x),
    "CS Add": (("A", "B"), _add),
}


def _new_group(name, inputs, output, output_type):
    """(group, its input node, the socket of its output node)"""
    g = bpy.data.node_groups.new(name, "ShaderNodeTree")
    g["cs_group"] = name
    for i, kind in inputs:
        g.interface.new_socket(i, in_out="INPUT", socket_type=kind)
    g.interface.new_socket(output, in_out="OUTPUT", socket_type=output_type)
    start, end = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")
    end.location = (1100, 0)
    return g, start, end.inputs[0]


def _find_group(name):
    return next((g for g in bpy.data.node_groups if g.get("cs_group") == name), None)


def _use_group(tree, group, inputs, location):
    n = tree.nodes.new("ShaderNodeGroup")
    n.node_tree, n.location, n.label = group, location, group.name
    for sock, v in zip(n.inputs, inputs):
        if isinstance(v, (int, float)):
            sock.default_value = v
        elif isinstance(v, tuple):
            sock.default_value = v
        else:
            tree.links.new(v, sock)
    return n.outputs[0]


def _apply(tree, name, inputs, location):
    g = _find_group(name)
    if g is None:
        sockets, build = _GROUPS[name]
        g, start, end = _new_group(name, [(i, "NodeSocketVector") for i in sockets], "Color", "NodeSocketVector")
        args = [start.outputs[i] for i in range(len(sockets))]
        g.links.new(build(g, args[0], args[1] if len(args) > 1 else None), end)
    return _use_group(tree, g, inputs, location)


# The alpha of every ~da detail map falls off from mip to mip, which fades the detail out with
# distance. All 512 x 512 on the disc, all with these values (0 from mip 5 on).
DETAIL_MIP_ALPHA = (1.0, 1.0, 187 / 255, 102 / 255, 51 / 255, 0.0)
# Pixels a surface one unit away and one unit high fills: 1080 lines at a 50 degree field of view.
DETAIL_PIXELS = 1158.0


def _detail_fade(tree, units_per_texel, location):
    g = _find_group("CS Detail Fade")
    if g is None:
        g, start, end = _new_group("CS Detail Fade", [("Units per Texel", "NodeSocketFloat")], "Fade", "NodeSocketFloat")
        nodes, links = g.nodes, g.links

        def math(operation, a, b, x):
            n = nodes.new("ShaderNodeMath")
            n.operation, n.location = operation, (x, 0)
            for sock, v in zip(n.inputs, (a, b)):
                if isinstance(v, (int, float)):
                    sock.default_value = v
                else:
                    links.new(v, sock)
            return n.outputs[0]

        camera = nodes.new("ShaderNodeCameraData")
        camera.location = (0, -200)
        pixels = nodes.new("ShaderNodeValue")
        pixels.location, pixels.label, pixels.name = (0, -400), "Raise to see detail farther away", "CS Detail Pixels"
        pixels.outputs[0].default_value = DETAIL_PIXELS
        texels = math("DIVIDE", camera.outputs["View Distance"], math("MULTIPLY", start.outputs[0], pixels.outputs[0], 200), 400)
        mip = math("DIVIDE", math("LOGARITHM", math("MAXIMUM", texels, 1.0, 500), 2.0, 600), 8.0, 700)
        ramp = nodes.new("ShaderNodeValToRGB")
        ramp.location = (800, 0)
        stops = ramp.color_ramp.elements
        while len(stops) < len(DETAIL_MIP_ALPHA):
            stops.new(1.0)
        for i, v in enumerate(DETAIL_MIP_ALPHA):
            stops[i].position, stops[i].color = i / 8.0, (v, v, v, 1.0)
        links.new(mip, ramp.inputs[0])
        links.new(ramp.outputs[0], end)
    return _use_group(tree, g, (units_per_texel,), location)


def _display_layers(tree, spec, base_tex):
    """The colour the game's texture stages make of the base image, the layers and the lightmap, as
    a linear colour. Each stage works on display values and is cut off at 1, as on the Xbox."""
    nodes, links = tree.nodes, tree.links
    y = [-150]

    def texture(image, uv_map, label):
        t = _image_node(tree, image, uv_map, label, (-700, y[0]))
        y[0] -= 280
        return _apply(tree, "CS Linear to Display", (t.outputs["Color"],), (-400, y[0] + 280)), t.outputs["Alpha"]

    def mix(blend, factor, a, b, location):
        n = _mix_multiply(nodes, location)
        n.blend_type = blend
        for sock, v in ((_sock(n.inputs, "Factor_Float"), factor), (_sock(n.inputs, "A_Color"), a), (_sock(n.inputs, "B_Color"), b)):
            if isinstance(v, (int, float, tuple)):
                sock.default_value = v
            else:
                links.new(v, sock)
        return _sock(n.outputs, "Result_Color")

    tint = (*spec.color, 1.0) if spec.color != (1.0, 1.0, 1.0) else None
    if base_tex is None:
        color = nodes.new("ShaderNodeRGB")
        color.location = (-400, 100)
        color.outputs[0].default_value = (*spec.color, 1.0)
        color, tint = color.outputs[0], None
    else:
        color = _apply(tree, "CS Linear to Display", (base_tex.outputs["Color"],), (-100, 100))
    if tint:
        color = mix("MULTIPLY", 1.0, color, tint, (50, 100))
    if spec.detail is not None:
        near, far, uv_map, units_per_texel = spec.detail
        near_color, near_alpha = texture(near, uv_map, "detail where the base's alpha is 1")
        if far is not None:
            far_color, _a = texture(far, uv_map, "detail where the base's alpha is 0")
            near_color = mix("MIX", base_tex.outputs["Alpha"], far_color, near_color, (-200, -150))
        fade = nodes.new("ShaderNodeMath")
        fade.operation, fade.location = "MULTIPLY", (-200, -450)
        links.new(near_alpha, fade.inputs[0])
        links.new(_detail_fade(tree, units_per_texel, (-400, -500)), fade.inputs[1])
        color = mix("MIX", fade.outputs[0], color, near_color, (50, -100))

    def layer(color, operation, image, uv_map):
        c, alpha = texture(image, uv_map, operation.lower().replace("_", " "))
        at = (-150, y[0] + 280)
        if operation == "ALPHA":
            return mix("MIX", alpha, color, c, at)
        if operation == "MODULATE":
            return mix("MULTIPLY", 1.0, color, c, at)
        return _apply(tree, "CS Modulate 2x" if operation == "MODULATE2X" else "CS Add", (color, c), at)

    for operation, image, uv_map in spec.layers:
        if operation != "ADD_LAST":
            color = layer(color, operation, image, uv_map)
    if spec.lightmap is not None:
        light, _a = texture(spec.lightmap, spec.lightmap_uv, "lightmap")
        color = _apply(tree, "CS Modulate 2x", (color, light), (-150, y[0] + 280))
    if spec.object_tint:
        info = nodes.new("ShaderNodeObjectInfo")
        info.location = (-700, y[0])
        color = mix("MULTIPLY", 1.0, color, _apply(tree, "CS Linear to Display", (info.outputs["Color"],), (-400, y[0])),
                    (-150, y[0]))
        y[0] -= 280
    for operation, image, uv_map in spec.layers:
        if operation == "ADD_LAST":
            color = layer(color, operation, image, uv_map)
    return _apply(tree, "CS Display to Linear", (color,), (100, -250))


def build_reflection_material(name, normal_image, uv_map, environment, highlights, low, high):
    """An environment reflected in a normal map and laid over what is behind the surface, whatever
    the lights. Opacity: low + (high - low) * (1 - facing) ^ 4, plus the reflected highlights.
    environment, highlights: equirectangular images in world space, or None. The normal map is
    Direct3D's (green points down the image)."""
    mat = bpy.data.materials.new(name)
    mat.use_backface_culling = True
    tree = mat.node_tree
    nodes, links = tree.nodes, tree.links
    nodes.clear()

    def math(operation, a, b, location, clamp=False):
        n = nodes.new("ShaderNodeMath")
        n.operation, n.use_clamp, n.location = operation, clamp, location
        for sock, v in zip(n.inputs, (a, b)):
            if isinstance(v, (int, float)):
                sock.default_value = v
            else:
                links.new(v, sock)
        return n.outputs[0]

    geometry = nodes.new("ShaderNodeNewGeometry")
    geometry.location = (-900, -250)
    normal = geometry.outputs["Normal"]
    if normal_image is not None:
        normal_image.colorspace_settings.name = "Non-Color"
        uvn = nodes.new("ShaderNodeUVMap")
        uvn.uv_map, uvn.location = uv_map, (-1900, 100)
        waves = nodes.new("ShaderNodeTexImage")
        waves.name = waves.label = "CS Normal Map"
        waves.image, waves.location = normal_image, (-1700, 100)
        links.new(uvn.outputs[0], waves.inputs["Vector"])
        normal = _d3d_normal(tree, waves.outputs["Color"], uv_map, (-1400, 100))
    # Incoming points at the viewer: the reflected ray is its reverse, mirrored
    away = nodes.new("ShaderNodeVectorMath")
    away.operation, away.location = "SCALE", (-680, -100)
    _sock(away.inputs, "Scale").default_value = -1.0
    links.new(geometry.outputs["Incoming"], away.inputs[0])
    ray = nodes.new("ShaderNodeVectorMath")
    ray.operation, ray.location = "REFLECT", (-500, 50)
    links.new(away.outputs["Vector"], ray.inputs[0])
    links.new(normal, ray.inputs[1])

    def reflected(image, label, location):
        t = nodes.new("ShaderNodeTexEnvironment")
        t.name = t.label = label
        t.image, t.location = image, location
        links.new(ray.outputs["Vector"], t.inputs["Vector"])
        return t.outputs["Color"]

    emission = nodes.new("ShaderNodeEmission")
    emission.location = (150, 100)
    if environment is not None:
        links.new(reflected(environment, "CS Environment", (-280, 200)), emission.inputs["Color"])
    else:
        emission.inputs["Color"].default_value = (1.0, 0.0, 1.0, 1.0)  # a missing texture, as elsewhere
    facing = nodes.new("ShaderNodeVectorMath")
    facing.operation, facing.location = "DOT_PRODUCT", (-680, -300)
    links.new(geometry.outputs["Incoming"], facing.inputs[0])
    links.new(normal, facing.inputs[1])
    grazing = math("SUBTRACT", 1.0, facing.outputs["Value"], (-500, -300), clamp=True)
    opacity = math("MULTIPLY", math("POWER", grazing, 4.0, (-340, -300)), high - low, (-180, -300))
    opacity = math("ADD", opacity, low, (-20, -300), clamp=True)
    if highlights is not None:
        opacity = math("ADD", opacity, reflected(highlights, "CS Highlights", (-280, -50)), (150, -200), clamp=True)
    clear = nodes.new("ShaderNodeBsdfTransparent")
    clear.location = (150, 200)
    mix = nodes.new("ShaderNodeMixShader")
    mix.location = (350, 100)
    links.new(opacity, mix.inputs[0])
    links.new(clear.outputs[0], mix.inputs[1])
    links.new(emission.outputs[0], mix.inputs[2])
    out = nodes.new("ShaderNodeOutputMaterial")
    out.location = (550, 100)
    links.new(mix.outputs[0], out.inputs["Surface"])
    mat.surface_render_method = "BLENDED"
    if environment is not None:
        # Solid view can't reflect, and without an active texture it shows the first image node, the
        # normal map: give it a swatch of the sky's mean colour
        px = np.empty(len(environment.pixels), dtype=np.float32)
        environment.pixels.foreach_get(px)
        sky = px.reshape(-1, 4)[len(px) // 8:, :3].mean(axis=0)  # the upper half
        mat.diffuse_color = (*(sky ** 2.2).tolist(), 1.0)
        rgba = np.full((4, 4, 4), 255, dtype=np.uint8)
        rgba[..., :3] = np.rint(sky * 255)
        swatch = nodes.new("ShaderNodeTexImage")
        swatch.name = swatch.label = "CS Solid View Colour"
        swatch.image, swatch.location = make_image(f"{name} solid view", rgba, False), (-280, -600)
        nodes.active = swatch
    return mat


def _sock(sockets, identifier):
    for s in sockets:
        if s.identifier == identifier:
            return s
    raise KeyError(identifier)


def _mix_multiply(nodes, location):
    mul = nodes.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    _sock(mul.inputs, "Factor_Float").default_value = 1.0
    mul.location = location
    return mul


def _scroll_mapping(tree, scroll):
    nodes, links = tree.nodes, tree.links
    uv = nodes.new("ShaderNodeTexCoord")
    uv.location = (-1000, 300)
    mapping = nodes.new("ShaderNodeMapping")
    mapping.location = (-700, 300)
    links.new(uv.outputs["UV"], mapping.inputs["Vector"])
    # Drive the offset with the frame: offset = scroll * frame / fps.
    for axis, rate in enumerate(scroll[:2]):
        if not rate:
            continue
        fc = mapping.inputs["Location"].driver_add("default_value", axis)
        fc.driver.expression = f"{rate} * frame / {bpy.context.scene.render.fps}"
    return mapping


# --------------------------------------------------------------------------- meshes

def build_mesh(name, positions, loop_verts, poly_sizes, poly_mats=None, uv_layers=None,
               color_layers=None, loop_normals=None, materials=None):
    """positions (V,3); loop_verts (L,); poly_sizes (P,); uv_layers {name: (L,2)};
    color_layers {name: (L,4)}; loop_normals (L,3) or None."""
    me = bpy.data.meshes.new(name)
    positions = np.asarray(positions, dtype=np.float32).reshape(-1, 3)
    loop_verts = np.asarray(loop_verts, dtype=np.int32)
    poly_sizes = np.asarray(poly_sizes, dtype=np.int32)
    me.vertices.add(len(positions))
    me.vertices.foreach_set("co", positions.ravel())
    me.loops.add(len(loop_verts))
    me.loops.foreach_set("vertex_index", loop_verts)
    me.polygons.add(len(poly_sizes))
    starts = np.zeros(len(poly_sizes), dtype=np.int32)
    if len(poly_sizes):
        starts[1:] = np.cumsum(poly_sizes)[:-1]
    me.polygons.foreach_set("loop_start", starts)
    if poly_mats is not None and len(poly_sizes):
        me.polygons.foreach_set("material_index", np.asarray(poly_mats, dtype=np.int32))
    for mat in materials or []:
        me.materials.append(mat)
    for uv_name, uvs in (uv_layers or {}).items():
        layer = me.uv_layers.new(name=uv_name)
        layer.data.foreach_set("uv", np.asarray(uvs, dtype=np.float32).ravel())
    for c_name, cols in (color_layers or {}).items():
        attr = me.color_attributes.new(c_name, "BYTE_COLOR", "CORNER")
        attr.data.foreach_set("color", np.asarray(cols, dtype=np.float32).ravel())
    me.update(calc_edges=True)
    if loop_normals is not None and len(loop_verts):
        ln = np.asarray(loop_normals, dtype=np.float32).reshape(-1, 3)
        lens = np.linalg.norm(ln, axis=1)
        ok = lens > 1e-8
        ln[ok] /= lens[ok][:, None]
        try:
            me.normals_split_custom_set(ln.tolist())
        except Exception as exc:
            print(f"[CrimsonSkies] {name}: custom normals skipped ({exc})")
    else:
        me.shade_smooth() if hasattr(me, "shade_smooth") else None
    return me


# --------------------------------------------------------------------------- animation

def make_action(name: str, obj, frames, locations=None, quaternions=None, scales=None,
                rotation_mode="QUATERNION", assign=True, euler=None):
    """Keys obj's transform channels with linear interpolation. Arrays are per frame."""
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    slot = act.slots.new(id_type="OBJECT", name=obj.name)
    layer = act.layers.new("Layer")
    strip = layer.strips.new(type="KEYFRAME")
    bag = strip.channelbag(slot, ensure=True)
    frames = np.asarray(frames, dtype=np.float32)

    def key(path, values, group):
        values = np.asarray(values, dtype=np.float32)
        for i in range(values.shape[1]):
            fc = bag.fcurves.new(path, index=i)
            try:
                fc.group = bag.groups.get(group) or bag.groups.new(group)
            except Exception:
                pass
            fc.keyframe_points.add(len(frames))
            co = np.empty(len(frames) * 2, dtype=np.float32)
            co[0::2] = frames
            co[1::2] = values[:, i]
            fc.keyframe_points.foreach_set("co", co)
            fc.keyframe_points.foreach_set("interpolation", [1] * len(frames))  # LINEAR
            fc.update()

    if locations is not None:
        key("location", locations, "Location")
    if quaternions is not None:
        q = np.asarray(quaternions, dtype=np.float64)
        # keep consecutive quaternions in one hemisphere so linear keys do not flip
        for i in range(1, len(q)):
            if np.dot(q[i], q[i - 1]) < 0.0:
                q[i] = -q[i]
        key("rotation_quaternion", q, "Rotation")
    if euler is not None:
        key("rotation_euler", euler, "Rotation")
    if scales is not None:
        key("scale", scales, "Scale")
    if assign:
        attach_action(obj, act, slot, rotation_mode)
    return act, slot


def attach_action(obj, act, slot, rotation_mode="QUATERNION"):
    """Active action if free, otherwise a muted NLA strip so every action stays reachable."""
    if rotation_mode:
        obj.rotation_mode = rotation_mode
    ad = obj.animation_data or obj.animation_data_create()
    if ad.action is None:
        ad.action = act
        try:
            ad.action_slot = slot
        except Exception:
            pass
    else:
        track = ad.nla_tracks.new()
        track.name = act.name
        start = int(act.frame_range[0])
        st = track.strips.new(act.name, start, act)
        try:
            st.action_slot = slot
        except Exception:
            pass
        track.mute = True


def set_scene_range(frame_end: int, fps: int = 30):
    sc = bpy.context.scene
    sc.render.fps = fps
    sc.frame_start = 1
    sc.frame_end = max(sc.frame_end, int(frame_end))
