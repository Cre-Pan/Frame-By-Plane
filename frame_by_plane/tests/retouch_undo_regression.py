"""Retouch and Undo: no stale session, no blank canvas, no freed images in use."""

import importlib
import os
import sys
import tempfile
import traceback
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


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def ensure_registered(module_name, class_name):
    cls = getattr(module(module_name), class_name)
    if not getattr(cls, "is_registered", False):
        bpy.utils.register_class(cls)


def add_sequence(work, frames=3):
    files = []
    for index in range(frames):
        image = bpy.data.images.new("retouch", 8, 8, alpha=True)
        image.pixels[:] = (0.3 * index, 0.4, 0.8, 1.0) * 64
        image.filepath_raw = str(work / f"retouch_{index + 1:04d}.png")
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
        files.append({"name": f"retouch_{index + 1:04d}.png"})
    result = bpy.ops.fbp.import_sequence(
        "EXEC_DEFAULT", synchronous=True, filepath=str(work / files[0]["name"]),
        directory=str(work), files=files, media_filter="IMAGES",
    )
    assert result == {"FINISHED"}, result


def layer():
    return next(obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False))


def shown_materials():
    return [mat.name for mat in layer().fbp_plane_target.data.materials]


def show(frame, paint):
    bpy.context.scene.frame_set(frame)
    return paint.current_drawing(layer())


def check_undo_and_redo_of_a_session(paint):
    bpy.ops.ed.undo_push(message="Before retouch")
    own = shown_materials()
    assert bpy.ops.fbp.paint_layers_edit("EXEC_DEFAULT", True) == {"FINISHED"}
    assert paint.session_active() and shown_materials() == [paint._PREVIEW_MATERIAL]
    bpy.ops.ed.undo()
    assert shown_materials() == own
    assert not paint.session_active(), "the undone session was still active"
    bpy.ops.ed.redo()
    assert shown_materials() == [paint._PREVIEW_MATERIAL]
    assert paint.session_active(), "the redone session was lost"
    canvas = bpy.data.images[paint._SESSION["images"]["canvas"]]
    assert canvas.has_data


def check_undo_keeps_the_retouch(paint):
    """Undo back to a drawing whose canvas was freed shows its saved retouch."""
    canvas = bpy.data.images[paint._SESSION["images"]["canvas"]]
    canvas.pixels[:] = (1.0, 0.0, 0.0, 1.0) * 64
    canvas.update()
    path = paint._SESSION["canvas_path"]
    first = paint._SESSION["basename"]
    bpy.ops.ed.undo_push(message="Stroke")
    second, third = (
        next(frame for frame in range(1, 30) if show(frame, paint) == name)
        for name in ("retouch_0002.png", "retouch_0003.png")
    )
    bpy.context.scene.frame_set(1)
    bpy.context.scene.frame_set(second)
    assert paint._SESSION["basename"] != first
    assert os.path.isfile(path)
    bpy.context.scene.frame_set(third)
    for _step in range(2):
        bpy.ops.ed.undo()
    bpy.context.scene.frame_set(1)
    assert paint._SESSION["basename"] == first, paint._SESSION["basename"]
    canvas = bpy.data.images[paint._SESSION["images"]["canvas"]]
    assert tuple(round(value, 2) for value in canvas.pixels[:4]) == (1.0, 0.0, 0.0, 1.0)
    assert bpy.ops.fbp.paint_layers_edit("EXEC_DEFAULT", True) == {"FINISHED"}
    assert not paint.session_active()
    assert os.path.isfile(path), "the retouch file was lost"


def check_many_undos(paint):
    """Blender crashed here within a few hundred steps."""
    for step in range(150):
        if bpy.ops.fbp.paint_layers_edit.poll():
            bpy.ops.fbp.paint_layers_edit("EXEC_DEFAULT", True)
        bpy.context.scene.frame_set(1 + step % 6)
        bpy.ops.ed.undo()
        if step % 3 == 0:
            bpy.ops.ed.undo()
        elif step % 3 == 1:
            bpy.ops.ed.redo()
        bpy.context.view_layer.update()
        active = shown_materials() == [paint._PREVIEW_MATERIAL]
        assert paint.session_active() == active, step


def main():
    if not INSTALLED_PACKAGE:
        addon.register()
    ensure_registered("operator_import", "FBP_OT_ImportSequence")
    ensure_registered("paint_layers", "FBP_OT_PaintLayersEdit")
    paint = module("paint_layers")
    bpy.context.preferences.edit.use_global_undo = True
    with tempfile.TemporaryDirectory() as folder:
        add_sequence(Path(folder))
        check_undo_and_redo_of_a_session(paint)
        check_undo_keeps_the_retouch(paint)
        check_many_undos(paint)
    print("Retouch Undo regression passed", flush=True)


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
