"""Checks what the importers build against the game files, headless. Each case is independent, so
they can run at the same time:

    blender -b --factory-startup --python-exit-code 1 --python tests/scene_test.py -- <case> ...

    xbox_world     every level's world section reads to its end, with the declared chunk count
    xbox_props     scatter props stand where the file puts them, on the terrain
    xbox_blend     blended, additive and opaque Xbox materials
    xbox_layers    layered and lightmapped materials render as the game's texture stages compute them
                   (one level: xbox_layers:CH_Boss)
    xbox_lightmap  levels show their baked light without lamps, on every mesh that asks for it
    xbox_normals   normal maps bend the light as the tangent frames in the file do
    xbox_anims     .anm keys play at the game's 15 frames a second, and are smooth between keys
    xbox_cin       every cinematic on the disc reads to its end
    xbox_cinematics  a level's scenes: cameras, units, cuts and visibility as the files say, and the level as it
                   is without them at any other time (one level: xbox_cinematics:SH_Seaplane)
    xbox_water     water renders as the game's water shader computes it from the file
    pc_billboards  facade cards face the scene camera, and follow it when it is swapped
    pc_sky         the sky follows the scene camera, and nothing in the level reaches it
    pc_normals     meshes that mix polygons with and without normals keep the stored ones

Renders go to CS_TEST_OUT (default: E:\\tests\\CrimsonSkies_Importer_20261221).
"""

import os
import struct
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from blender_test import PC, XBOX_ISO, frame_and_render  # noqa: E402
from crimson_skies_importer import billboards, pc_import, xbox_import  # noqa: E402
from crimson_skies_importer.formats import pc_gamez, xbox_anim, xbox_cin, xbox_model, xbox_package, xbox_texture, xbox_world  # noqa: E402

OUT = os.environ.get("CS_TEST_OUT", r"E:\tests\CrimsonSkies_Importer_20261221")
SCATTER_TOTAL = 11363  # props in the 14 levels that have any
failures = []


def check(cond, what):
    print(("[ok]   " if cond else "[FAIL] ") + what)
    if not cond:
        failures.append(what)


def fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def quiet(*_):
    pass


def import_xbox(entry, **kw):
    lines = []
    xbox_import.import_path(XBOX_ISO, xbox_import.XboxOptions(entry=entry, animations=False, **kw), lines.append)
    return lines


def test_xbox_world():
    src = xbox_package.Source(XBOX_ISO)
    total = levels = 0
    for name in src.package_names():
        if ".zip/" in name:
            continue
        pkg = src.package(name)
        if not pkg.is_level:
            continue
        levels += 1
        declared = struct.unpack_from("<I", pkg.data, 12)[0]
        try:
            w = xbox_world.read(pkg)
        except Exception as exc:
            check(False, f"{name}: {exc}")
            continue
        total += len(w.placements)
        models = {e.name.lower() for e in pkg.of_type(1)}
        lost = [p for p in w.props if f"{p.lower()}.x" not in models]
        cubes = {e.name.lower() for e in pkg.of_type(3)}
        wet = {i for i, (n, _m) in enumerate(w.chunks) if n == "Water"}
        check(set(w.water) == wet and all(r.environment.lower() in cubes for r in w.water.values()),
              f"{name}: each of {len(wet)} water chunks has its record, and that its cube map")
        check(len(w.chunks) == declared and not lost,
              f"{name}: {len(w.chunks)}/{declared} chunks, {len(w.placements)} props, {len(w.paths)} paths")
        if name.lower() == "mp_ch1.bin":
            bare = [m for _n, m in w.chunks if not m.textures]
            check(declared == 269 and len(bare) == 1, "mp_CH1: all 269 chunks, the untextured one included")
    check(levels == 26 and total == SCATTER_TOTAL, f"{levels} levels, {total} props")
    # a cut-off file is an error, not a silently shorter level
    pkg = src.package("SH_Tutorial.bin")
    pkg.data = pkg.data[:-1000]
    try:
        xbox_world.read(pkg)
        check(False, "a truncated world section is rejected")
    except ValueError:
        check(True, "a truncated world section is rejected")


def test_xbox_props():
    for level in ("SH_Tutorial", "AX_Boss"):
        fresh()
        report = import_xbox(f"{level}.bin")
        col = bpy.data.collections[f"{level}_props"]
        w = xbox_world.read(xbox_package.Source(XBOX_ISO).package(f"{level}.bin"))
        objs = list(col.objects)
        check(len(objs) == len(w.placements), f"{level}: {len(objs)} prop objects for {len(w.placements)} placements")
        check(len({o.data for o in objs}) == len({i for i, *_ in w.placements}), f"{level}: placements share meshes")
        bpy.context.view_layer.update()
        # the stored position is Y up: (x, y, z) stands at (x, z, y)
        off = max((o.matrix_world.translation - Vector((p[0], p[2], p[1]))).length
                  for o, (i, p, _l) in zip(objs, w.placements) if "rock_F" not in o.name)
        check(off < 0.01, f"{level}: props are where the file puts them (off by {off:.4f})")
        verts, tris = [], []
        for o in bpy.data.collections[f"{level}_Terrain"].objects:
            base = len(verts)
            verts += [o.matrix_world @ v.co for v in o.data.vertices]
            tris += [[base + v for v in p.vertices] for p in o.data.polygons]
        tree = BVHTree.FromPolygons(verts, tris)
        gaps = []
        for o in objs:
            at = o.matrix_world.translation
            hit = tree.find_nearest(at)
            gaps.append(hit[3] if hit[0] is not None else 1e9)
        near = float(np.mean(np.array(gaps) < 1.0))
        check(np.median(gaps) < 0.2 and near > 0.75,
              f"{level}: median distance to the terrain {np.median(gaps):.3f}, {near:.0%} within 1 unit")
        tints = {round(o.color[0], 3) for o in objs}
        check(len(tints) > 10 and all(0 < t <= 2 for t in tints), f"{level}: {len(tints)} light levels")
        print("   ", report[-1])
        frame_and_render(os.path.join(OUT, f"props_{level}.png"), objs, elevation=30, azimuth=-60)


