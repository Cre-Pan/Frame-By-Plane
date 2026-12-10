"""Better Grease Pencil: Undo/Redo of the interactive tools, driven by real mouse and keyboard input.

Each case draws, drags or presses keys in the 3D Viewport, then checks that
Ctrl+Z and Redo give back exactly what the user expects:

- pen: one Undo step per click, never a line without the brush's style.
- shape_gizmo: shape tool, Shape Gizmo drags, a cancelled drag, header fields.
- line_bend: a line bent with the gizmo leaves the next line straight.
- quick_shape: two steps (the stroke, then the shape); Automerge survives Undo.
- puppet: pins, a drag is one Undo step, picking a pin is none, Esc, the wheel, Alt+click,
  Ctrl+click (locked pins), G and R, A and Alt+A, New Keyframe (with pins per keyframe),
  In-betweens, Edit Mode.

The input goes through the X server (XTest), so the test needs Linux, X11 and
a window; use Xvfb when there is no display. Vulkan needs a GPU: use OpenGL.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl \\
        --python better_grease_pencil/tests/interactive_regression.py

BGP_UNDO_CASES=pen,quick_shape runs only those cases. Blender exits with code 1
when a check fails.
"""

import ctypes
import math
import importlib
import os
import sys
import traceback

import bpy
from mathutils import Matrix, Vector


# Better Grease Pencil installed as an extension (see tests/README.md).
INSTALLED_PACKAGE = True
PACKAGE_NAME = os.environ.get("BGP_TEST_PACKAGE", "bl_ext.user_default.better_grease_pencil")
import addon_utils  # noqa: E402

addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
addon = importlib.import_module(PACKAGE_NAME)
bpy.context.preferences.edit.use_global_undo = True


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


# -- real input through XTest -----------------------------------------------------

_X11 = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X11.XOpenDisplay.restype = ctypes.c_void_p
_X11.XStringToKeysym.restype = ctypes.c_ulong
_X11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
_DISPLAY = ctypes.c_void_p(_X11.XOpenDisplay(None))


def _flush():
    _X11.XFlush(_DISPLAY)


def _window_xy(x, y):
    """Blender window coordinates (origin bottom left) to the screen's."""
    window = bpy.context.window_manager.windows[0]
    return int(window.x + x), int(window.height - y)


def x_move(x, y):
    sx, sy = _window_xy(x, y)
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, sx, sy, 0)
    _flush()


def x_button(number, press):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, number, 1 if press else 0, 0)
    _flush()


def x_key(name, press):
    code = _X11.XKeysymToKeycode(_DISPLAY, _X11.XStringToKeysym(name.encode()))
    _XTEST.XTestFakeKeyEvent(_DISPLAY, code, 1 if press else 0, 0)
    _flush()


# -- helpers -----------------------------------------------------------------------

FAILS = []


def log(*args):
    print("FBPTEST", *args, flush=True)


def check(name, ok, detail=""):
    print("FBPTEST", "PASS" if ok else "FAIL", name, "" if ok else detail, flush=True)
    if not ok:
        FAILS.append(name)


