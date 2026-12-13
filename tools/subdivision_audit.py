"""List which Geometry Nodes effects multiply the faces of an already dense plane.

For every Geometry effect of the registry this imports two small image
sequence layers: one gets only the effect, the other Wind Bender (which
subdivides the plane to 256 faces) plus the effect. It prints the modifier
order and the evaluated face count of each mesh that carries Geometry Nodes
modifiers, so an effect that re-subdivides whatever reaches it shows up as a
much larger count on the second layer. Nothing is asserted: this is a
measuring tool for the 10.1 optimization work.

    blender -b --factory-startup --python-exit-code 1 \
        --python tools/subdivision_audit.py
"""

import importlib
import struct
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PACKAGE = "frame_by_plane"
DENSE_EFFECT = "WIND_BENDER"
SEQUENCE_LENGTH = 4


def module(name):
    return importlib.import_module(f"{PACKAGE}.{name}")


def write_png(path, width, height, rgba):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgba) * width
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


def fbp_rigs():
    return {obj.name for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False)}


def import_layer(work, label):
    folder = work / label
    folder.mkdir()
    names = []
    for frame in range(1, SEQUENCE_LENGTH + 1):
        name = f"{label}_{frame:04d}.png"
        write_png(folder / name, 32, 32, (200, frame * 40 % 255, 90, 255))
        names.append(name)
    before = fbp_rigs()
    result = bpy.ops.fbp.import_sequence(
        'EXEC_DEFAULT',
        synchronous=True,
        filepath=str(folder / names[0]),
        directory=str(folder),
        files=[{"name": name} for name in names],
        media_filter='IMAGES',
    )
    assert result == {'FINISHED'}, result
    new = fbp_rigs() - before
    assert len(new) == 1, new
    return bpy.context.scene.objects[new.pop()]


def stack_report(rig):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    report = []
    for obj in (rig, *getattr(rig, "children_recursive", ())):
        modifiers = [m for m in getattr(obj, "modifiers", ()) if m.type == 'NODES']
        if not modifiers:
            continue
        evaluated = obj.evaluated_get(depsgraph)
        mesh = getattr(evaluated, "data", None)
        faces = len(mesh.polygons) if getattr(evaluated, "type", "") == 'MESH' and mesh is not None else -1
        groups = [str(getattr(m.node_group, "name", "?")).split(" • ")[0] for m in modifiers]
        report.append((faces, groups))
    return report


def main():
    addon = importlib.import_module(PACKAGE)
    addon.register()
    registry = module("effects_registry")
    geo = module("geometry_nodes")
    operator_class = module("operator_import").FBP_OT_ImportSequence
    if not getattr(operator_class, "is_registered", False):
        bpy.utils.register_class(operator_class)
    effect_ids = sorted(
        effect_id for effect_id, definition in registry.FBP_EFFECT_REGISTRY.items()
        if str(definition.get("kind", "")) == "GEOMETRY" and effect_id != DENSE_EFFECT
    )
    try:
        with tempfile.TemporaryDirectory(prefix="fbp_subdiv_") as directory:
            work = Path(directory)
            reference = import_layer(work, "wind")
            geo.fbp_add_effect(reference, DENSE_EFFECT, select_object_mask_helper=False)
            print(f"FBP_SUBDIV reference {DENSE_EFFECT}: {stack_report(reference)}")
            for index, effect_id in enumerate(effect_ids):
                try:
                    alone = import_layer(work, f"a{index:03d}")
                    dense = import_layer(work, f"d{index:03d}")
                    added_alone = geo.fbp_add_effect(alone, effect_id, select_object_mask_helper=False)
                    geo.fbp_add_effect(dense, DENSE_EFFECT, select_object_mask_helper=False)
                    added_dense = geo.fbp_add_effect(dense, effect_id, select_object_mask_helper=False)
                    print(
                        f"FBP_SUBDIV {effect_id}: added={bool(added_alone)}/{bool(added_dense)} "
                        f"alone={stack_report(alone)} after_wind={stack_report(dense)}"
                    )
                except Exception as exc:
                    print(f"FBP_SUBDIV {effect_id}: failed {type(exc).__name__}: {exc}")
                    traceback.print_exc()
    finally:
        addon.unregister()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
