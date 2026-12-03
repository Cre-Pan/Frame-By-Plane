"""Image Editor shape tools and pixel selection, with real input.

Draws shapes, selects, copies, pastes, duplicates, moves and deletes pixels
in the Image Editor (Paint mode) through the X server (XTest), and checks
the pixels, Ctrl+Z and Redo. Linux and X11 only (Xvfb without a display):

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl --python tests/image_paint_tools_regression.py

``FBP_IMAGE_CASES=shapes,select`` runs only some cases. Blender exits with
code 1 when a check fails.
"""

from __future__ import annotations

import ctypes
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
if not INSTALLED_PACKAGE:
    addon.register()


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


editing = module("image_editing")
selection = module("image_selection")
shapes = module("image_shape_tools")

# -- real input through XTest -----------------------------------------------------

_X11 = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X11.XOpenDisplay.restype = ctypes.c_void_p
_X11.XStringToKeysym.restype = ctypes.c_ulong
_X11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
_DISPLAY = ctypes.c_void_p(_X11.XOpenDisplay(None))


def _flush():
    _X11.XFlush(_DISPLAY)


def x_move(x, y):
    window = bpy.context.window_manager.windows[0]
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, int(window.x + x), int(window.height - y), 0)
    _flush()


def x_button(number, press):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, number, 1 if press else 0, 0)
    _flush()


def x_key(name, press):
    code = _X11.XKeysymToKeycode(_DISPLAY, _X11.XStringToKeysym(name.encode()))
    _XTEST.XTestFakeKeyEvent(_DISPLAY, code, 1 if press else 0, 0)
    _flush()


def tap(key, modifiers=()):
    for modifier in modifiers:
        x_key(modifier, True)
    x_key(key, True)
    x_key(key, False)
    for modifier in reversed(modifiers):
        x_key(modifier, False)


# -- helpers -----------------------------------------------------------------------

FAILS = []
IMAGE_SIZE = 256


def log(*args):
    print("FBPTEST", *args, flush=True)


def check(name, ok, detail=""):
    print("FBPTEST", "PASS" if ok else "FAIL", name, "" if ok else detail, flush=True)
    if not ok:
        FAILS.append(name)


def editor():
    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == "WINDOW")
    return window, area, region


def override():
    window, area, region = editor()
    return bpy.context.temp_override(window=window, area=area, region=region, screen=window.screen)


def image():
    return editor()[1].spaces.active.image


def to_region(px, py):
    _window, _area, region = editor()
    return editing.ViewMapping(region, image()).to_region(px, py)


def move_px(px, py):
    """Move the pointer onto an image pixel position."""
    _window, _area, region = editor()
    x, y = to_region(px, py)
    x_move(region.x + x, region.y + y)


