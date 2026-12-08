"""One Grease Pencil mask shared by several layers.

Adding a Grease Pencil Mask with several layers selected makes one mask, and
each layer sees the strokes where they are in the scene, whatever the size and
position of its plane. A new mask starts with Invert on, and the Imported
Layer Mask list offers the masks of the other layers.

    blender --background --factory-startup --python tests/gp_mask_shared_regression.py
"""
import importlib
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

import bpy
from mathutils import Vector


INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
addon = importlib.import_module(PACKAGE_NAME)


def pump(seconds=1.0):
    dispatch = importlib.import_module(f"{PACKAGE_NAME}.runtime_scheduler").scheduler_dispatcher_callback()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        dispatch()
        time.sleep(0.02)


def import_plane(workdir, name, width, height):
    image = bpy.data.images.new(name, width=width, height=height, alpha=True)
    image.pixels[:] = [0.8, 0.4, 0.2, 1.0] * (width * height)
    image.filepath_raw = str(workdir / f"{name}.png")
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    before = {obj.name for obj in bpy.context.scene.objects}
    assert bpy.ops.fbp.import_sequence(
        "EXEC_DEFAULT", synchronous=True, filepath=str(workdir / f"{name}.png"),
        directory=str(workdir), media_filter="IMAGES",
    ) == {"FINISHED"}
    return next(
        obj for obj in bpy.context.scene.objects
        if obj.name not in before and getattr(obj, "is_fbp_control", False)
    )


def mask_value(rig, slot, world_point):
    """Mask raster value of *rig* at a world position (UV through plane bounds)."""
    image = getattr(rig, slot["image"])
    assert image is not None, rig.name
    plane = rig.fbp_plane_target
    local = plane.matrix_world.inverted() @ world_point
    min_x, max_x, min_y, max_y = gpb._plane_bounds(rig)
    u = (local.x - min_x) / (max_x - min_x)
    v = (local.y - min_y) / (max_y - min_y)
    assert 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0, (rig.name, u, v)
    width, height = image.size
    x = min(width - 1, int(u * width))
    y = min(height - 1, int(v * height))
    pixels = image.pixels[:]
    index = (y * width + x) * 4
    return pixels[index]


if not INSTALLED_PACKAGE:
    addon.register()