def view3d():
    window = bpy.context.window_manager.windows[0]
    area = max((a for a in window.screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == "WINDOW")
    return window, area, region


def override():
    window, area, region = view3d()
    return bpy.context.temp_override(window=window, area=area, region=region, screen=window.screen)


def move(x, y):
    """Move the pointer to region coordinates of the 3D Viewport."""
    _window, _area, region = view3d()
    x_move(region.x + x, region.y + y)


def click(x, y):
    move(x - 3, y)
    yield 0.15
    move(x, y)
    yield 0.15
    x_button(1, True)
    yield 0.15
    x_button(1, False)
    yield 0.4


def drag(x0, y0, x1, y1, steps=8):
    move(x0 - 3, y0)
    yield 0.15
    move(x0, y0)
    yield 0.15
    x_button(1, True)
    yield 0.15
    for i in range(1, steps + 1):
        move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
        yield 0.05
    yield 0.2
    x_button(1, False)
    yield 0.6


def tap(key, modifiers=()):
    for modifier in modifiers:
        x_key(modifier, True)
    x_key(key, True)
    x_key(key, False)
    for modifier in reversed(modifiers):
        x_key(modifier, False)


def undo():
    with override():
        bpy.ops.ed.undo()


def redo():
    with override():
        bpy.ops.ed.redo()


def push(message):
    with override():
        bpy.ops.ed.undo_push(message=message)


def warm_up():
    # The first click of a new window only activates it (or closes the splash).
    yield from click(30, 30)


def reset_scene():
    with override():
        if bpy.context.mode != "OBJECT" and bpy.ops.object.mode_set.poll():
            bpy.ops.object.mode_set(mode="OBJECT")
    yield 0.3
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for collection in list(bpy.data.collections):
        bpy.data.collections.remove(collection)
    push("Reset")
    yield 0.5


# Grease Pencil.

def gp_draw_setup(tool):
    with override():
        bpy.ops.object.grease_pencil_add(type="EMPTY")
        bpy.context.active_object.name = "GP"
        bpy.ops.view3d.view_axis(type="FRONT")
        bpy.ops.object.mode_set(mode="PAINT_GREASE_PENCIL")
    yield 0.5
    with override():
        bpy.ops.wm.tool_set_by_id(name=tool)
    yield 0.3
    _window, _area, region = view3d()
    for i in range(6):
        move(region.width // 2 + 10 * i, region.height // 2)
        yield 0.1
    yield 0.3


def drawing():
    obj = bpy.data.objects.get("GP")
    layer = obj.data.layers.active if obj is not None else None
    frame = layer.current_frame() if layer is not None else None
    return frame.drawing if frame is not None else None


def strokes():
    """[(points, opacity of the first point)] of the strokes of the drawing."""
    current = drawing()
    if current is None:
        return None
    opacity = current.attributes.get("opacity")
    result = []
    first = 0
    for stroke in current.strokes:
        count = len(stroke.points)
        result.append((count, round(opacity.data[first].value, 3) if opacity else None))
        first += count
    return result


def positions():
    current = drawing()
    if current is None:
        return None
    return [tuple(round(c, 4) for c in item.vector) for item in current.attributes["position"].data]



# -- cases -------------------------------------------------------------------------

def case_pen():
    yield from gp_draw_setup("bgp.gp_pen")
    bpy.context.scene.tool_settings.gpencil_paint.brush.strength = 0.5
    push("Ready")
    yield 0.3
    _window, _area, region = view3d()
    cx, cy = region.width // 2, region.height // 2
    yield from click(cx, cy)
    yield from drag(cx + 120, cy + 40, cx + 180, cy + 90)
    yield from click(cx + 200, cy - 60)
    after = strokes()
    seen = [after]
    for _ in range(3):
        undo()
        yield 0.3
        seen.append(strokes())
    check("pen: each click is one Undo step", [[s[0] for s in item] for item in seen] == [[3], [2], [1], []], seen)
    check("pen: Undo never shows a line without the brush's style", all(s[1] == 0.5 for item in seen for s in item), seen)
    for _ in range(3):
        redo()
        yield 0.3
    check("pen: Redo gives the line back", strokes() == after, strokes())


def _gizmo_part(part_id):
    gizmo = module("shape_gizmo")
    _window, area, region = view3d()
    rv3d = area.spaces.active.region_3d
    with override():
        target = gizmo.read_target(bpy.context, region, rv3d)
        parts = gizmo.layout_parts(target, region, rv3d) if target is not None else []
    for part, kind, data in parts:
        if part == part_id:
            point = (data[0] + data[1]) / 2.0 if kind == "pill" else data[0]
            return float(point.x), float(point.y)
    raise AssertionError(f"gizmo part {part_id} not shown")


def case_shape_gizmo():
    gizmo = module("shape_gizmo")
    yield from gp_draw_setup("bgp.gp_shape_rectangle")
    push("Ready")
    yield 0.3
    _window, _area, region = view3d()
    cx, cy = region.width // 2, region.height // 2
    yield from drag(cx - 150, cy - 100, cx + 150, cy + 100)
    drawn = positions()
    check("shape tool: the drag draws one stroke", len(strokes()) == 1, strokes())
    undo()
    yield 0.3
    check("shape tool: one Ctrl+Z removes it", strokes() == [], strokes())
    redo()
    yield 0.3
    check("shape tool: Redo gives it back", positions() == drawn)

    with override():
        bpy.ops.wm.tool_set_by_id(name="builtin.select_box")
        active_tool = bpy.context.workspace.tools.from_space_view3d_mode(bpy.context.mode, create=False)
    if getattr(active_tool, "idname", "") != "builtin.select_box":
        # Draw mode has Select tools (and so the selection gizmo) from Blender 5.3.
        log("SKIP gizmo on the selection: no Select tools in Draw mode in Blender", bpy.app.version_string)
        return
    bpy.context.scene.bgp_gp_shape_tool.show_gizmo = True
    current = drawing()
    for stroke in current.strokes:
        stroke.select = True
    current.tag_positions_changed()
    push("Select")
    yield 0.6

    before = positions()
    x, y = _gizmo_part(gizmo.CORNER + 2)
    yield from drag(x, y, x + 80, y + 60)
    scaled = positions()
    check("gizmo: a corner drag edits the strokes", scaled != before)
    undo()
    yield 0.4
    check("gizmo: Ctrl+Z gives back the strokes before the drag", positions() == before)
    redo()
    yield 0.4
    check("gizmo: Redo repeats the drag", positions() == scaled)

    x, y = _gizmo_part(gizmo.ROTATE)
    yield from drag(x, y, x + 120, y - 40)
    rotated = positions()
    check("gizmo: the rotate handle turns the strokes", rotated != scaled)

    # A drag cancelled with a right click is no Undo step.
    x, y = _gizmo_part(gizmo.CORNER)
    move(x - 3, y)
    yield 0.15
    move(x, y)
    yield 0.15
    x_button(1, True)
    yield 0.15
    move(x - 50, y - 50)
    yield 0.2
    x_button(3, True)
    yield 0.1
    x_button(3, False)
    yield 0.2
    x_button(1, False)
    yield 0.4
    check("gizmo: a right click cancels the drag", positions() == rotated)
    undo()
    yield 0.4
    check("gizmo: Ctrl+Z after a cancelled drag undoes the rotation", positions() == scaled)
    undo()
    yield 0.4
    check("gizmo: the next Ctrl+Z undoes the corner drag", positions() == before)
    redo()
    yield 0.3
    redo()
    yield 0.4
    check("gizmo: Redo twice gives back the turned strokes", positions() == rotated)

    # A header field: Blender sets the property, then pushes one Undo step.
    settings = bpy.context.scene.bgp_gp_shape_tool
    with override():
        settings.gizmo_location = (settings.gizmo_location[0] + 0.5, settings.gizmo_location[1])
    push("Location")
    yield 0.4
    check("gizmo header: Location moves the strokes", positions() != rotated)
    undo()
    yield 0.4
    check("gizmo header: Ctrl+Z puts them back", positions() == rotated)

    x, y = _gizmo_part(gizmo.CORNER + 2)
    yield from drag(x, y, x + 40, y + 40)
    check("gizmo: a drag after Undo works", positions() != rotated)
    undo()
    yield 0.4
    check("gizmo: ...and is undone in one step", positions() == rotated)


def case_quick_shape():
    yield from gp_draw_setup("builtin.brush")
    tool_settings = bpy.context.scene.tool_settings
    tool_settings.use_gpencil_automerge_strokes = True
    push("Ready")
    yield 0.3
    _window, _area, region = view3d()
    cx, cy = region.width // 2, region.height // 2
    move(cx - 200, cy)
    yield 0.15
    x_button(1, True)
    yield 0.1
    for i in range(1, 21):
        move(cx - 200 + 20 * i, cy + (3 if i % 2 else -3))
        yield 0.03
    yield 1.2  # The pen rests: Quick Shape takes over.
    move(cx + 205, cy)
    yield 0.2
    x_button(1, False)
    yield 1.0
    operators = [op.bl_idname for op in bpy.context.window_manager.operators]
    shape = strokes()
    check("quick shape: the line becomes a shape", "BGP_OT_gp_quick_shape_apply" in operators and len(shape) == 1, (operators, shape))
    undo()
    yield 0.4
    freehand = strokes()
    check("quick shape: Ctrl+Z gives back the hand-drawn line", len(freehand) == 1 and freehand[0][0] > shape[0][0], (freehand, shape))
    undo()
    yield 0.4
    check("quick shape: the next Ctrl+Z removes the line", strokes() == [], strokes())
    check("quick shape: Automerge stays on through Undo", bpy.context.scene.tool_settings.use_gpencil_automerge_strokes)
    redo()
    yield 0.3
    redo()
    yield 0.4
    check("quick shape: Redo gives the shape back", strokes() == shape, strokes())
    check("quick shape: Automerge stays on through Redo", bpy.context.scene.tool_settings.use_gpencil_automerge_strokes)



def _curve_types():
    current = drawing()
    return [(int(stroke.curve_type), len(stroke.points)) for stroke in current.strokes]


def _ctrl_drag(x0, y0, x1, y1, steps=10, during=None, each=None):
    """A drag with Ctrl held; ``during(x, y)`` runs at the last step, before
    the button is let go, ``each()`` after every step."""
    move(x0 - 3, y0)
    yield 0.15
    move(x0, y0)
    yield 0.15
    x_key("Control_L", True)
    yield 0.1
    x_button(1, True)
    yield 0.15
    for i in range(1, steps + 1):
        move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
        yield 0.05
        if each is not None:
            each()
    yield 0.2
    if during is not None:
        during(x1, y1)
    x_button(1, False)
    yield 0.1
    x_key("Control_L", False)
    yield 0.6


def case_gizmo_perspective():
    """Ctrl on a corner of the gizmo: the corner stays under the mouse, the
    box keeps the same gap around the strokes, and dragging it past the
    middle does not throw the strokes away."""
    gizmo = module("shape_gizmo")
    yield from gp_draw_setup("bgp.gp_shape_rectangle")
    _window, area, region = view3d()
    cx, cy = region.width // 2, region.height // 2
    yield from drag(cx - 150, cy - 100, cx + 150, cy + 100)
    with override():
        bpy.ops.wm.tool_set_by_id(name="builtin.select_box")
        active_tool = bpy.context.workspace.tools.from_space_view3d_mode(bpy.context.mode, create=False)
    if getattr(active_tool, "idname", "") != "builtin.select_box":
        log("SKIP gizmo perspective: no Select tools in Draw mode in Blender", bpy.app.version_string)
        return
    bpy.context.scene.bgp_gp_shape_tool.show_gizmo = True
    # A perspective view, turned a little: the plane is not the screen.
    rv3d = area.spaces.active.region_3d
    rv3d.view_perspective = "PERSP"
    rv3d.view_rotation = rv3d.view_rotation @ Matrix.Rotation(0.35, 4, "Y").to_quaternion() @ Matrix.Rotation(0.25, 4, "X").to_quaternion()
    current = drawing()
    for stroke in current.strokes:
        stroke.select = True
    current.tag_positions_changed()
    push("Select")
    yield 0.6
    before = [Vector(p) for p in positions()]
    size = max((a - b).length for a in before for b in before)
    middle = sum(before, Vector()) / len(before)

    def drawn_corner():
        with override():
            target = gizmo.read_target(bpy.context, region, rv3d)
            frame = gizmo.gizmo_frame(target, region, rv3d)
        return frame, target

    def follows(x, y):
        frame, _target = drawn_corner()
        corner = frame["screen"][2]
        check("gizmo perspective: the corner stays under the mouse", (corner - Vector((x, y))).length < 3.0, (tuple(corner), (x, y)))

    x, y = _gizmo_part(gizmo.CORNER + 2)
    yield from _ctrl_drag(int(x), int(y), int(x) + 140, int(y) + 90, during=follows)
    moved = [Vector(p) for p in positions()]
    check("gizmo perspective: Ctrl on a corner deforms the strokes", moved != before)
    frame, target = drawn_corner()
    screen_points = [gizmo._screen(region, rv3d, p) for p in target.points]
    corners = frame["screen"]
    gaps = [min(gizmo._segment_distance(p, a, b) for p in screen_points) for a, b in zip(corners, corners[1:] + corners[:1])]
    # The strokes' own width adds to the gap: the same for every side.
    check("gizmo perspective: the box keeps the same gap around the strokes", max(gaps) - min(gaps) < 2.5, gaps)

    # Past the middle and beyond the opposite corner: at no step do the
    # strokes fly apart.
    spreads = []

    def spread():
        points = [Vector(p) for p in positions()]
        finite = all(all(math.isfinite(c) for c in p) for p in points)
        spreads.append(max((p - middle).length for p in points) if finite else float("inf"))

    x, y = _gizmo_part(gizmo.CORNER + 2)
    far = _gizmo_part(gizmo.CORNER)
    yield from _ctrl_drag(int(x), int(y), int(far[0]) - 120, int(far[1]) - 90, steps=24, each=spread)
    check("gizmo perspective: past the middle the strokes stay together", max(spreads) < size * 1.2, (max(spreads), size))
    frame, target = drawn_corner()
    check("gizmo perspective: the box stays around the strokes", frame is not None and target is not None)
    undo()
    yield 0.4
    check("gizmo perspective: Ctrl+Z gives back the strokes", [Vector(p) for p in positions()] == moved)


def case_line_bend():
    gizmo = module("shape_gizmo")
    yield from gp_draw_setup("bgp.gp_shape_line")
    _window, _area, region = view3d()
    cx, cy = region.width // 2, region.height // 2
    yield from drag(cx - 200, cy, cx, cy)
    check("line: a new line is straight, two points", _curve_types() == [(1, 2)], _curve_types())
    # Bend it with the gizmo's middle dot.
    x, y = _gizmo_part(gizmo.BULGE)
    yield from drag(int(x), int(y), int(x), int(y) + 60)
    bent = _curve_types()
    check("line: the gizmo bends it into a two point Bezier", bent == [(2, 2)], bent)
    yield from drag(cx + 50, cy - 100, cx + 250, cy - 100)
    after = _curve_types()
    check("line: the next line is straight again", after == [(2, 2), (1, 2)], after)
    check("line: the Bend field shows the new line", bpy.context.scene.bgp_gp_shape_tool.bend == 0.0,
          bpy.context.scene.bgp_gp_shape_tool.bend)


# Puppet.

def _puppet_line():
    """A straight horizontal line across the view, on frame 1."""
    obj = bpy.data.objects["GP"]
    layer = obj.data.layers.active
    frame = layer.current_frame() or layer.frames.new(bpy.context.scene.frame_current)
    current = frame.drawing
    current.add_strokes([41])
    for i, point in enumerate(current.strokes[-1].points):
        point.position = (-2.0 + 0.1 * i, 0.0, 0.0)
        point.radius = 0.02


def _region_point(world):
    from bpy_extras import view3d_utils
    _window, area, region = view3d()
    point = view3d_utils.location_3d_to_region_2d(region, area.spaces.active.region_3d, world)
    return int(round(point.x)), int(round(point.y))


def _puppet_pins():
    puppet = module("puppet_tool")
    obj = bpy.data.objects["GP"]
    return puppet.read_pins(obj.data, obj.data.layers.active)


def _end_z():
    return round(positions()[-1][2], 3)


def case_puppet():
    from mathutils import Vector
    yield from gp_draw_setup("bgp.gp_puppet")
    bpy.context.scene.bgp_gp_puppet.new_keyframe = True
    _puppet_line()
    push("Ready")
    yield 0.3
    straight = positions()
    left, middle, right = (_region_point(Vector((x, 0.0, 0.0))) for x in (-2.0, 0.0, 2.0))
    yield from click(*left)
    yield from click(*middle)
    check("puppet: a click adds a pin", len(_puppet_pins()) == 2, _puppet_pins())
    check("puppet: adding pins leaves the drawing alone", positions() == straight)
    yield from drag(right[0], right[1], right[0], right[1] + 120)
    bent = positions()
    check("puppet: dragging a new pin bends the line's end up", _end_z() > 0.5, _end_z())
    # The pin sits where the click landed, a pixel or so from the line's end.
    check("puppet: the pinned end stays put", all(abs(a - b) < 0.02 for a, b in zip(bent[0], straight[0])),
          (bent[0], straight[0]))
    check("puppet: the dragged pin is kept", len(_puppet_pins()) == 3, _puppet_pins())
    undo()
    yield 0.4
    check("puppet: one Undo puts the line and the pins back", positions() == straight and len(_puppet_pins()) == 2,
          (positions()[-1], _puppet_pins()))
    redo()
    yield 0.4
    check("puppet: Redo bends it again", positions() == bent and len(_puppet_pins()) == 3, positions()[-1])
    # Esc while dragging puts everything back.
    end = _region_point(Vector((positions()[-1][0], 0.0, positions()[-1][2])))
    move(end[0] - 3, end[1])
    yield 0.15
    move(*end)
    yield 0.15
    x_button(1, True)
    yield 0.15
    for i in range(1, 6):
        move(end[0] + 15 * i, end[1] - 15 * i)
        yield 0.05
    check("puppet: the drawing follows the drag", positions() != bent)
    tap("Escape")
    yield 0.3
    x_button(1, False)
    yield 0.4
    check("puppet: Esc puts the drawing back", positions() == bent, positions()[-1])
    # The mouse wheel turns the pin while dragging.
    move(end[0] - 3, end[1])
    yield 0.15
    move(*end)
    yield 0.15
    x_button(1, True)
    yield 0.15
    move(end[0] + 4, end[1])
    yield 0.1
    for _ in range(6):
        x_button(4, True)
        x_button(4, False)
        yield 0.05
    yield 0.2
    x_button(1, False)
    yield 0.4
    check("puppet: the wheel turns the drawing around the pin", positions() != bent, positions()[-3:])
    undo()
    yield 0.4
    # Alt+click deletes a pin.
    x_key("Alt_L", True)
    yield from click(*middle)
    x_key("Alt_L", False)
    yield 0.2
    check("puppet: Alt+click deletes a pin", len(_puppet_pins()) == 2, _puppet_pins())
    # Ctrl+click adds a locked pin; Ctrl+click on it unlocks it.
    puppet = module("puppet_tool")
    layer = bpy.data.objects["GP"].data.layers.active
    x_key("Control_L", True)
    yield from click(*middle)
    x_key("Control_L", False)
    yield 0.2
    locks = puppet.read_locks(bpy.data.objects["GP"].data, layer)
    check("puppet: Ctrl+click adds a locked pin", len(locks) == 3 and locks[-1] > 0.0 and positions() == bent, locks)
    x_key("Control_L", True)
    yield from click(*middle)
    x_key("Control_L", False)
    yield 0.2
    locks = puppet.read_locks(bpy.data.objects["GP"].data, layer)
    check("puppet: Ctrl+click on a locked pin unlocks it", len(locks) == 3 and locks[-1] == 0.0, locks)
    x_key("Alt_L", True)
    yield from click(*middle)
    x_key("Alt_L", False)
    yield 0.2
    # Picking a pin is no Undo step: Ctrl+Z after it undoes the step before.
    count = len(_puppet_pins())
    yield from click(*middle)
    yield 0.2
    end_pin = _region_point(_puppet_pins()[1])
    yield from click(*end_pin)
    yield 0.2
    undo()
    yield 0.4
    check("puppet: picking a pin is no Undo step", len(_puppet_pins()) == count and positions() == bent,
          (count, _puppet_pins()))
    # G, R and S move, turn and scale the selected pins, bending the drawing.
    for key, name in (("g", "G"), ("r", "R")):
        end_pin = _region_point(_puppet_pins()[1])
        yield from click(*end_pin)
        yield 0.2
        before_pin = tuple(_puppet_pins()[1])
        move(end_pin[0] + 20, end_pin[1] + 20)
        yield 0.15
        tap(key)
        yield 0.2
        for i in range(1, 6):
            move(end_pin[0] + 20 - 8 * i, end_pin[1] + 20 + 12 * i)
            yield 0.05
        x_button(1, True)
        yield 0.15
        x_button(1, False)
        yield 0.4
        changed = positions() != bent
        if name == "G":
            changed = changed and tuple(_puppet_pins()[1]) != before_pin
        check("puppet: " + name + " moves the selected pins and bends the drawing", changed, positions()[-1])
        undo()
        yield 0.4
        check("puppet: one Undo puts " + name + " back", positions() == bent, positions()[-1])
    # Alt+A deselects the pins: G then is Blender's own (nothing in Draw Mode).
    move(*middle)
    yield 0.1
    tap("a", ("Alt_L",))
    yield 0.2
    puppet = module("puppet_tool")
    gp_data = bpy.data.objects["GP"].data
    check("puppet: Alt+A deselects the pins",
          not puppet.selected_pins(gp_data, gp_data.layers.active, len(_puppet_pins())))
    tap("a")
    yield 0.2
    check("puppet: A selects all the pins",
          len(puppet.selected_pins(gp_data, gp_data.layers.active, len(_puppet_pins()))) == len(_puppet_pins()))
    tap("a", ("Alt_L",))
    yield 0.2
    # On a frame without a keyframe, a drag adds one and leaves frame 1 alone.
    bpy.context.scene.frame_set(10)
    yield 0.3
    pins_before = [tuple(pin) for pin in _puppet_pins()]
    end = _region_point(Vector((positions()[-1][0], 0.0, positions()[-1][2])))
    yield from drag(end[0], end[1], end[0], end[1] - 100)
    layer = bpy.data.objects["GP"].data.layers.active
    numbers = sorted(int(frame.frame_number) for frame in layer.frames)
    check("puppet: New Keyframe adds a keyframe on the current frame", numbers == [1, 10], numbers)
    moved = positions()
    pins_posed = [tuple(pin) for pin in _puppet_pins()]
    bpy.context.scene.frame_set(1)
    yield 0.3
    check("puppet: the earlier keyframe keeps its drawing", positions() == bent and moved != bent, positions()[-1])
    # In-betweens between frame 1 and 10, on twos.
    with override():
        result = bpy.ops.bgp.gp_puppet_inbetween(step=2, easing="LINEAR")
    numbers = sorted(int(frame.frame_number) for frame in layer.frames)
    check("puppet: In-betweens fill frames 3 to 9 on twos", result == {"FINISHED"} and numbers == [1, 3, 5, 7, 9, 10],
          (result, numbers))
    # Called from a script it is not an Undo step of its own: take the
    # in-betweens away by hand for the checks that follow.
    for number in (3, 5, 7, 9):
        layer.frames.remove(number)
        module("puppet_tool").forget_pins(bpy.data.objects["GP"].data, layer, number)
    yield 0.2
    check("puppet: the earlier keyframe keeps its pins where they were",
          [tuple(pin) for pin in _puppet_pins()] == pins_before != pins_posed, (pins_before, pins_posed))
    bpy.context.scene.frame_set(10)
    yield 0.3
    check("puppet: the new keyframe has the posed pins", [tuple(pin) for pin in _puppet_pins()] == pins_posed)
    bpy.context.scene.frame_set(1)
    yield 0.3
    # Edit Mode has the same tool.
    with override():
        bpy.ops.object.mode_set(mode="EDIT")
    yield 0.4
    with override():
        bpy.ops.wm.tool_set_by_id(name="bgp.gp_puppet_edit")
    yield 0.3
    start = _region_point(Vector((positions()[-1][0], 0.0, positions()[-1][2])))
    yield from drag(start[0], start[1], start[0] - 80, start[1])
    check("puppet: Edit Mode bends the drawing too", positions() != bent, positions()[-1])
    path = os.environ.get("BGP_PUPPET_SCREENSHOT")
    if path:
        with override():
            bpy.ops.screen.screenshot_area(filepath=path)
        yield 0.3


CASES = (
    ("pen", case_pen),
    ("shape_gizmo", case_shape_gizmo),
    ("quick_shape", case_quick_shape),
    ("line_bend", case_line_bend),
    ("puppet", case_puppet),
    ("gizmo_perspective", case_gizmo_perspective),
)


def run_all():
    wanted = {name.strip() for name in os.environ.get("BGP_UNDO_CASES", "").split(",") if name.strip()}
    yield from warm_up()
    for name, case in CASES:
        if wanted and name not in wanted:
            continue
        log("case", name)
        yield from reset_scene()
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
            log("undo interactive: FAIL", FAILS)
        else:
            log("undo interactive: PASS")
        sys.stdout.flush()
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5)


main()

