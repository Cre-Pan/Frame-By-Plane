"""Rotate Canvas and Layer Navigator: math, camera reset, rows and hit testing.

    blender -b --factory-startup --python-exit-code 1 \
        --python better_grease_pencil/tests/canvas_tools_regression.py

The modal parts run with real events in canvas_tools_interactive.py.
"""

import importlib
import math
import os
import sys
import traceback

import addon_utils
import bpy
from mathutils import Euler, Quaternion, Vector

PACKAGE = os.environ.get("BGP_TEST_PACKAGE", "bl_ext.user_default.better_grease_pencil")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
assert PACKAGE in bpy.context.preferences.addons, "Better Grease Pencil is not installed"
canvas = importlib.import_module(f"{PACKAGE}.canvas_tools")

FAILURES = []


def _check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def _close(a, b, tol=1.0e-5):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def case_angles():
    _check("unwrap keeps small turns", math.isclose(canvas.unwrap(math.radians(10)), math.radians(10)))
    _check("unwrap crosses -180/180", math.isclose(canvas.unwrap(math.radians(350)), math.radians(-10), abs_tol=1e-9))
    _check("snap to 15 degrees", math.isclose(canvas.snapped(math.radians(22), True), math.radians(15)))
    _check("no snap without Shift", math.isclose(canvas.snapped(0.3, False), 0.3))


def _screen_up(rotation):
    """World direction that points up on screen for a view rotation."""
    return rotation @ Vector((0.0, 1.0, 0.0))


def case_view_roll():
    front = Euler((math.radians(90), 0.0, 0.0)).to_quaternion()  # looking at -Y... front view
    rolled = canvas.rolled_view(front, math.radians(30))
    forward_before = front @ Vector((0, 0, -1))
    forward_after = rolled @ Vector((0, 0, -1))
    _check("roll keeps the view direction", _close(forward_before, forward_after))
    # The drawing turns counter-clockwise: world up now points 30 degrees to the right of screen up.
    up_world = Vector((0.0, 0.0, 1.0))
    screen_x = (rolled @ Vector((1, 0, 0))).dot(up_world)
    screen_y = (rolled @ Vector((0, 1, 0))).dot(up_world)
    angle = math.degrees(math.atan2(screen_y, screen_x))
    _check("content turns counter-clockwise", math.isclose(angle, 120.0, abs_tol=1e-3), angle)
    level = canvas.level_view(rolled)
    _check("level view removes the roll", _close(_screen_up(level), _screen_up(front)), (_screen_up(level), _screen_up(front)))
    _check("level view keeps the direction", _close(level @ Vector((0, 0, -1)), forward_before))
    top = Quaternion()
    level_top = canvas.level_view(canvas.rolled_view(top, 0.7))
    _check("top view levels to +Y up", _close(_screen_up(level_top), (0, 1, 0)), _screen_up(level_top))


def case_camera_roll_and_reset():
    bpy.ops.wm.read_homefile(use_empty=True)
    scene = bpy.context.scene
    data = bpy.data.cameras.new("Cam")
    camera = bpy.data.objects.new("Cam", data)
    scene.collection.objects.link(camera)
    camera.location = (1.0, -5.0, 2.0)
    camera.rotation_euler = (math.radians(80), 0.0, math.radians(10))
    bpy.context.view_layer.update()
    before = camera.matrix_world.copy()
    camera.matrix_world = canvas.rolled_camera(before, math.radians(40))
    camera[canvas.CAMERA_ROLL_PROPERTY] = math.radians(40)
    bpy.context.view_layer.update()
    _check("camera stays in place", _close(camera.matrix_world.to_translation(), before.to_translation()))
    forward = lambda m: (m.to_3x3() @ Vector((0, 0, -1))).normalized()
    _check("camera keeps its direction", _close(forward(camera.matrix_world), forward(before)))
    _check("camera is turned", not _close(camera.matrix_world.col[1], before.col[1], 1e-3))
    moved = canvas.reset_camera_roll(camera)
    bpy.context.view_layer.update()
    _check("reset turns the camera back", moved and all(_close(camera.matrix_world[i], before[i], 1e-4) for i in range(4)))
    _check("reset clears the stored roll", canvas.CAMERA_ROLL_PROPERTY not in camera)
    _check("second reset does nothing", canvas.reset_camera_roll(camera) is False)