def _materials(mode):
    return [m for m in bpy.data.materials if m.get("cs_blend", "") == mode]


def _surface(mat):
    return next(n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"].links[0].from_node


def test_xbox_blend():
    fresh()
    import_xbox("PF_Bandito.bin")
    glass = [m for m in _materials("BLEND") if m.name.lower().startswith("glass_canopy")]
    check(glass and all(m.surface_render_method == "BLENDED" and _surface(m).inputs["Alpha"].is_linked for m in glass),
          f"canopy glass is blended ({[m.name for m in glass]})")
    skin = [m for m in _materials("") if m.name.lower().startswith("banditopf")]
    check(skin and not any(_surface(m).inputs["Alpha"].is_linked for m in skin),
          f"the skin is opaque ({[m.name for m in skin]})")
    frame_and_render(os.path.join(OUT, "blend_bandito.png"), None, elevation=30, azimuth=-50, engine="BLENDER_EEVEE")
    fresh()
    import_xbox("CH_Boss.bin:chz_bld_Blade.x")
    neon = _materials("ADD")
    check(neon and all(_surface(m).type == "ADD_SHADER" and m.surface_render_method == "BLENDED" for m in neon),
          f"neon signs are additive ({[m.name for m in neon]})")
    fresh()
    import_xbox("SH_Tutorial.bin:sh_island_md_a.x")
    detail = [m for m in bpy.data.materials if m.name.lower().startswith("sh_valcano")]
    check(detail and not any(m.get("cs_blend") for m in detail), "a detail mix in the alpha is not transparency")


def _water_shader(pkg, mesh, tri, water, eye, points):
    """What water.pso draws at world points of a water chunk's triangle, in the file's own space
    (Direct3D's: Y up): (linear colour, opacity)."""
    def unit(v):
        return v / np.linalg.norm(v, axis=-1, keepdims=True)

    p, uv = mesh.positions[tri].astype(float), mesh.uvs[tri, 0].astype(float)
    to_uv = np.linalg.solve((p[1:] - p[0])[:, [0, 2]], uv[1:] - uv[0])
    st = uv[0] + (points - p[0])[:, [0, 2]] @ to_uv
    img = xbox_texture.parse(pkg.find(water.frames[0], 2).data()).rgba.astype(float)
    h, w = img.shape[:2]
    x, y = st[:, 0] * w - 0.5, st[:, 1] * h - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    t = sum(img[(y0 + j) % h, (x0 + i) % w, :3] * (fx if i else 1 - fx) * (fy if j else 1 - fy)
            for i in (0, 1) for j in (0, 1)) / 255.0 * 2.0 - 1.0
    # the tangent frame every water chunk stores: along u, along v (down the image), up
    n = unit(t @ np.array([[1.0, 0, 0], [0, 0, -1.0], [0, 1.0, 0]]))
    e = unit(eye - points)
    facing = np.sum(n * e, axis=1)
    cube = xbox_texture.parse_cube(pkg.find(water.environment, 3).data())
    env = xbox_texture.sample_cube(cube, 2 * facing[:, None] * n - e) / 255.0
    rgb = np.clip(env[:, :3] + np.array(water.specular[:3]) * env[:, 3:], 0, 1)
    grazing = np.clip(1 - facing, 0, 1) ** 4
    opacity = grazing * (water.max_reflection - water.min_reflection) + water.min_reflection + env[:, 3]
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4), np.clip(opacity, 0, 1)