temporary = []
try:
    operator_import = importlib.import_module(f"{PACKAGE_NAME}.operator_import")
    gpb = importlib.import_module(f"{PACKAGE_NAME}.grease_pencil_bridge")
    if getattr(bpy.types, operator_import.FBP_OT_ImportSequence.__name__, None) is None:
        bpy.utils.register_class(operator_import.FBP_OT_ImportSequence)
        temporary.append(operator_import.FBP_OT_ImportSequence)

    workdir = Path(tempfile.mkdtemp(prefix="fbp_gp_mask_shared_"))
    wide = import_plane(workdir, "wide", 32, 16)
    tall = import_plane(workdir, "tall", 16, 32)
    # Different size and position: the tall plane sits to the right, half
    # over the wide one.
    bpy.context.view_layer.update()
    basis = wide.fbp_plane_target.matrix_world.to_3x3().normalized()
    axis_x, axis_y = basis.col[0].copy(), basis.col[1].copy()
    tall.location += axis_x * 1.0 + axis_y * 0.3
    bpy.context.view_layer.update()

    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    wide.select_set(True)
    tall.select_set(True)
    bpy.context.view_layer.objects.active = wide
    assert bpy.ops.fbp.add_grease_pencil_mask() == {"FINISHED"}
    canvases = [obj for obj in bpy.data.objects if gpb.is_gp_mask_canvas(obj)]
    assert len(canvases) == 1, [obj.name for obj in canvases]
    (canvas,) = canvases
    assert gpb.gp_canvas_owner(canvas) == wide
    assert set(gpb.gp_mask_users(canvas)) == {wide, tall}, gpb.gp_mask_users(canvas)
    # Invert is on for a new mask.
    assert canvas.fbp_gp_mask_invert is True

    # A filled square around a world point both planes cover.
    wide_plane, tall_plane = wide.fbp_plane_target, tall.fbp_plane_target
    inside = (wide_plane.matrix_world @ Vector((0.0, 0.0, 0.0)) + tall_plane.matrix_world @ Vector((0.0, 0.0, 0.0))) * 0.5 + axis_x * 0.1
    size = 0.08
    corners = [inside + axis_x * dx + axis_y * dy for dx, dy in ((-size, -size), (size, -size), (size, size), (-size, size))]
    drawing = canvas.data.layers.active.current_frame().drawing
    drawing.add_strokes([4])
    stroke = drawing.strokes[-1]
    stroke.cyclic = True
    to_canvas = canvas.matrix_world.inverted()
    for point, corner in zip(stroke.points, corners, strict=True):
        point.position = to_canvas @ corner
        point.radius = 0.12
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    pump(1.0)
    gpb.refresh_gp_mask(canvas, force=True, scene=bpy.context.scene)
    pump(0.5)

    wide_slot = gpb.gp_mask_slot_contract(next(e for e, c, _s in gpb.gp_mask_assignments(wide) if c == canvas))
    tall_slot = gpb.gp_mask_slot_contract(next(e for e, c, _s in gpb.gp_mask_assignments(tall) if c == canvas))
    wide_image = getattr(wide, wide_slot["image"])
    tall_image = getattr(tall, tall_slot["image"])
    assert wide_image is not None and tall_image is not None
    assert wide_image != tall_image, "the borrowing layer must get its own projected raster"

    # Far point: on each plane, well away from the square.
    wide_far = wide_plane.matrix_world @ Vector((gpb._plane_bounds(wide)[0] * 0.9, 0.0, 0.0))
    tall_far = tall_plane.matrix_world @ Vector((0.0, gpb._plane_bounds(tall)[3] * 0.9, 0.0))
    for rig, slot, far in ((wide, wide_slot, wide_far), (tall, tall_slot, tall_far)):
        drawn = mask_value(rig, slot, inside)
        empty = mask_value(rig, slot, far)
        assert abs(drawn - empty) > 0.5, (rig.name, drawn, empty)

    # Moving the borrowing layer keeps the mask where it is in the scene.
    tall.location -= axis_y * 0.3
    bpy.context.view_layer.update()
    pump(1.5)
    gpb.refresh_gp_mask(canvas, force=False, scene=bpy.context.scene)
    canvas[gpb.KEY_MASK_DIRTY] = True
    gpb.refresh_gp_mask(canvas, force=False, scene=bpy.context.scene)
    drawn = mask_value(tall, tall_slot, inside)
    empty = mask_value(tall, tall_slot, tall_plane.matrix_world @ Vector((0.0, gpb._plane_bounds(tall)[3] * 0.9, 0.0)))
    assert abs(drawn - empty) > 0.5, ("moved", drawn, empty)

    # The Imported Layer Mask list offers this mask to a third layer.
    third = import_plane(workdir, "third", 16, 16)
    entries = gpb.shared_mask_library_entries(bpy.context.scene, third)
    assert any(entry["canvas"] == canvas for entry in entries), entries
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    third.select_set(True)
    bpy.context.view_layer.objects.active = third
    geo = importlib.import_module(f"{PACKAGE_NAME}.geometry_nodes")
    assert geo.fbp_add_effect(third, "IMPORTED_MASK", select_object_mask_helper=False)
    assert bpy.ops.fbp.use_mask_from_library(
        rig_name=third.name, effect_id="IMPORTED_MASK", source_kind="GREASE_PENCIL", source_name=canvas.name,
    ) == {"FINISHED"}
    assert third in gpb.gp_mask_users(canvas)
    assert third.fbp_gp_mask_canvas == canvas
    assert third.fbp_imported_mask_source_type == "GREASE_PENCIL"

    # Timeline: the keys of a mask used by a selected layer are listed.
    drawing_frames = gpb.gp_mask_timeline_frames(bpy.context.scene, [tall])
    assert drawing_frames and 1 in drawing_frames, drawing_frames
    # Save and reopen: the borrowing layer's raster is generated again.
    blend = workdir / "shared.blend"
    tall_name, canvas_name = tall.name, canvas.name
    bpy.ops.wm.save_as_mainfile(filepath=str(blend))
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    if bpy.app.background:
        # The load handler is interactive only; run it as a UI session would.
        gpb.fbp_gp_load_post(None)
    pump(2.0)
    tall = bpy.data.objects[tall_name]
    canvas = bpy.data.objects[canvas_name]
    gpb.refresh_gp_mask(canvas, force=True, scene=bpy.context.scene)
    tall_slot = gpb.gp_mask_slot_contract(next(e for e, c, _s in gpb.gp_mask_assignments(tall) if c == canvas))
    tall_plane = tall.fbp_plane_target
    drawn = mask_value(tall, tall_slot, inside)
    empty = mask_value(tall, tall_slot, tall_plane.matrix_world @ Vector((0.0, gpb._plane_bounds(tall)[3] * 0.9, 0.0)))
    assert abs(drawn - empty) > 0.5, ("reopened", drawn, empty)
    print("GP mask shared regression passed")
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