def _gp():
    data = bpy.data.grease_pencils.new("Nav")
    bottom = data.layers.new("Bottom")
    group = data.layer_groups.new("Group")
    inner = data.layers.new("Inner", layer_group=group)
    top = data.layers.new("Top")
    return data, bottom, group, inner, top


def case_navigator_rows():
    data, bottom, group, inner, top = _gp()
    rows = canvas.navigator_rows(data)
    names = [(node.name, depth, is_group) for node, depth, is_group in rows]
    _check("rows topmost first, groups nested",
           names == [("Top", 0, False), ("Group", 0, True), ("Inner", 1, False), ("Bottom", 0, False)], names)


def case_navigator_layout():
    data, bottom, group, inner, top = _gp()
    rows = canvas.navigator_rows(data)
    layout = canvas.NavigatorLayout(rows, inner, 500, 400, 1000, 800, 1.0)
    x0, y0, x1, y1 = layout.row_rect(2)
    _check("active row under the cursor", y0 <= 400 <= y1 and x0 <= 500 <= x1, (x0, y0, x1, y1))
    index, part = layout.hit(500, 400)
    _check("hit the active row", (index, part) == (2, "ROW"), (index, part))
    ex = layout.eye_rect(0)
    index, part = layout.hit((ex[0] + ex[2]) / 2, (ex[1] + ex[3]) / 2)
    _check("hit the eye", (index, part) == (0, "EYE"), (index, part))
    lk = layout.lock_rect(3)
    index, part = layout.hit((lk[0] + lk[2]) / 2, (lk[1] + lk[3]) / 2)
    _check("hit the lock", (index, part) == (3, "LOCK"), (index, part))
    _check("outside", layout.hit(5, 5)[0] is None)
    corner = canvas.NavigatorLayout(rows, top, 2, 795, 1000, 800, 1.0)
    _check("list stays inside the region", corner.left >= 0 and corner.top <= 800, (corner.left, corner.top))
    low = canvas.NavigatorLayout(rows, bottom, 500, 5, 1000, 800, 1.0)
    _check("list stays above the bottom", low.row_rect(len(rows) - 1)[1] >= 0, low.row_rect(len(rows) - 1))


def case_registration():
    for name in ("VIEW3D_OT_bgp_rotate_canvas", "VIEW3D_OT_bgp_reset_canvas_rotation", "GREASE_PENCIL_OT_bgp_layer_navigator"):
        _check(f"registered: {name}", hasattr(bpy.types, name))
    funcs = getattr(bpy.types.VIEW3D_MT_view.draw, "_draw_funcs", ())
    _check("View menu entry", any(getattr(f, "__name__", "") == "draw_view_menu" for f in funcs))
    prefs = bpy.context.preferences.addons[PACKAGE].preferences
    _check("preferences switches", prefs.canvas_rotate_enabled and prefs.layer_navigator_enabled)


def case_translations():
    i18n = importlib.import_module(f"{PACKAGE}._shared.i18n")
    catalog = i18n._catalog("it")
    for english in ("Rotate Canvas", "Reset Canvas Rotation", "Layer Navigator"):
        _check(f"translation: {english}", catalog.get(("*", english)) not in (None, english))


def main():
    for case in (
        case_angles,
        case_view_roll,
        case_camera_roll_and_reset,
        case_navigator_rows,
        case_navigator_layout,
        case_registration,
        case_translations,
    ):
        try:
            case()
        except Exception:
            traceback.print_exc()
            _check(case.__name__, False)
    if FAILURES:
        print("FAILED:", FAILURES, flush=True)
        sys.exit(1)
    print("Better Grease Pencil canvas tools regression passed", flush=True)


main()
