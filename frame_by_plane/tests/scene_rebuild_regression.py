"""Project Doctor Rebuild Scene regenerates layers in place.

It must save a backup copy first, fix broken generated data (rig wire, image
playback) and keep the user's data: positions, keyframes and layer settings.
"""

import importlib
import os
import struct
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

import bpy


INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
addon = importlib.import_module(PACKAGE_NAME)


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


if not INSTALLED_PACKAGE:
    addon.register()
temporary = []
try:
    native = importlib.import_module(f"{PACKAGE_NAME}.native_backend")
    operator_import = importlib.import_module(f"{PACKAGE_NAME}.operator_import")
    scene_rebuild = importlib.import_module(f"{PACKAGE_NAME}.scene_rebuild")
    for operator_class in (operator_import.FBP_OT_ImportSequence, scene_rebuild.FBP_OT_RebuildScene):
        if getattr(bpy.types, operator_class.__name__, None) is None:
            bpy.utils.register_class(operator_class)
            temporary.append(operator_class)

    workdir = Path(tempfile.mkdtemp(prefix="fbp_rebuild_"))
    names = []
    for index in range(3):
        name = f"city_{index:04d}.png"
        write_png(workdir / name, 8, 4, (60 * (index + 1), 20, 20, 255))
        names.append(name)
    assert bpy.ops.fbp.import_sequence(
        'EXEC_DEFAULT', synchronous=True, filepath=str(workdir / names[0]),
        directory=str(workdir), files=[{"name": name} for name in names],
        media_filter='IMAGES',
    ) == {'FINISHED'}
    (rig,) = [obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False)]
    rig.fbp_loop_mode = 'NONE'
    rig.fbp_rig_visible = True
    rig.fbp_crop_left = 0.1
    rig.location = (1.5, -2.0, 0.25)
    rig.keyframe_insert("location", frame=1)
    rig.location = (3.0, -2.0, 0.25)
    rig.keyframe_insert("location", frame=20)
    bpy.context.scene.frame_set(1)
    location = tuple(rig.location)
    crop = rig.fbp_crop_left
    plane = rig.fbp_plane_target
    plane_vertices = len(plane.data.vertices)
    wire_vertices = len(rig.data.vertices)
    assert wire_vertices > 0

    # Visual damage: the rig wire is gone and the playback is stale.
    rig.data.clear_geometry()
    mat = native._native_material_from_rig(rig)
    mat["fbp_native_playback_signature"] = "broken"
    native.fbp_native_sequence_nodes(mat)[0].image_user.use_auto_refresh = False
    assert native.fbp_native_rig_contract_issues(rig)

    blend = workdir / "scene.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), check_existing=False)
    rig = bpy.context.scene.objects[rig.name]
    rig.data.clear_geometry()

    contract = scene_rebuild._user_contract(bpy.context.scene)
    assert len(contract) == 1 and next(iter(contract.values()))["animation"], contract
    assert bpy.ops.fbp.rebuild_scene('EXEC_DEFAULT') == {'FINISHED'}
    backups = list(workdir.glob("scene_before_rebuild_*.blend"))
    assert len(backups) == 1, backups

    rig = bpy.context.scene.objects[rig.name]
    assert len(rig.data.vertices) == wire_vertices, (len(rig.data.vertices), wire_vertices)
    assert native.fbp_native_rig_contract_issues(rig) == [], native.fbp_native_rig_contract_issues(rig)
    assert len(rig.fbp_plane_target.data.vertices) == plane_vertices
    assert abs(rig.fbp_crop_left - crop) < 1e-6
    bpy.context.scene.frame_set(1)
    assert all(abs(a - b) < 1e-6 for a, b in zip(rig.location, location, strict=True)), tuple(rig.location)
    bpy.context.scene.frame_set(20)
    assert abs(rig.location.x - 3.0) < 1e-6, tuple(rig.location)
    report = bpy.data.texts.get(scene_rebuild.REPORT_NAME)
    assert report is not None
    text = report.as_string()
    assert "Layers rebuilt: 1/1" in text, text
    assert "Problems\n--------\n- None" in text, text
    assert "(should be none)\n----------------------------------------\n- None" in text, text
    print("FBPTEST scene_rebuild: PASS")
except Exception:
    traceback.print_exc()
    raise
finally:
    for operator_class in reversed(temporary):
        try:
            bpy.utils.unregister_class(operator_class)
        except RuntimeError:
            pass
    if not INSTALLED_PACKAGE:
        try:
            addon.unregister()
        except Exception:
            traceback.print_exc()