def drag_px(a, b, steps=10, hold=0.0):
    move_px(a[0] - 2, a[1])
    yield 0.1
    move_px(*a)
    yield 0.1
    x_button(1, True)
    yield 0.1
    for i in range(1, steps + 1):
        move_px(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
        yield 0.04
    yield 0.1 + hold
    x_button(1, False)
    yield 0.5


def path_px(points, hold=0.0):
    move_px(*points[0])
    yield 0.1
    x_button(1, True)
    yield 0.1
    for point in points[1:]:
        move_px(*point)
        yield 0.02
    yield 0.1 + hold
    x_button(1, False)
    yield 0.6


def pixel(px, py):
    values = editing.read_pixels(image())
    return tuple(round(float(v), 2) for v in values[int(py), int(px)])


def pixels():
    return editing.read_pixels(image()).copy()


def same(a, b, tolerance=0.02):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def set_tool(idname):
    with override():
        bpy.ops.wm.tool_set_by_id(name=idname, space_type="IMAGE_EDITOR")


RED = (1.0, 0.0, 0.0, 1.0)
WHITE = (1.0, 1.0, 1.0, 1.0)
BLUE = (0.0, 0.0, 1.0, 1.0)


def setup():
    window, area, region = editor()
    area.type = "IMAGE_EDITOR"
    yield 0.5
    window, area, region = editor()
    space = area.spaces.active
    img = bpy.data.images.new("FBP Paint Test", IMAGE_SIZE, IMAGE_SIZE, alpha=True)
    img.generated_color = (1.0, 1.0, 1.0, 1.0)
    space.image = img
    space.ui_mode = "PAINT"
    yield 0.5
    with override():
        bpy.ops.image.view_all(fit_view=True)
    paint = bpy.context.tool_settings.image_paint
    unified = paint.unified_paint_settings
    unified.color = (1.0, 0.0, 0.0)
    if paint.brush is not None:
        paint.brush.color = (1.0, 0.0, 0.0)
    yield 0.8


def warm_up():
    move_px(IMAGE_SIZE + 40, IMAGE_SIZE / 2)
    yield 0.2
    x_button(3, True)
    x_button(3, False)
    yield 0.4
    tap("Escape")
    yield 0.3


def undo_key():
    tap("z", ("Control_L",))


def redo_key():
    tap("z", ("Control_L", "Shift_L"))


# -- cases ------------------------------------------------------------------------------


def case_shapes():
    settings = bpy.context.scene.fbp_image_shape_tool
    settings.line_width = 4.0
    settings.fill = True
    settings.fill_color = (0.0, 0.0, 1.0)
    settings.stroke = True
    settings.opacity = 1.0
    set_tool(shapes.TOOL_IDS["RECT"])
    yield 0.4
    before = pixels()
    yield from drag_px((40, 40), (120, 100))
    check("rectangle: fill inside", same(pixel(80, 70), BLUE), pixel(80, 70))
    check("rectangle: outline on its side", same(pixel(40, 70), RED), pixel(40, 70))
    check("rectangle: outside untouched", same(pixel(20, 20), WHITE), pixel(20, 20))
    undo_key()
    yield 1.0
    check("rectangle: Ctrl+Z gives the image back", same(pixel(80, 70), WHITE) and same(pixel(40, 70), WHITE), (pixel(80, 70), pixel(40, 70)))
    check("rectangle: Ctrl+Z restores every pixel", float(abs(pixels() - before).max()) < 1.0e-3)
    redo_key()
    yield 1.0
    check("rectangle: Redo paints it again", same(pixel(80, 70), BLUE), pixel(80, 70))

    settings.fill = False
    set_tool(shapes.TOOL_IDS["ELLIPSE"])
    yield 0.4
    yield from drag_px((140, 140), (220, 220))
    check("ellipse: outline at its left", same(pixel(141, 180), RED, 0.3), pixel(141, 180))
    check("ellipse: no fill inside", same(pixel(180, 180), WHITE), pixel(180, 180))

    set_tool(shapes.TOOL_IDS["LINE"])
    yield 0.4
    yield from drag_px((20, 230), (120, 230))
    check("line: painted", same(pixel(70, 230), RED), pixel(70, 230))

    # Quick Shape: a rough circle, the cursor kept still at the end.
    import math
    set_tool(shapes.TOOL_IDS["QUICK"])
    yield 0.4
    circle = [(70 + 40 * math.cos(t / 30 * 2 * math.pi) + (6 if t % 3 == 0 else -3), 170 + 40 * math.sin(t / 30 * 2 * math.pi)) for t in range(31)]
    before = pixels()
    yield from path_px(circle, hold=1.0)
    after = pixels()
    changed = abs(after - before).max(axis=2) > 0.1
    import numpy as np
    ys, xs = np.nonzero(changed)
    if len(xs):
        radii = np.hypot(xs + 0.5 - 70, ys + 0.5 - 170)
        spread = float(radii.max() - radii.min())
    else:
        spread = 999.0
    check("quick shape: the free hand circle becomes an ellipse", shapes.LAST_RESULT.get("shape") == "ELLIPSE", shapes.LAST_RESULT)
    check("quick shape: painted around the circle", len(xs) > 0 and spread < 20.0, spread)
    settings.fill = True


def case_select():
    # A red square to copy (above the brush asset shelf at the bottom).
    img = image()
    data = pixels()
    data[:] = WHITE
    data[80:120, 20:60] = RED
    editing.write_pixels(img, data)
    with override():
        bpy.ops.image.invert(invert_r=False, invert_g=False, invert_b=False, invert_a=False)
    yield 0.5
    set_tool("fbp.image_select_box")
    yield 0.4
    yield from drag_px((20, 80), (60, 120))
    check("select box: a selection", bool(selection._SELECTION.get("ops")))
    move_px(40, 100)
    yield 0.2
    tap("c", ("Control_L",))
    yield 0.5
    copied = selection._CLIPBOARD.get("pixels")
    check("copy: pixels on the clipboard", copied is not None and copied.shape[:2] == (40, 40), None if copied is None else copied.shape)
    tap("v", ("Control_L",))
    yield 0.4
    for step in range(1, 9):
        move_px(40 + 100 * step / 8, 100)
        yield 0.05
    yield 0.3
    tap("Return")
    yield 0.8
    check("paste: copied pixels placed", same(pixel(140, 100), RED), pixel(140, 100))
    check("paste: the original stays", same(pixel(40, 100), RED), pixel(40, 100))
    undo_key()
    yield 1.0
    check("paste: Ctrl+Z removes it", same(pixel(140, 100), WHITE), pixel(140, 100))

    # Select the original again, then move it (G).
    yield from drag_px((20, 80), (60, 120))
    move_px(40, 100)
    yield 0.2
    tap("g")
    yield 0.4
    for step in range(1, 9):
        move_px(40, 100 + 100 * step / 8)
        yield 0.05
    yield 0.3
    x_button(1, True)
    x_button(1, False)
    yield 0.8
    check("move: pixels moved", same(pixel(40, 200), RED), pixel(40, 200))
    check("move: the old place is cleared", pixel(40, 100)[3] < 0.05, pixel(40, 100))
    undo_key()
    yield 1.0
    check("move: Ctrl+Z puts them back", same(pixel(40, 100), RED) and same(pixel(40, 200), WHITE), (pixel(40, 100), pixel(40, 200)))

    # Duplicate (Shift+D): Esc cancels, a click places it; then Delete.
    yield from drag_px((20, 80), (60, 120))
    move_px(40, 100)
    yield 0.2
    tap("d", ("Shift_L",))
    yield 0.4
    move_px(140, 180)
    yield 0.3
    tap("Escape")
    yield 0.6
    check("duplicate: Esc leaves the image as it was", same(pixel(140, 180), WHITE) and same(pixel(40, 100), RED))
    move_px(40, 100)
    yield 0.2
    tap("d", ("Shift_L",))
    yield 0.4
    for step in range(1, 9):
        move_px(40 + 160 * step / 8, 100)
        yield 0.05
    yield 0.3
    x_button(1, True)
    x_button(1, False)
    yield 0.8
    check("duplicate: copy placed", same(pixel(200, 100), RED) and same(pixel(40, 100), RED), (pixel(200, 100), pixel(40, 100)))
    tap("Delete")
    yield 0.8
    check("delete: selected pixels cleared", pixel(200, 100)[3] < 0.05 and same(pixel(40, 100), RED), (pixel(200, 100), pixel(40, 100)))
    undo_key()
    yield 1.0
    check("delete: Ctrl+Z brings them back", same(pixel(200, 100), RED), pixel(200, 100))
    tap("a", ("Alt_L",))
    yield 0.4
    check("Alt+A: deselects", not selection._SELECTION)
    tap("a", ("Control_L",))
    yield 0.4
    check("Ctrl+A: selects all", bool(selection._SELECTION))
    tap("a", ("Alt_L",))
    yield 0.3

    # Ctrl+Shift+V: the system clipboard (the red square copied above),
    # centered under the cursor. Blender has no image clipboard on X11.
    with override():
        system_clipboard = bpy.ops.image.clipboard_paste.poll()
    if not system_clipboard:
        log("system paste: skipped, no image clipboard on this platform")
        return
    names = {img.name for img in bpy.data.images}
    move_px(200, 200)
    yield 0.2
    tap("v", ("Control_L", "Shift_L"))
    yield 0.6
    tap("Return")
    yield 0.8
    check("system paste: pixels placed under the cursor", same(pixel(200, 200), RED, 0.05), pixel(200, 200))
    check("system paste: no image left behind", {img.name for img in bpy.data.images} == names)
    check("system paste: the editor keeps its image", image() is not None and image().name == "FBP Paint Test")


def case_gizmo():
    img = image()
    data = pixels()
    data[:] = WHITE
    data[80:120, 20:60] = RED
    editing.write_pixels(img, data)
    with override():
        bpy.ops.image.invert(invert_r=False, invert_g=False, invert_b=False, invert_a=False)
    yield 0.5
    set_tool("fbp.image_select_box")
    yield 0.4
    yield from drag_px((20, 80), (60, 120))
    check("gizmo: a selection", selection.selection_box(selection._SELECTION) == (20, 80, 60, 120), selection._SELECTION.get("box"))

    # Drag inside: move.
    yield from drag_px((40, 100), (40, 160))
    check("gizmo move: pixels moved", same(pixel(40, 160), RED) and pixel(40, 90)[3] < 0.05, (pixel(40, 160), pixel(40, 90)))
    undo_key()
    yield 1.0
    check("gizmo move: Ctrl+Z puts them back", same(pixel(40, 100), RED) and same(pixel(40, 160), WHITE))
    yield from drag_px((20, 80), (60, 120))

    # The NE corner handle: twice as big, the SW corner stays.
    yield from drag_px((60, 120), (100, 160))
    check("gizmo scale: grown to the new corner", same(pixel(95, 155), RED) and same(pixel(25, 85), RED), (pixel(95, 155), pixel(25, 85)))
    check("gizmo scale: the selection follows", selection.selection_box(selection._SELECTION) == (20, 80, 100, 160), selection._SELECTION.get("box"))
    undo_key()
    yield 1.0
    check("gizmo scale: Ctrl+Z restores the square", same(pixel(95, 155), WHITE) and same(pixel(40, 100), RED))

    # Rotate a 40 x 10 bar by 90 degrees with the round handle.
    data = pixels()
    data[:] = WHITE
    data[95:105, 100:140] = RED
    editing.write_pixels(img, data)
    with override():
        bpy.ops.image.invert(invert_r=False, invert_g=False, invert_b=False, invert_a=False)
    yield 0.5
    tap("d", ("Control_L",))
    yield 0.4
    yield from drag_px((100, 95), (140, 105))
    _window, _area, region = editor()
    mapping = editing.ViewMapping(region, image())
    handle = selection.gizmo_handles((100, 95, 140, 105), mapping)["ROTATE"]
    start = mapping.to_pixel(*handle)
    yield from drag_px(start, (120 - (start[1] - 100), 100), steps=16)
    check("gizmo rotate: the bar stands up", same(pixel(120, 115), RED, 0.1) and pixel(135, 100)[3] < 0.05, (pixel(120, 115), pixel(135, 100)))

    # X clears with a Select tool, Ctrl+D deselects.
    move_px(120, 100)
    yield 0.2
    tap("x")
    yield 0.8
    check("X: clears the selected pixels", pixel(120, 115)[3] < 0.05, pixel(120, 115))
    tap("d", ("Control_L",))
    yield 0.4
    check("Ctrl+D: deselects", not selection._SELECTION)


def case_sequence():
    folder = Path(tempfile.mkdtemp(prefix="fbp_image_tools_"))
    for frame in (1, 2, 3):
        img = bpy.data.images.new(f"frame{frame}", 64, 64, alpha=True)
        img.generated_color = (1.0, 1.0, 1.0, 1.0)
        img.filepath_raw = str(folder / f"f_{frame:04d}.png")
        img.file_format = "PNG"
        img.save()
        bpy.data.images.remove(img)
    sequence = bpy.data.images.load(str(folder / "f_0001.png"))
    sequence.source = "SEQUENCE"
    window, area, region = editor()
    space = area.spaces.active
    space.image = sequence
    space.image_user.frame_duration = 3
    space.image_user.use_auto_refresh = True
    bpy.context.scene.frame_set(2)
    yield 0.6
    with override():
        bpy.ops.image.view_all(fit_view=True)
    yield 0.6
    settings = bpy.context.scene.fbp_image_shape_tool
    settings.fill = True
    settings.fill_color = (0.0, 0.0, 1.0)
    set_tool(shapes.TOOL_IDS["RECT"])
    yield 0.4
    yield from drag_px((10, 10), (50, 50))
    check("sequence: frame 2 painted", same(pixel(30, 30), BLUE), pixel(30, 30))
    with override():
        bpy.ops.image.save_sequence()
    yield 0.4
    import numpy as np
    for frame in (1, 2, 3):
        probe = bpy.data.images.load(str(folder / f"f_{frame:04d}.png"), check_existing=False)
        values = np.empty(64 * 64 * 4, dtype=np.float32)
        probe.pixels.foreach_get(values)
        blue = values.reshape(64, 64, 4)[30, 30, 2] > 0.9 and values.reshape(64, 64, 4)[30, 30, 0] < 0.1
        check(f"sequence: file of frame {frame} {'painted' if frame == 2 else 'untouched'}", blue == (frame == 2))
        bpy.data.images.remove(probe)


CASES = (
    ("shapes", case_shapes),
    ("select", case_select),
    ("gizmo", case_gizmo),
    ("sequence", case_sequence),
)


def run_all():
    wanted = {name.strip() for name in os.environ.get("FBP_IMAGE_CASES", "").split(",") if name.strip()}
    yield from setup()
    yield from warm_up()
    for name, case in CASES:
        if wanted and name not in wanted:
            continue
        log("case", name)
        try:
            yield from case()
        except Exception:
            traceback.print_exc()
            FAILS.append(name + " (error)")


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
        if FAILS:
            log("image paint tools: FAIL", FAILS)
        else:
            log("image paint tools: PASS")
        sys.stdout.flush()
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5)


main()
