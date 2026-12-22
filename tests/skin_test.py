"""Checks Xbox skinning: imports each distinct skinned model, poses every bone at random and
compares the deformed vertices with the game's own sum of weight * vertex * bind matrix * joint
matrix, with the joint tables read here straight from the file. Run:

    blender --background --factory-startup --python-exit-code 1 --python tests/skin_test.py
"""

import os
import random
import struct
import sys

import bpy
import numpy as np
from mathutils import Euler, Matrix

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crimson_skies_importer import xbox_import  # noqa: E402
from crimson_skies_importer.formats import xbox_model, xbox_package  # noqa: E402

ISO = (r"F:\Recomp_GameSource\Crimson Skies - High Road to Revenge (USA) (En,Fr,De,Zh,Ko)"
       r"\Crimson Skies - High Road to Revenge (USA) (En,Fr,De,Zh,Ko).xiso.iso")
MODELS = [("AX_Boss.bin", "parachute.x"), ("AX_Boss.bin", "char_nathan.x"),
          ("Final_Boss.bin", "SS_Boss_Tornado.x"), ("menu.bin", "ui_flag.x"), ("mp_AX1.bin", "WildChicken.x"),
          ("PandoraBridge.bin", "Char_PandoraWorker.x"), ("PandoraBridge.bin", "Char_BigJohn.x"),
          ("PandoraBridge.bin", "Char_Nathan_hi.x"), ("SH_Boss.bin", "SH_bld_Hanger_B_skinned.x"),
          ("SH_Scouting.bin", "SH_Whale.x"), ("SH_Seaplane.bin", "Char_Thibodeaux.x")]
SWAP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1.0]])


def subtree(node):
    return [node] + [x for c in node.children for x in subtree(c)]


def joint_tables(data, model):
    """The tables are the end of the file, so they are read with the size known: 4 bytes a node,
    68 a joint."""
    size = 4 * len(model.nodes) + 68 * sum(len(n.joints) for n in model.nodes)
    o, out = len(data) - size, []
    for _ in model.nodes:
        n = struct.unpack_from("<I", data, o)[0]
        out.append([(struct.unpack_from("<I", data, o + 4 + 68 * k)[0],
                     np.array(struct.unpack_from("<16f", data, o + 8 + 68 * k)).reshape(4, 4)) for k in range(n)])
        o += 4 + 68 * n
    assert o == len(data)
    return out


def check(source, package, name):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    entry = next(e for e in source.package(package).entries if e.type == 1 and e.name.lower() == name.lower())
    model = xbox_model.read(entry.data(), name)
    tables = joint_tables(entry.data(), model)
    joints = subtree(next(n for n in model.nodes if n.name.lower() == "skeleton"))
    xbox_import.import_path(ISO, xbox_import.XboxOptions(entry=f"{package}:{name}", mode="MODELS",
                                                         import_collisions=True), lambda *_: None)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    for obj in bpy.data.objects:  # hidden helpers (effect cards) are not evaluated
        obj.hide_viewport = False
        obj.hide_set(False)
    world = []
    for n in model.nodes:
        m = np.eye(4)
        m[:, :3] = np.array(n.matrix).reshape(4, 3)
        world.append(m if n.parent is None else m @ world[n.parent.index])
    result = []
    for amount in (0.0, 1.0):
        rnd = random.Random(1)
        for pb in arm.pose.bones:
            t, r = ([amount * rnd.uniform(-lim, lim) for _ in range(3)] for lim in (0.2, 0.4))
            pb.matrix_basis = Matrix.Translation(t) @ Euler(r).to_matrix().to_4x4()
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        worst = count = 0
        rest = []
        for n in model.nodes:
            if not n.meshes:
                continue
            obj = bpy.data.objects[f"{n.name}_skin"]
            me = obj.evaluated_get(depsgraph).data
            co = np.empty(len(me.vertices) * 3, dtype=np.float32)
            me.vertices.foreach_get("co", co)
            to_arm = np.array(arm.matrix_world.inverted() @ obj.matrix_world)
            got = (np.c_[co.reshape(-1, 3), np.ones(len(me.vertices))] @ to_arm.T)[:, :3]
            # a part without joints moves with its own node
            table = [(joints[j], b) for j, b in tables[n.index]] or [(n, np.eye(4))]
            mats = []
            for node, bind in table:
                pb = arm.pose.bones[node.name]
                delta = np.array(pb.matrix @ pb.bone.matrix_local.inverted())
                mats.append(bind @ world[node.index] @ (SWAP @ delta @ SWAP).T)
            want = []
            for m in n.meshes:
                v = np.c_[m.positions, np.ones(len(m.positions))]
                w = np.c_[m.weights, 1 - m.weights.sum(axis=1)]
                slot = np.rint((m.registers - 3) / 3).astype(int)
                if not tables[n.index]:
                    w, slot = np.eye(4)[np.zeros(len(v), int)], np.zeros_like(slot)
                assert (((slot >= 0) & (slot < len(table))) | (w < 1e-3)).all(), n.name
                slot = np.clip(slot, 0, len(table) - 1)
                want.append(np.einsum("vk,vi,vkij->vj", w, v, np.array(mats)[slot])[:, [0, 2, 1]])
            want = np.concatenate(want)
            rest.append(want)
            err = np.linalg.norm(want - got, axis=1)
            worst, count = max(worst, float(err.max())), count + len(err)
        result.append(worst)
    size = float(np.linalg.norm(np.ptp(np.concatenate(rest), axis=0)))
    ok = max(result) < 1e-4 * size
    print(f"[skin] {'ok  ' if ok else 'FAIL'} {name}: {count} vertices, off by {result[0]:.4f} at rest, "
          f"{result[1]:.4f} posed (size {size:.1f})")
    return ok


if __name__ == "__main__":
    src = xbox_package.Source(ISO)
    results = [check(src, p, m) for p, m in MODELS]
    if not all(results):
        raise SystemExit(1)