def _render_linear(path, cam, res):
    sc = bpy.context.scene
    sc.camera = cam
    sc.render.film_transparent = True  # nothing behind the water: colour x opacity
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 1
    sc.cycles.use_denoising = False
    sc.cycles.pixel_filter_type = "BOX"
    sc.cycles.filter_width = 0.01  # the pixel's centre
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.image_settings.file_format = "OPEN_EXR"
    sc.render.image_settings.color_depth = "32"
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path)
    px = np.empty(res[0] * res[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    return px.reshape(res[1], res[0], 4)[..., :3]


def test_xbox_water():
    for level in ("SH_Tutorial", "CH_Boss"):
        fresh()
        import_xbox(f"{level}.bin")
        pkg = xbox_package.Source(XBOX_ISO).package(f"{level}.bin")
        w = xbox_world.read(pkg)
        col = bpy.data.collections[f"{level}_Water"]
        objs = list(col.objects)
        mats = {m for o in objs for m in o.data.materials}
        check(len(objs) == len(w.water) and all(m.get("cs_environment") for m in mats),
              f"{level}: {len(objs)} water chunks, {[m.name for m in mats]}")
        waves = [n for m in mats for n in m.node_tree.nodes if n.name == "CS Normal Map"]
        check(waves and all(n.image.colorspace_settings.name == "Non-Color" and
                            {k.to_node.type for k in n.outputs["Color"].links} == {"SEPARATE_COLOR"} for n in waves),
              f"{level}: the wave texture is a normal map, not a colour")
        shown = [m.node_tree.nodes.active for m in mats]
        check(all(n.type == "TEX_IMAGE" and n not in waves for n in shown),
              f"{level}: Solid view shows {[n.name for n in shown]}")
        for o in bpy.data.objects:
            if o.name not in col.objects:
                o.hide_render = True
        # from low above the middle of the largest triangle, towards each side
        def area(at):
            a, b, c = w.chunks[at[0]][1].positions[w.chunks[at[0]][1].indices[at[1]]]
            return float(np.linalg.norm(np.cross(b - a, c - a)))

        record, face = max(((i, t) for i in w.water for t in range(len(w.chunks[i][1].indices))), key=area)
        mesh, water = w.chunks[record][1], w.water[record]
        tri = mesh.indices[face]
        corners = mesh.positions[tri].astype(float)
        mid = corners.mean(axis=0)
        keep = objs[sorted(w.water).index(record)]
        for o in objs:
            o.hide_render = o is not keep
        res = (96, 64)
        cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
        bpy.context.scene.collection.objects.link(cam)
        cam.data.angle, cam.data.clip_start = np.radians(50), 0.01
        for yaw in (0, 90, 180, 270):
            cam.location = (mid[0], mid[2], mid[1] + 6.0)
            cam.rotation_euler = (np.radians(66), 0, np.radians(yaw))
            bpy.context.view_layer.update()
            got = _render_linear(os.path.join(OUT, "water.exr"), cam, res)
            half = np.tan(cam.data.angle / 2)
            px = (np.arange(res[0]) + 0.5) / res[0] * 2 - 1
            py = ((np.arange(res[1]) + 0.5) / res[1] * 2 - 1) * res[1] / res[0]
            gx, gy = np.meshgrid(px * half, py * half)
            d = np.stack([gx, gy, -np.ones_like(gx)], -1).reshape(-1, 3) @ np.asarray(cam.matrix_world.to_3x3()).T
            eye = np.asarray(cam.matrix_world.translation)
            hit = eye + d * ((mid[1] - eye[2]) / d[:, 2])[:, None]
            side = np.linalg.solve((corners[1:] - corners[0])[:, [0, 2]].T, (hit[:, :2] - corners[0, [0, 2]]).T)
            ok = (d[:, 2] < 0) & (side > 0).all(axis=0) & (side.sum(axis=0) < 1)
            rgb, opacity = _water_shader(pkg, mesh, tri, water, eye[[0, 2, 1]], hit[ok][:, [0, 2, 1]])
            want = rgb * opacity[:, None]
            err = np.abs(got.reshape(-1, 3)[ok] - want)
            check(ok.mean() > 0.9 and np.percentile(err, 95) < 0.02 and want.std() > 4 * np.sqrt((err ** 2).mean()),
                  f"{level}, facing {yaw}: as the game's shader (95% within {np.percentile(err, 95):.4f}, "
                  f"mean {want.mean():.3f}, spread {want.std():.3f})")
        os.remove(os.path.join(OUT, "water.exr"))


def _camera():
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    bpy.context.scene.collection.objects.link(cam)
    cam.data.angle, cam.data.clip_start, cam.data.clip_end = np.radians(40), 0.001, 1e6
    return cam


def _look_at_triangle(cam, corners, distance, res):
    """Aims cam square at a triangle (Blender space) from its front; returns the barycentric
    coordinates of every pixel's centre and which pixels are inside."""
    a, b, c = corners
    n = np.cross(b - a, c - a)
    n /= np.linalg.norm(n)
    mid = corners.mean(axis=0)
    cam.location = (mid + n * distance).tolist()
    cam.rotation_euler = Vector((-n).tolist()).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    half = np.tan(cam.data.angle / 2)
    px = (np.arange(res[0]) + 0.5) / res[0] * 2 - 1
    py = ((np.arange(res[1]) + 0.5) / res[1] * 2 - 1) * res[1] / res[0]
    gx, gy = np.meshgrid(px * half, py * half)
    d = np.stack([gx, gy, -np.ones_like(gx)], -1).reshape(-1, 3) @ np.asarray(cam.matrix_world.to_3x3()).T
    eye = np.asarray(cam.matrix_world.translation)
    hit = eye + d * (((mid - eye) @ n) / (d @ n))[:, None]
    side = np.linalg.lstsq(np.stack([b - a, c - a], 1), (hit - a).T, rcond=None)[0].T
    bary = np.column_stack([1 - side.sum(axis=1), side])
    return bary, (bary > 0.01).all(axis=1), np.linalg.norm(hit - eye, axis=1)


def _corners(mesh, face):
    """A triangle of the file, in the importer's axes and order."""
    tri = mesh.indices[face][::-1]
    return tri, mesh.positions[tri].astype(float)[:, [0, 2, 1]]


def _largest_faces(mesh, count=1):
    p = mesh.positions[mesh.indices].astype(float)
    area = np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    return np.argsort(-area)[:count]


def _show_colour(mat):
    """Emits a lit material's base colour, to compare the colour alone."""
    for n in [n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"]:
        links = n.inputs["Base Color"].links
        e = mat.node_tree.nodes.new("ShaderNodeEmission")
        if links:
            mat.node_tree.links.new(links[0].from_socket, e.inputs[0])
        else:
            e.inputs[0].default_value = n.inputs["Base Color"].default_value
        mat.node_tree.links.new(e.outputs[0], _output(mat))


def _output(mat):
    return next(n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"]


def _stage(op, cur, tex):
    """A Direct3D texture stage: 0 modulate, 1 modulate 2x, 2 add, 3 blend by the texture's alpha."""
    a = tex[:, 3:]
    return np.clip({0: cur * tex[:, :3], 1: 2 * cur * tex[:, :3], 2: cur + tex[:, :3],
                    3: tex[:, :3] * a + cur * (1 - a)}[op], 0, 1)


def _game_colour(mesh, texel, pixels_per_unit, distance, units_per_texel):
    """What shaders.db and the pixel shaders draw, as display values. texel(slot, uv set): RGBA."""
    c = mesh.diffuse
    diffuse = np.array([c >> 16 & 255, c >> 8 & 255, c & 255]) / 255.0
    state, ops, has = mesh.render_state, mesh.color_ops, mesh.textures
    if state == 70:  # the normal map is in slot 0
        return _stage(3, texel(1, 1)[:, :3] * diffuse, texel(2, 2))
    base = texel(0, 0) if 0 in has else np.ones((len(distance), 4))
    cur = base[:, :3] * diffuse
    if state == 49:
        near, far = texel(1, 1), texel(2, 1)
        mip = np.maximum(np.log2(distance / units_per_texel / pixels_per_unit), 0)
        fade = np.interp(mip, range(6), np.array([255, 255, 187, 102, 51, 0]) / 255.0)[:, None]
        detail = near[:, :3] * base[:, 3:] + far[:, :3] * (1 - base[:, 3:])
        cur = detail * fade + cur * (1 - fade)
    if state in (34, 35, 37, 40, 41, 42) and 1 in has:
        cur = _stage(ops[0], cur, texel(1, 1))
    if state in (41, 42) and 2 in has:
        cur = _stage(ops[1], cur, texel(2, 2))
    if state == 43:
        cur = _stage(0, cur, texel(1, 1))
    if state == 51:
        cur = _stage(3, cur, texel(1, 1))
    if state in (32, 33, 35, 37, 40, 41, 49):
        cur = _stage(1, cur, texel("lightmap", 3))
    if state in (40, 43) and 2 in has:
        cur = _stage(2, cur, texel(2, 2))
    return cur


LAYER_CASES = {"SH_Tutorial": (32, 34, 35, 40, 41, 49, 51), "CH_Boss": (35, 37, 40, 42, 51), "CH_Warehouse": (43, 40),
               "AX_Boss": (49, 34), "LC_Gauntlet": (41,), "LC_Scouting2": (70, 41)}


def test_xbox_layers(levels=None):
    res, seen = (64, 48), set()
    for level, states in LAYER_CASES.items() if levels is None else [(k, LAYER_CASES[k]) for k in levels]:
        fresh()
        pkg = xbox_package.Source(XBOX_ISO).package(f"{level}.bin")
        ctx = xbox_import.Context(xbox_import.XboxOptions())
        ctx.add_package(pkg)
        textures = pkg.textures()
        atlas = next(e for k, e in textures.items() if k.endswith("$lmap.tga"))
        ctx.lightmap = ctx.image(atlas.name)
        meshes = [m for n, m in xbox_world.read(pkg).chunks if n != "Water"]
        for e in pkg.of_type(1):
            meshes += [m for _n, m in xbox_model.read(e.data(), e.name).all_meshes()]
        cam, decoded = _camera(), {}

        def image_of(mesh, slot):
            name = atlas.name if slot == "lightmap" else mesh.textures[slot]
            if name not in decoded:
                decoded[name] = xbox_texture.parse(textures[name.lower()].data()).rgba.astype(float) / 255.0
            return decoded[name]

        for state in states:
            errors, wanted, count, ops = [], [], 0, set()
            for mesh in meshes:
                kind = (state, mesh.color_ops, tuple(sorted(mesh.textures.items())))
                if mesh.render_state != state or kind in seen or mesh.color_ops in ops or not len(mesh.indices) \
                        or any(n.lower() not in textures for n in mesh.textures.values()):
                    continue
                if state in (41, 42, 43, 49, 70) and not {1, 2} <= set(mesh.textures):
                    continue
                # the roundest of the large triangles, alone: nothing stands in front of it
                faces = _largest_faces(mesh, 12)
                edges = mesh.positions[mesh.indices[faces]].astype(float)
                longest = np.linalg.norm(edges - np.roll(edges, 1, axis=1), axis=2).max(axis=1)
                area = np.linalg.norm(np.cross(edges[:, 1] - edges[:, 0], edges[:, 2] - edges[:, 0]), axis=1)
                face = int(np.argmax(area / longest ** 2))
                if area[face] < 0.3 * longest[face] ** 2:
                    continue
                mesh.indices = mesh.indices[[faces[face]]]
                seen.add(kind)
                me = xbox_import.build_mesh_data("t", [mesh], ctx, True)
                obj = bpy.data.objects.new("t", me)
                bpy.context.scene.collection.objects.link(obj)
                mat = me.materials[0]
                for n in mat.node_tree.nodes:
                    if n.type == "TEX_IMAGE":
                        n.interpolation = "Closest"
                _show_colour(mat)
                tri, corners = _corners(mesh, 0)
                size = max(np.linalg.norm(corners - corners.mean(axis=0), axis=1))
                scale = next((n.inputs[0].default_value for n in mat.node_tree.nodes
                              if n.type == "GROUP" and n.node_tree.get("cs_group") == "CS Detail Fade"), 1.0)
                # detail has to be seen from close by, halfway through its fade and from beyond it
                near = size * 1.5
                for k in set(mesh.textures) - {4} | {"lightmap"}:
                    # no closer than it takes for a pixel to be at most a texel: texel edges stay rare
                    uv = mesh.uvs[tri, 3 if k == "lightmap" else 1 if state == 49 and k else k] * image_of(mesh, k).shape[1::-1]
                    a, b = uv[1] - uv[0], uv[2] - uv[0]
                    texels = np.sqrt(abs(a[0] * b[1] - a[1] * b[0]) / (2 * area[face] / 2))
                    near = min(near, res[0] / max(texels, 1e-9) / (2 * np.tan(cam.data.angle / 2)))
                for distance in ((scale * 1158, scale * 1158 * 6, scale * 1158 * 40) if state == 49 else (near,)):
                    bary, inside, far = _look_at_triangle(cam, corners, distance, res)
                    if inside.sum() < 40:
                        continue

                    def texel(slot, uv_set):
                        img = image_of(mesh, slot)
                        uv = bary[inside] @ mesh.uvs[tri, uv_set].astype(float)
                        return img[np.floor(uv[:, 1] * img.shape[0]).astype(int) % img.shape[0],
                                   np.floor(uv[:, 0] * img.shape[1]).astype(int) % img.shape[1]]

                    want = _game_colour(mesh, texel, 1158.0, far[inside], scale)
                    got = _render_linear(os.path.join(OUT, f"layers_{level}.exr"), cam, res).reshape(-1, 3)[inside]
                    got = np.where(got <= 0.0031308, got * 12.92, 1.055 * np.maximum(got, 1e-9) ** (1 / 2.4) - 0.055)
                    errors.append(np.abs(got - want).max(axis=1))
                    wanted.append(want)
                    ops.add(mesh.color_ops)
                    count += 1
                bpy.data.objects.remove(obj)
                if len(ops) >= 3:
                    break
            e = np.concatenate(errors) if errors else np.ones(1)
            mean, spread = (np.concatenate(wanted).mean(), np.concatenate(wanted).std()) if wanted else (0, 0)
            # pixels at the edge of a texel can fall either way
            check(count and np.percentile(e, 90) < 0.01 and mean > 0.02 and spread > 0.01,
                  f"{level}: state {state}, ops {sorted(ops)}: {count} views as the game's stages (90% within "
                  f"{np.percentile(e, 90):.4f}, median {np.median(e):.4f}; mean {mean:.2f}, spread {spread:.2f})")
        if os.path.exists(os.path.join(OUT, f"layers_{level}.exr")):
            os.remove(os.path.join(OUT, f"layers_{level}.exr"))


def test_xbox_lightmap():
    lightmapped = {32, 33, 35, 37, 40, 41, 49}
    for level in ("SH_Boss", "AX_Boss"):
        fresh()
        import_xbox(f"{level}.bin")
        atlas = [i for i in bpy.data.images if i.name.lower().endswith("$lmap.tga")]
        used = {m for o in bpy.data.objects if o.type == "MESH" and "|" not in o.name for m in o.data.materials
                if m and m["cs_render_state"] in lightmapped}
        lit = [m.name for m in used if not any(n.type == "TEX_IMAGE" and n.image in atlas for n in m.node_tree.nodes)
               or any(n.type == "BSDF_PRINCIPLED" for n in m.node_tree.nodes)]
        check(len(atlas) == 1 and len(used) > 10 and not lit, f"{level}: {len(used)} materials in baked light only {lit[:4]}")
        masks = [m for m in used if m["cs_render_state"] == 49]
        check(masks and all(n.image.alpha_mode == "CHANNEL_PACKED" for m in masks for n in m.node_tree.nodes
                            if n.name == "CS Base Texture"), f"{level}: the detail mix in the alpha doesn't blacken the colour")
        fresh()
        import_xbox(f"{level}.bin", lightmaps=False)
        kinds = {_surface(m).type for m in bpy.data.materials if m.get("cs_render_state") in lightmapped}
        check(kinds == {"BSDF_PRINCIPLED"}, f"{level}: without lightmaps, materials take the scene's light {kinds}")


def test_xbox_normals():
    """The world normal Blender makes of a ~n map, against the game's: the map in the file's tangent frame."""
    def unit(v):
        return v / np.linalg.norm(v, axis=-1, keepdims=True)

    fresh()
    res, angles, flat, unflipped = (64, 48), [], [], []
    for plane in ("PF_Bandito", "PF_Devastator_Upgrade", "PF_Piranha"):
        src = xbox_package.Source(XBOX_ISO)
        found = src.resolve(f"{plane}.bin") or src.resolve(f"{plane}*.bin")
        pkg = src.package(found[0])
        ctx = xbox_import.Context(xbox_import.XboxOptions())
        ctx.add_package(pkg)
        meshes = [m for e in pkg.of_type(1) for _n, m in xbox_model.read(e.data(), e.name).all_meshes()
                  if m.tangents is not None and any("~n" in t.lower() for t in m.textures.values())]
        cam = _camera()
        for mesh in sorted(meshes, key=lambda m: -len(m.indices))[:2]:
            me = xbox_import.build_mesh_data("n", [mesh], ctx, False)
            obj = bpy.data.objects.new("n", me)
            bpy.context.scene.collection.objects.link(obj)
            tree = me.materials[0].node_tree
            bump = next(n for n in tree.nodes if n.type == "NORMAL_MAP")
            for n in tree.nodes:
                if n.type == "TEX_IMAGE":
                    n.interpolation = "Closest"
            half = tree.nodes.new("ShaderNodeVectorMath")
            half.operation = "MULTIPLY_ADD"
            half.inputs[1].default_value = half.inputs[2].default_value = (0.5, 0.5, 0.5)
            emit = tree.nodes.new("ShaderNodeEmission")
            tree.links.new(bump.outputs[0], half.inputs[0])
            tree.links.new(half.outputs[0], emit.inputs[0])
            tree.links.new(emit.outputs[0], _output(me.materials[0]))
            name = next(t for t in mesh.textures.values() if "~n" in t.lower())
            img = xbox_texture.parse(pkg.find(name, 2).data()).rgba.astype(float) / 255.0
            for face in _largest_faces(mesh, 4):
                tri, corners = _corners(mesh, face)
                size = max(np.linalg.norm(corners - corners.mean(axis=0), axis=1))
                bary, inside, _d = _look_at_triangle(cam, corners, size * 1.5, res)
                uv = bary[inside] @ mesh.uvs[tri, 0].astype(float)
                t = img[np.floor(uv[:, 1] * img.shape[0]).astype(int) % img.shape[0],
                        np.floor(uv[:, 0] * img.shape[1]).astype(int) % img.shape[1], :3] * 2 - 1
                # The importer takes the vertex normals for the third axis; the frames' own differ by up to 9 degrees
                axes = mesh.tangents[tri].astype(float)
                axes[:, 2] = mesh.normals[tri]
                frame = np.einsum("pk,kij->pij", bary[inside], axes)
                want = unit(np.einsum("pi,pij->pj", t, frame))[:, [0, 2, 1]]
                wrong = unit(np.einsum("pi,pij->pj", t * (1, -1, 1), frame))[:, [0, 2, 1]]
                got = unit(_render_linear(os.path.join(OUT, "normals.exr"), cam, res).reshape(-1, 3)[inside] * 2 - 1)
                eye = cam.matrix_world.translation
                spot = [Vector(p) for p in (bary[inside] @ corners).tolist()]
                seen = [obj.ray_cast(eye, p - eye) for p in spot]  # other parts of the plane may be in front
                clear = np.array([hit and (at - p).length < 1e-3 * size for (hit, at, _n, _f), p in zip(seen, spot)])
                bent = (np.abs(t[:, 1]) > 0.15) & clear  # where the green channel matters
                for out, ref in ((angles, want), (unflipped, wrong)):
                    out.append(np.degrees(np.arccos(np.clip((got * ref).sum(1), -1, 1)))[bent])
            bpy.data.objects.remove(obj)
    os.remove(os.path.join(OUT, "normals.exr"))
    a, b = np.concatenate(angles), np.concatenate(unflipped)
    check(len(a) > 200 and np.median(a) < 5 and np.median(b) > 3 * np.median(a),
          f"{len(a)} bent pixels: {np.median(a):.1f} degrees off the game's normal, {np.median(b):.1f} with green the other way up")


def _facing(cards, eye):
    """Worst cosine between a card's front and the eye, and, for those that turn about their own
    upright, between that and where the parent holds it."""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    front, up = 1.0, 1.0
    for o in cards:
        con = o.constraints["CS Billboard"]
        m = o.evaluated_get(dg).matrix_world
        k = {"TRACK_Z": (2, 1), "TRACK_X": (0, 1), "TRACK_NEGATIVE_X": (0, -1)}[con.track_axis]
        z, y = m.col[k[0]].to_3d().normalized() * k[1], m.col[1].to_3d().normalized()
        d = eye - m.translation
        if con.type == "LOCKED_TRACK":
            d -= y * d.dot(y)
            up = min(up, y.dot((o.parent.matrix_world @ o.matrix_basis).col[1].to_3d().normalized()))
        if d.length > 1e-3:
            front = min(front, z.dot(d.normalized()))
    return front, up


def test_pc_billboards():
    path = os.path.join(PC, "ZBD", "C1", "gamez.zbd")
    with open(path, "rb") as f:
        gz = pc_gamez.read(f.read())
    fresh()
    billboards.register()  # the handler that follows a change of camera
    pc_import.import_level(path, pc_import.PcOptions(animations=False), quiet)
    nodes = [o for o in bpy.data.objects if o.get("cs_node_index") is not None]
    facades = [o for o in nodes if gz.nodes[o["cs_node_index"]].mesh >= 0
               and gz.meshes[gz.nodes[o["cs_node_index"]].mesh].model_type == "Facade"
               and gz.meshes[gz.nodes[o["cs_node_index"]].mesh].facade_mode != "CylindricalX"]
    cards = [o for o in bpy.data.objects if "CS Billboard" in o.constraints and o.get("cs_role") != billboards.ROLE]
    check(len(cards) == len(facades) > 100, f"{len(cards)} cards for {len(facades)} facade nodes")
    kinds = {}
    for o in cards:
        kinds[o.constraints["CS Billboard"].type] = kinds.get(o.constraints["CS Billboard"].type, 0) + 1
    check(len(kinds) == 2, f"both kinds: {kinds}")
    # Blender does not evaluate hidden objects
    cards = [o for o in cards if not o.hide_viewport]
    facades = [o for o in facades if not o.hide_viewport]
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    # a card stays where the game has it: its centre is its mesh's, through the node's own matrix
    worst = 0.0
    for o in facades:
        src = gz.meshes[gz.nodes[o["cs_node_index"]].mesh]
        v = np.asarray(src.vertices)
        centre = Vector(((v.min(0) + v.max(0)) / 2).tolist())
        card = next((c for c in o.children if "_card" in c.name), o)
        box = sum((Vector(c) for c in card.bound_box), Vector()) / 8
        rest = o.matrix_world if card is not o else o.parent.matrix_world @ o.matrix_basis
        if src.facade_mode == "SphericalY":
            worst = max(worst, (card.evaluated_get(dg).matrix_world @ box - rest @ centre).length
                        / max(1.0, float(np.ptp(v, axis=0).max())))
    check(worst < 0.02, f"cards keep their place (worst {worst:.4f} of their size)")

    front, up = _facing(cards, Vector((0.0, -100000.0, 0.0)))
    check(front > 0.999, f"without a camera they face the front view ({front:.5f})")
    eyes = [Vector((500.0, -9000.0, 1500.0)), Vector((-7000.0, 6000.0, 300.0))]
    cams = []
    for i, e in enumerate(eyes):
        c = bpy.data.objects.new(f"cam{i}", bpy.data.cameras.new(f"cam{i}"))
        bpy.context.scene.collection.objects.link(c)
        c.location = e
        cams.append(c)
    for i, c in enumerate(cams):
        bpy.context.scene.camera = c
        bpy.context.scene.frame_set(i + 1)
        front, up = _facing(cards, eyes[i])
        check(front > 0.999 and up > 0.99, f"camera {i}: front {front:.5f}, upright {up:.5f}")
    cams[1].location = eyes[0]
    front, _ = _facing(cards, eyes[0])
    check(front > 0.999, f"they follow a moved camera ({front:.5f})")
    cams[1].location = eyes[1]
    for i, c in enumerate(cams):
        marker = bpy.context.scene.timeline_markers.new(f"cut{i}", frame=10 + 10 * i)
        marker.camera = c
    for i in (0, 1):
        bpy.context.scene.frame_set(15 + 10 * i)
        front, _ = _facing(cards, eyes[i])
        check(front > 0.999, f"they follow camera marker {i} ({front:.5f})")
    bpy.context.scene.timeline_markers.clear()
    # one cloud, close up
    cloud = max((o for o in cards if o.constraints["CS Billboard"].type == "TRACK_TO" and o.visible_get()),
                key=lambda o: o.dimensions.length)
    frame_and_render(os.path.join(OUT, "billboards_C1.png"), [cloud], elevation=10, azimuth=-60)
    billboards.unregister()


def test_pc_sky():
    for chapter in ("C1", "C4"):  # C4 has the lowest sky for its size
        fresh()
        billboards.register()
        pc_import.import_level(os.path.join(PC, "ZBD", chapter, "gamez.zbd"),
                               pc_import.PcOptions(animations=False), quiet)
        sc = bpy.context.scene
        bpy.context.view_layer.update()
        skies = [o for o in bpy.data.objects if o.get("cs_role") == billboards.SKY_ROLE]
        check(len(skies) == 1 and skies[0].matrix_world.translation.length < 1e-3,
              f"{chapter}: one sky, at the origin without a camera")
        sky = skies[0]
        in_sky = set(sky.children_recursive)
        level = [o for o in bpy.data.objects if o.type == "MESH" and o not in in_sky and o.visible_get()
                 and not o.get("cs_helper") and o.data.vertices]
        clouds = [o for o in level if any(m and m.get("cs_texture", "").lower().startswith("cloud")
                                          for m in o.data.materials)]
        check(len(clouds) > 100, f"{chapter}: {len(clouds)} clouds")
        box = np.asarray([o.matrix_world @ Vector(c) for o in level for c in o.bound_box])
        lo, hi = box.min(axis=0), box.max(axis=0)
        cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
        sc.collection.objects.link(cam)
        sc.camera = cam
        worst, off, tested = 1e9, 0.0, 0
        for i, (x, y, z) in enumerate(((0, 0, 0), (1, 1, 0), (0, 1, 1), (1, 0, 1), (.5, .5, .3), (.45, .2, .35))):
            cam.location = Vector((lo + (hi - lo) * (x, y, z)).tolist())
            sc.frame_set(i + 1)
            dg = bpy.context.evaluated_depsgraph_get()
            eye = cam.matrix_world.translation
            off = max(off, (sky.evaluated_get(dg).matrix_world.translation - eye).length)
            verts, polys = [], []
            for o in in_sky:
                if o.type == "MESH" and o.data.get("cs_model_type") == "Default":
                    m, base = o.evaluated_get(dg).matrix_world, len(verts)
                    verts += [m @ v.co for v in o.data.vertices]
                    polys += [[base + v for v in p.vertices] for p in o.data.polygons]
            dome = BVHTree.FromPolygons(verts, polys)
            for o in level:
                m = o.evaluated_get(dg).matrix_world
                for v in list(o.data.vertices)[:4 if o not in clouds else None]:
                    d = m @ v.co - eye
                    hit = dome.ray_cast(eye, d.normalized())
                    if d.length > 1.0 and hit[0] is not None:
                        worst = min(worst, hit[3] / d.length)
                        tested += 1
        check(off < 0.1, f"{chapter}: the sky is centred on the camera (off by {off:.3f})")
        check(tested > 10000 and worst > 1.0,
              f"{chapter}: the sky is behind all {tested} points (nearest at {worst:.2f} of the way past them)")
        billboards.unregister()


def test_pc_normals():
    for label, path in (("planes", os.path.join(PC, "ZBD", "planes.zbd")),
                        ("C5", os.path.join(PC, "ZBD", "C5", "gamez.zbd"))):
        with open(path, "rb") as f:
            gz = pc_gamez.read(f.read())
        fresh()
        scene = pc_import.PcScene(gz, pc_import.pc_texture.TextureLibrary(), pc_import.PcOptions(), label)
        mixed = [i for i, m in enumerate(gz.meshes) if m.normals and m.model_type == "Default"
                 and any(p.normals for p in m.polygons) and not all(p.normals for p in m.polygons)
                 and not any(p.strip for p in m.polygons)]
        smooth, flat, corners = [], [], 0
        for i in mixed:
            src, me = gz.meshes[i], scene.mesh(i)
            got = np.empty(len(me.loops) * 3, dtype=np.float32)
            me.corner_normals.foreach_get("vector", got)
            got = got.reshape(-1, 3)
            at = 0
            for p in src.polygons:
                vs = p.verts
                if len(set(vs)) < 3 or any(v < 0 or v >= len(src.vertices) for v in vs):
                    continue
                g = got[at:at + len(vs)]
                at += len(vs)
                if p.normals:
                    want = np.asarray([src.normals[k] for k in p.normals], dtype=float)
                    ln = np.linalg.norm(want, axis=1)
                    ok = ln > 1e-6
                    smooth += list(np.einsum("ij,ij->i", g[ok], want[ok] / ln[ok][:, None]))
                else:
                    want = np.asarray(pc_import._face_normal([src.vertices[v] for v in vs]))
                    flat += list(g @ want)
            corners += at
            assert at == len(me.loops), src
        a, b = np.degrees(np.arccos(np.clip(smooth, -1, 1))), np.degrees(np.arccos(np.clip(flat, -1, 1)))
        check(len(mixed) > 50 and np.percentile(a, 99) < 1.0,
              f"{label}: {len(mixed)} mixed meshes, stored normals kept (99% within {np.percentile(a, 99):.2f} deg)")
        check(np.percentile(b, 99) < 1.0, f"{label}: polygons without normals are flat ({np.percentile(b, 99):.2f} deg)")



def test_xbox_anims():
    """Each imported action against its .anm: the time of every key, and the pose half way between keys
    (a flipped quaternion sign or stepped keys show there), on objects and pose bones."""
    src = xbox_package.Source(XBOX_ISO)
    for entry, fps in (("PandoraBridge.bin:Char_PandoraWorker.x", 30), ("PandoraBridge.bin:Char_PandoraWorker.x", 24),
                       ("AX_Boss.bin", 30)):
        fresh()
        xbox_import.import_path(XBOX_ISO, xbox_import.XboxOptions(entry=entry, fps=fps), quiet)
        anims = {}
        for e in src.package(entry.split(":")[0]).of_type(4):
            a = xbox_anim.read(e.data())
            anims.setdefault(a.name, a)
        first = min(t.frames[0] for a in anims.values() for t in a.tracks if len(t.frames))
        check(first == -1, f"{entry}: keys start at frame {first:g}")
        curves = late = stepped = flips = 0
        for act in bpy.data.actions:
            name, _, target = act.name.partition("|")
            a = anims.get(act.get("cs_anim") or name)
            if a is None:
                continue
            for fc in act.layers[0].strips[0].channelbag(act.slots[0]).fcurves:
                if target:  # an object's; the action's name is cut short
                    t = next((t for t in a.tracks if t.target.startswith(target)), None)
                else:
                    t = next((t for t in a.tracks if t.target == fc.data_path.split('"')[1]), None)
                if t is None:
                    continue
                co = np.empty(len(fc.keyframe_points) * 2)
                fc.keyframe_points.foreach_get("co", co)
                at, val = co[0::2], co[1::2]
                curves += 1
                late += len(at) != len(t.frames) or np.abs((at - 1) / fps - t.frames / 15).max() > 1e-3
                mid = (at[1:] + at[:-1]) / 2
                want = (val[1:] + val[:-1]) / 2
                got = np.array([fc.evaluate(m) for m in mid])
                stepped += len(mid) > 0 and np.abs(got - want).max() > 1e-3 * max(1.0, np.abs(val).max())
                if fc.data_path.endswith("rotation_quaternion") and fc.array_index == 0:
                    bag = act.layers[0].strips[0].channelbag(act.slots[0]).fcurves
                    q = np.array([[k.co[1] for k in bag.find(fc.data_path, index=i).keyframe_points] for i in range(4)])
                    flips += int((np.einsum("ij,ij->j", q[:, 1:], q[:, :-1]) < 0).sum())
        rate = bpy.context.scene.render.fps
        check(curves > 50 and rate == fps, f"{entry}: {curves} curves in a scene of {rate} fps")
        check(late == 0 and stepped == 0 and flips == 0,
              f"{entry}: {late} curves off the game's time, {stepped} not linear, {flips} quaternion flips")



def test_xbox_cin():
    src = xbox_package.Source(XBOX_ISO)
    seen, entries, moving, kinds = {}, 0, 0, [0, 0]
    for name in src.package_names():
        if ".zip/" in name:
            continue
        for e in src.package(name).of_type(5):
            entries += 1
            data = e.data()
            if hash(data) in seen:
                continue
            try:
                c = xbox_cin.read(data)
            except Exception as exc:
                check(False, f"{name} {e.name}: {exc}")
                continue
            seen[hash(data)] = c
            kinds[data[0]] += 1
            norms = [np.abs(np.linalg.norm(t.quat, axis=1) - 1).max() for a in c.slots for t in a.tracks if len(t.quat)]
            moving += bool(norms) and max(norms) > 1e-3
    check((entries, len(seen), kinds) == (3025, 2200, [33, 2167]), f"{entries} cinematics, {len(seen)} distinct, {kinds}")
    check(moving == 0, f"{moving} with rotations that are no unit quaternions")


def _d3d(pos):
    return Vector((pos[0], pos[2], pos[1]))


def test_xbox_cinematics(levels=("SH_Seaplane", "AX_Scouting", "CH_Warehouse")):
    src = xbox_package.Source(XBOX_ISO)
    for level in levels:
        cins = {os.path.splitext(e.name)[0]: xbox_cin.read(e.data()) for e in src.package(f"{level}.bin").of_type(5)}

        def state(scene, frame):
            scene.frame_set(frame)
            deps = bpy.context.evaluated_depsgraph_get()
            out = {}
            for o in bpy.data.objects:
                if o.type != "MESH":
                    continue
                e = o.evaluated_get(deps)
                out[o.name] = (np.array(e.matrix_world), o.hide_render, o.hide_viewport)
            return out

        fresh()
        xbox_import.import_path(XBOX_ISO, xbox_import.XboxOptions(entry=f"{level}.bin"), quiet)
        plain = {f: state(bpy.context.scene, f) for f in (1, 5000)}
        fresh()
        log = []
        xbox_import.import_path(XBOX_ISO, xbox_import.XboxOptions(entry=f"{level}.bin", cinematics=True), log.append)
        sc = bpy.context.scene
        rate = sc.render.fps / 15
        cams = {}
        for o in bpy.data.objects:
            if o.type == "CAMERA":
                name, _, number = o.name.rpartition(" camera")
                cams.setdefault(name, {})[int(number)] = o
        check(len(cams) > 0 and sc.camera is not None, f"{level}: {log[-1]}")
        worst = turn = place = unit_count = 0.0
        cuts_ok = True
        ends = []
        for name, by_number in cams.items():
            cin = cins[name]
            strip = next(iter(by_number.values())).animation_data.nla_tracks["Cinematics"].strips[0]
            start = strip.frame_start
            ends.append((start, start + (cin.frame_count - 1) * rate))
            shift = None
            for f in sorted({0, 1, cin.frame_count // 3, cin.frame_count // 2, cin.frame_count - 1}):
                sc.frame_set(int(start + f * rate))
                bpy.context.evaluated_depsgraph_get()
                for number, track in cin.cameras().items():
                    m = by_number[number].matrix_world
                    if cin.is_relative:  # everything is moved by one matrix, the outhouse's
                        shift = m.translation - _d3d(track.pos[f]) if shift is None else shift
                        continue
                    worst = max(worst, (m.translation - _d3d(track.pos[f])).length)
                    x, y, z, w = (float(v) for v in track.quat[f])
                    look = Vector((2 * (x * z + y * w), 1 - 2 * (x * x + y * y), 2 * (y * z - x * w)))
                    turn = max(turn, np.degrees((m.to_3x3() @ Vector((0, 0, -1))).angle(look)))
                for a in cin.units():
                    t = next((t for t in a.tracks if t.target == "Model_Root"), None)
                    o = next((o for o in bpy.data.objects if o.name.lower() == a.name.lower()), None)
                    if t is None or o is None or cin.is_relative:
                        continue
                    unit_count += 1
                    place = max(place, (o.matrix_world.translation - _d3d(t.pos[f])).length)
            want = [1] if not any(c.lower().startswith("setcam") for f, c in cin.commands() if f < 0) else []
            want += [int("".join(filter(str.isdigit, c))) for f, c in cin.commands()
                     if c.lower().startswith("setcam") and f < cin.frame_count]
            want = [n for i, n in enumerate(want) if n in by_number and (i == 0 or want[i - 1] != n)]
            got = [int(m.camera.name.rpartition("camera")[2]) for m in sorted(sc.timeline_markers, key=lambda m: m.frame)
                   if m.camera in by_number.values()]
            cuts_ok &= got == want
        check(worst < 0.01 and turn < 0.1, f"{level}: cameras off by {worst:.4f} units and {turn:.3f} degrees")
        check(place < 0.01, f"{level}: units off by {place:.4f} at {unit_count:.0f} places")
        check(cuts_ok, f"{level}: cuts follow setcam")
        ends.sort()
        check(all(a[1] < b[0] for a, b in zip(ends, ends[1:])) and ends[-1][1] <= sc.frame_end, f"{level}: scenes don't overlap")
        now = state(sc, 5000)
        base = plain[5000]
        moved = [k for k, v in base.items() if k in now and np.abs(now[k][0] - v[0]).max() > 1e-2]
        hidden = [k for k, v in base.items() if k in now and now[k][1:] != v[1:]]
        extra = [k for k, v in now.items() if k not in base and not v[1]]
        check(not moved and not hidden and not extra and set(base) <= set(now),
              f"{level}: after the scenes {len(base)} meshes are as without them; moved {moved[:4]}, visibility {hidden[:4]}, left over {extra[:4]}")


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    cases = [k[5:] for k in list(globals()) if k.startswith("test_")]
    for name in sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else cases:
        print(f"===== {name}")
        name, _, only = name.partition(":")
        globals()[f"test_{name}"](*([only.split(",")] if only else []))
    print(f"===== {len(failures)} failure(s)")
    sys.exit(1 if failures else 0)
