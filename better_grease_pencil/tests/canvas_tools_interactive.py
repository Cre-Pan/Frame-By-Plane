"""Rotate Canvas and Layer Navigator driven by real mouse and keyboard input.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl --python better_grease_pencil/tests/canvas_tools_interactive.py

Input goes through the X server (XTest): Linux, X11 and a window (Xvfb).
Blender exits with code 1 when a check fails.
"""

import ctypes
import importlib
import math
import os
import sys
import traceback

import addon_utils
import bpy
from mathutils import Vector

PACKAGE = os.environ.get("BGP_TEST_PACKAGE", "bl_ext.user_default.better_grease_pencil")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
canvas = importlib.import_module(f"{PACKAGE}.canvas_tools")

_X11 = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X11.XOpenDisplay.restype = ctypes.c_void_p
_X11.XStringToKeysym.restype = ctypes.c_ulong
_X11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
_DISPLAY = ctypes.c_void_p(_X11.XOpenDisplay(None))

FAILS = []


def check(name, ok, detail=""):
    print("BGPTEST", "PASS" if ok else "FAIL", name, "" if ok else detail, flush=True)
    if not ok:
        FAILS.append(name)


def _flush():
    _X11.XFlush(_DISPLAY)


def view3d():
    window = bpy.context.window_manager.windows[0]
    area = max((a for a in window.screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == "WINDOW")
    return window, area, region


def override():
    window, area, region = view3d()
    return bpy.context.temp_override(window=window, area=area, region=region, screen=window.screen)


def move(x, y):
    window, _area, region = view3d()
    sx, sy = int(window.x + region.x + x), int(window.height - (region.y + y))
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, sx, sy, 0)
    _flush()


def button(number, press):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, number, 1 if press else 0, 0)
    _flush()


def key(name, press):
    code = _X11.XKeysymToKeycode(_DISPLAY, _X11.XStringToKeysym(name.encode()))
    _XTEST.XTestFakeKeyEvent(_DISPLAY, code, 1 if press else 0, 0)
    _flush()


def rv3d():
    _window, area, _region = view3d()
    return area.spaces.active.region_3d


def roll_degrees(before, after):
    """How far the drawing turned on screen (counter-clockwise positive)."""
    relative = before.inverted() @ after
    x_axis = relative @ Vector((1.0, 0.0, 0.0))
    return -math.degrees(math.atan2(x_axis.y, x_axis.x))


def arc_drag(center, radius, start_deg, end_deg, finish, steps=12, shift=False):
    cx, cy = center
    pos = lambda deg: (cx + radius * math.cos(math.radians(deg)), cy + radius * math.sin(math.radians(deg)))
    move(*pos(start_deg))
    yield 0.2
    key("Control_L", True)
    key("Alt_L", True)
    yield 0.1
    button(2, True)
    yield 0.2
    key("Control_L", False)
    key("Alt_L", False)
    if shift:
        key("Shift_L", True)
    for i in range(1, steps + 1):
        move(*pos(start_deg + (end_deg - start_deg) * i / steps))
        yield 0.05
    yield 0.2
    if finish == "release":
        button(2, False)
    else:
        key("Escape", True)
        key("Escape", False)
        yield 0.1
        button(2, False)
    yield 0.2
    if shift:
        key("Shift_L", False)
    yield 0.4


def setup():
    with override():
        bpy.ops.object.grease_pencil_add(type="EMPTY")
    obj = bpy.context.view_layer.objects.active
    data = obj.data
    for name in ("Bottom", "Middle", "Top"):
        data.layers.new(name)
    data.layers.active = data.layers["Top"]
    with override():
        bpy.ops.object.mode_set(mode="PAINT_GREASE_PENCIL")
    r = rv3d()
    r.view_perspective = "PERSP"
    yield 0.5
    return data


def case_rotate(_data):
    _window, _area, region = view3d()
    center = (region.width / 2, region.height / 2)
    before = rv3d().view_rotation.copy()
    yield from arc_drag(center, 200, 0, 90, "release")
    turned = roll_degrees(before, rv3d().view_rotation)
    check("rotate: drawing follows the mouse (90°)", abs(turned - 90) < 6, turned)
    forward_before = before @ Vector((0, 0, -1))
    check("rotate: same view direction", (rv3d().view_rotation @ Vector((0, 0, -1)) - forward_before).length < 1e-3)

    after = rv3d().view_rotation.copy()
    yield from arc_drag(center, 200, 0, 40, "escape")
    check("rotate: Esc puts the view back", abs(roll_degrees(after, rv3d().view_rotation)) < 0.5,
          roll_degrees(after, rv3d().view_rotation))

    yield from arc_drag(center, 200, 0, 22, "release", shift=True)
    snapped = roll_degrees(after, rv3d().view_rotation)
    check("rotate: Shift snaps to 15°", abs(snapped - 15) < 0.5 or abs(snapped - 30) < 0.5, snapped)

    with override():
        bpy.ops.view3d.bgp_reset_canvas_rotation()
    up = rv3d().view_rotation @ Vector((0, 1, 0))
    right = rv3d().view_rotation @ Vector((1, 0, 0))
    check("reset: world up is up on screen", abs(right.z) < 1e-4 and up.z > 0, (right.z, up.z))


def case_camera(_data):
    scene = bpy.context.scene
    camera = scene.camera
    if camera is None:
        cam_data = bpy.data.cameras.new("Cam")
        camera = bpy.data.objects.new("Cam", cam_data)
        scene.collection.objects.link(camera)
        scene.camera = camera
    rv3d().view_perspective = "CAMERA"
    yield 0.3
    before = camera.matrix_world.copy()
    _window, _area, region = view3d()
    yield from arc_drag((region.width / 2, region.height / 2), 200, 0, 45, "release")
    stored = math.degrees(float(camera.get(canvas.CAMERA_ROLL_PROPERTY, 0.0)))
    check("camera: turned and remembered", abs(stored - 45) < 6, stored)
    check("camera: location kept", (camera.matrix_world.to_translation() - before.to_translation()).length < 1e-4)
    with override():
        bpy.ops.view3d.bgp_reset_canvas_rotation()
    bpy.context.view_layer.update()
    check("camera: reset brings it back",
          all((camera.matrix_world.col[i] - before.col[i]).length < 1e-3 for i in range(4)))
    rv3d().view_perspective = "PERSP"
    yield 0.3


def _layout(data, mouse):
    _window, _area, region = view3d()
    return canvas.NavigatorLayout(
        canvas.navigator_rows(data), data.layers.active, mouse[0], mouse[1],
        region.width, region.height, bpy.context.preferences.system.ui_scale,
    )


def _center(rect):
    return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2


def case_navigator(data):
    _window, _area, region = view3d()
    mouse = (region.width / 2, region.height / 2)
    move(*mouse)
    yield 0.3
    layout = _layout(data, mouse)
    key("y", True)
    yield 0.4
    target = next(i for i, row in enumerate(layout.rows) if row[0].name == "Bottom")
    move(*_center(layout.row_rect(target)))
    yield 0.3
    shot = os.environ.get("BGP_TEST_SCREENSHOT")
    if shot:
        # ImageMagick reads the X screen (Blender's own screenshot is black under Xvfb).
        import subprocess

        subprocess.run(["import", "-window", "root", shot], check=False)
    key("y", False)
    yield 0.4
    check("navigator: release over a layer makes it active", data.layers.active.name == "Bottom", data.layers.active.name)

    move(*mouse)
    yield 0.3
    layout = _layout(data, mouse)
    top = next(i for i, row in enumerate(layout.rows) if row[0].name == "Top")
    key("y", True)
    yield 0.4
    eye = _center(layout.eye_rect(top))
    move(*eye)
    yield 0.2
    button(1, True)
    yield 0.1
    button(1, False)
    yield 0.2
    lock = _center(layout.lock_rect(top))
    move(*lock)
    yield 0.2
    button(1, True)
    yield 0.1
    button(1, False)
    yield 0.2
    move(*mouse)
    yield 0.2
    key("y", False)
    yield 0.4
    layer = data.layers["Top"]
    check("navigator: dot hides the layer", layer.hide)
    check("navigator: square locks the layer", layer.lock)
    check("navigator: clicks keep the active layer", data.layers.active.name == "Bottom", data.layers.active.name)

    # A quick tap opens Blender's menu and changes nothing.
    move(*mouse)
    yield 0.2
    key("y", True)
    key("y", False)
    yield 0.5
    key("Escape", True)
    key("Escape", False)
    yield 0.3
    check("navigator: quick tap keeps the active layer", data.layers.active.name == "Bottom")


def run_all():
    # Close the splash screen.
    move(10, 10)
    yield 0.5
    key("Escape", True)
    key("Escape", False)
    yield 0.5
    data = yield from setup()
    for case in (case_rotate, case_camera, case_navigator):
        print("BGPTEST case", case.__name__, flush=True)
        try:
            yield from case(data)
        except Exception:
            traceback.print_exc()
            FAILS.append(case.__name__ + " (error)")


def main():
    steps = run_all()

    def tick():
        try:
            return next(steps)
        except StopIteration:
            pass
        except Exception:
            traceback.print_exc()
            FAILS.append("runner")
        print("BGPTEST canvas tools interactive:", "FAIL " + str(FAILS) if FAILS else "PASS", flush=True)
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5)


main()
