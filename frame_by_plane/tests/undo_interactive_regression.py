"""Undo/Redo of the interactive tools, driven by real mouse and keyboard input.

Each case draws, drags or presses keys in the 3D Viewport, then checks that
Ctrl+Z and Redo give back exactly what the user expects:

- pen: one Undo step per click, never a line without the brush's style.
- shape_gizmo: shape tool, Shape Gizmo drags, a cancelled drag, header fields.
- quick_shape: two steps (the stroke, then the shape); Automerge survives Undo.
- groups: Ctrl+G is one step; Undo/Redo after leaving a group does not fade
  the planes outside it again.
- tab: Tab on a layer enters Edit Mode as an Undo step, as Blender's Tab.
- cage: the layer transform box (move, scale, cancelled drag).
- shape_mask: the Square Mask knob turns the mask (one Undo step, a
  cancelled turn puts it back); editing the shape and pressing Ctrl+Z in
  Edit Mode keeps Blender running and the mask image in step with the cage.
- redo: clipping mask, blend mode, effect, opacity, solo, holdout give the
  same scene after Undo + Redo.

The input goes through the X server (XTest), so the test needs Linux, X11 and
a window; use Xvfb when there is no display. Vulkan needs a GPU: use OpenGL.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl \\
        --python frame_by_plane/tests/undo_interactive_regression.py

FBP_UNDO_CASES=pen,groups runs only those cases. Blender exits with code 1
when a check fails.
"""

import ctypes
import importlib
import math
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
    try:
        module("plane_groups").fbp_plane_group_load_pre()
    except (ImportError, AttributeError):
        pass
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


# Frame By Plane layers.

def make_layers(count):
    workdir = Path(tempfile.mkdtemp(prefix="fbp_undo_"))
    names = []
    for index in range(1, count + 1):
        image = bpy.data.images.new(f"Undo {index}", width=16, height=9, alpha=True)
        image.generated_color = (0.25 * index, 0.5, 0.3, 1.0)
        image.filepath_raw = str(workdir / f"undo_{index}.png")
        image.file_format = "PNG"
        image.save()
        bpy.data.images.remove(image)
        names.append(f"undo_{index}.png")
    scene = bpy.context.scene
    camera = bpy.data.objects.new("Undo Camera", bpy.data.cameras.new("Undo Camera"))
    camera.location = (0.0, -12.0, 0.0)
    camera.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    scene.collection.objects.link(camera)
    scene.camera = camera
    rows = [(f"L{index}", "", str(workdir), [name], False) for index, name in enumerate(names)]
    with override():
        module("operator_import")._fbp_prepare_pending_rows(bpy.context, str(workdir), rows)
        bpy.ops.fbp.generate_multiplane("EXEC_DEFAULT", camera_mode="KEEP")
    yield 3.0


def layer_names():
    rigs = [obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False)]
    return [rig.name for rig in sorted(rigs, key=lambda rig: rig.fbp_depth_order)]


def select_only(name):
    with override():
        bpy.ops.object.select_all(action="DESELECT")
    obj = bpy.data.objects[name]
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


# -- cases -------------------------------------------------------------------------

def case_pen():
    yield from gp_draw_setup("fbp.gp_pen")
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
    gizmo = module("gp_shape_gizmo")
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
    gizmo = module("gp_shape_gizmo")
    yield from gp_draw_setup("fbp.gp_shape_rectangle")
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
    bpy.context.scene.fbp_gp_shape_tool.show_gizmo = True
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
    settings = bpy.context.scene.fbp_gp_shape_tool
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
    check("quick shape: the line becomes a shape", "FBP_OT_gp_quick_shape_apply" in operators and len(shape) == 1, (operators, shape))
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


def case_groups():
    groups = module("plane_groups")

    def opacity(name):
        rig = bpy.data.objects[name]
        return [round(float(mat.get("fbp_opacity", 1.0)), 4) for mat in rig.fbp_plane_target.data.materials if mat]

    yield from make_layers(4)
    names = layer_names()
    check("groups: four layers", len(names) == 4, names)
    with override():
        bpy.ops.object.select_all(action="DESELECT")
    for name in names[:3]:
        bpy.data.objects[name].select_set(True)
    bpy.context.view_layer.objects.active = bpy.data.objects[names[0]]
    push("Select three")
    yield 0.4
    bpy.data.objects[names[3]].location.z += 0.25
    push("Move the fourth")
    yield 0.4
    collections = len(bpy.data.collections)
    _window, _area, region = view3d()
    move(region.width // 2, region.height // 2)
    yield 0.2
    tap("g", modifiers=("Control_L",))
    yield 0.8
    check("groups: Ctrl+G groups the layers", len(bpy.data.collections) == collections + 1, len(bpy.data.collections))
    undo()
    yield 0.6
    check("groups: one Ctrl+Z ungroups them", len(bpy.data.collections) == collections, len(bpy.data.collections))
    check("groups: ...and keeps the edit made before Ctrl+G", abs(bpy.data.objects[names[3]].location.z - 0.25) < 1.0e-6)
    redo()
    yield 0.6
    check("groups: Redo groups them again", len(bpy.data.collections) == collections + 1)

    scene = bpy.context.scene
    group = groups.group_chain(bpy.data.objects[names[0]], scene)[-1]
    groups.enter_group(scene, group)
    yield 0.3
    check("groups: entering fades the plane outside", opacity(names[3]) == [groups.ISOLATION_FADE], opacity(names[3]))
    bpy.data.objects[names[0]].location.x += 1.0
    push("Move inside the group")
    yield 0.3
    with override():
        bpy.ops.fbp.exit_plane_group("EXEC_DEFAULT")
    yield 0.3
    check("groups: leaving restores the plane", opacity(names[3]) == [1.0], opacity(names[3]))
    undo()
    yield 0.8
    check("groups: Ctrl+Z after leaving keeps the plane restored", opacity(names[3]) == [1.0], opacity(names[3]))
    redo()
    yield 0.8
    check("groups: Redo after leaving keeps the plane restored", opacity(names[3]) == [1.0], opacity(names[3]))
    scene = bpy.context.scene
    groups.enter_group(scene, groups.group_chain(bpy.data.objects[names[0]], scene)[-1])
    yield 0.3
    bpy.data.objects[names[0]].location.x += 1.0
    push("Move again")
    yield 0.3
    undo()
    yield 0.8
    check("groups: inside the group, Ctrl+Z keeps the plane outside faded", opacity(names[3]) == [groups.ISOLATION_FADE], opacity(names[3]))
    groups.exit_group(bpy.context.scene)
    yield 0.3


def case_tab():
    yield from make_layers(1)
    name = layer_names()[0]
    select_only(name)
    push("Select")
    yield 0.5
    bpy.data.objects[name].location.x += 1.0
    push("Move")
    yield 0.5
    _window, _area, region = view3d()
    move(region.width // 2, region.height // 2)
    yield 0.3
    tap("Tab")
    yield 0.8
    check("tab: Tab enters Edit Mode on the plane", bpy.context.mode == "EDIT_MESH", bpy.context.mode)
    tap("a")
    yield 0.3
    with override():
        bpy.ops.transform.translate("EXEC_DEFAULT", True, value=(0.0, 0.0, 0.5))
    yield 0.5
    tap("Tab")
    yield 0.8
    check("tab: Tab leaves Edit Mode", bpy.context.mode == "OBJECT", bpy.context.mode)
    seen = []
    for _ in range(4):
        undo()
        yield 0.6
        seen.append((bpy.context.mode, round(bpy.data.objects[name].location.x, 3)))
    # Tab out, the move, Select All, Tab in: then the Move made before Tab.
    check(
        "tab: Ctrl+Z goes back through Edit Mode and stops at the edit made before Tab",
        seen == [("EDIT_MESH", 1.0), ("EDIT_MESH", 1.0), ("EDIT_MESH", 1.0), ("OBJECT", 1.0)],
        seen,
    )


def _box_part(want):
    cage = module("layer_cage")
    window, area, region = view3d()
    with bpy.context.temp_override(window=window, area=area, region=region, screen=window.screen):
        for y in range(10, region.height - 10, 6):
            for x in range(10, region.width - 10, 6):
                hit = cage.layer_box_part_at(bpy.context, (x, y))
                if hit and hit[1] == want:
                    return x, y
    raise AssertionError(f"box part {want} not shown")


def case_cage():
    def matrix(name):
        return [tuple(round(v, 4) for v in row) for row in bpy.data.objects[name].matrix_world]

    yield from make_layers(1)
    name = layer_names()[0]
    select_only(name)
    with override():
        bpy.ops.view3d.view_camera()
        bpy.ops.view3d.view_center_camera()
    push("Ready")
    yield 1.0
    start = matrix(name)
    x, y = _box_part("MOVE")
    yield from drag(x, y, x + 60, y + 30)
    moved = matrix(name)
    check("cage: a drag moves the layer", moved != start)
    undo()
    yield 0.6
    check("cage: Ctrl+Z puts it back in one step", matrix(name) == start)
    redo()
    yield 0.6
    check("cage: Redo moves it again", matrix(name) == moved)
    yield 0.5
    x, y = _box_part("C2")
    yield from drag(x, y, x + 40, y + 40)
    check("cage: a corner scales the layer", matrix(name) != moved)
    undo()
    yield 0.6
    check("cage: Ctrl+Z undoes the scale only", matrix(name) == moved)
    x, y = _box_part("MOVE")
    move(x - 3, y)
    yield 0.15
    move(x, y)
    yield 0.15
    x_button(1, True)
    yield 0.15
    move(x + 50, y)
    yield 0.2
    x_button(3, True)
    yield 0.05
    x_button(3, False)
    yield 0.2
    x_button(1, False)
    yield 0.5
    check("cage: a cancelled drag leaves the layer", matrix(name) == moved)
    undo()
    yield 0.6
    check("cage: Ctrl+Z after a cancelled drag undoes the move", matrix(name) == start)


def _mask_knob(helper_name, seconds=6.0):
    """Screen position of the knob; after Undo the mask's dots come back
    once the add-on's timers resume, so wait for them."""
    overlay = module("handle_overlay")
    waited = 0.0
    while True:
        window, area, region = view3d()
        with bpy.context.temp_override(window=window, area=area, region=region, screen=window.screen):
            for item in overlay.mask_rotate_knobs(bpy.context):
                if item["helper"] == helper_name:
                    return int(round(item["screen"].x)), int(round(item["screen"].y))
        if waited >= seconds:
            raise AssertionError("Shape Mask rotation knob not shown")
        yield 0.25
        waited += 0.25


def _mask_in_step(helper):
    masks = module("object_masks")
    points = masks._ordered_polygon_points(helper)
    signature = f"v{masks.FBP_OBJECT_MASK_SCHEMA_VERSION}|{masks._geometry_signature(points)}"
    image = masks.object_mask_image(helper)
    written = masks._OBJECT_MASK_IMAGE_PIXEL_SIGNATURES.get(masks._image_pixel_key(image)) if image else None
    return written == signature, (written, signature)


def _wait_mask_in_step(helper_name, seconds=8.0):
    """The SDF refresh is deferred until Undo settles: give it time."""
    waited = 0.0
    while True:
        helper = bpy.data.objects.get(helper_name)
        ok, detail = _mask_in_step(helper) if helper is not None else (False, None)
        if ok or waited >= seconds:
            return ok, detail
        yield 0.25
        waited += 0.25


def case_shape_mask():
    yield from make_layers(1)
    name = layer_names()[0]
    select_only(name)
    with override():
        bpy.ops.view3d.view_camera()
        bpy.ops.view3d.view_center_camera()
        bpy.ops.fbp.add_effect("EXEC_DEFAULT", True, effect_id="SQUARE_MASK")
    yield 2.0
    helper = bpy.data.objects[name].fbp_square_mask_object
    check("shape mask: the Square Mask has its cage", helper is not None)
    helper_name = helper.name
    select_only(name)
    push("Ready")
    yield 1.0

    def turn():
        return round(bpy.data.objects[helper_name].rotation_euler.z, 4)

    def place():
        obj = bpy.data.objects[helper_name]
        return (round(obj.location.x, 4), round(obj.location.y, 4))

    start_turn, start_place = turn(), place()
    x, y = yield from _mask_knob(helper_name)
    yield from drag(x, y, x + 120, y - 60)
    turned = turn()
    check("shape mask: dragging the knob turns the mask", abs(turned - start_turn) > 0.05, (start_turn, turned))
    undo()
    yield 0.8
    check("shape mask: Ctrl+Z puts the turn back in one step", turn() == start_turn and place() == start_place, (turn(), place()))
    redo()
    yield 0.8
    check("shape mask: Redo turns it again", turn() == turned, (turn(), turned))
    undo()
    yield 2.0
    x, y = yield from _mask_knob(helper_name)
    move(x - 3, y)
    yield 0.15
    move(x, y)
    yield 0.15
    x_button(1, True)
    yield 0.15
    move(x + 80, y - 40)
    yield 0.2
    x_button(3, True)
    yield 0.05
    x_button(3, False)
    yield 0.2
    x_button(1, False)
    yield 0.5
    check("shape mask: a cancelled turn leaves the mask", turn() == start_turn and place() == start_place, (turn(), place()))

    # Edit the shape, then Ctrl+Z in Edit Mode: Blender 5.3 crashed here.
    with override():
        bpy.ops.fbp.edit_object_mask_helper("EXEC_DEFAULT", True, rig_name=name, shape="SQUARE")
    yield 1.5
    check("shape mask: Edit Shape enters Edit Mode", bpy.context.mode == "EDIT_MESH", bpy.context.mode)
    _window, _area, region = view3d()
    cx, cy = region.width // 2, region.height // 2
    for step in range(3):
        move(cx, cy)
        yield 0.2
        tap("g")
        yield 0.2
        for i in range(8):
            move(cx + 6 * i, cy + 3 * i)
            yield 0.05
        x_button(1, True)
        yield 0.05
        x_button(1, False)
        yield 0.8
        tap("z", modifiers=("Control_L",))
        yield 0.6
    ok, detail = yield from _wait_mask_in_step(helper_name)
    check("shape mask: after Ctrl+Z in Edit Mode the mask follows the cage", ok, detail)
    # Move the shape for good, leave Edit Mode, reset it with Perfect Shape,
    # then Ctrl+Z: the edited cage comes back and so must its mask image.
    move(cx, cy)
    yield 0.2
    tap("g")
    yield 0.2
    for i in range(8):
        move(cx + 6 * i, cy + 3 * i)
        yield 0.05
    x_button(1, True)
    yield 0.05
    x_button(1, False)
    yield 0.8
    tap("Tab")
    yield 1.5
    check("shape mask: Tab leaves Edit Mode", bpy.context.mode == "OBJECT", bpy.context.mode)
    edited = module("object_masks")._ordered_polygon_points(bpy.data.objects[helper_name])
    with override():
        bpy.ops.fbp.perfect_object_mask_shape("EXEC_DEFAULT", True, rig_name=name, shape="SQUARE")
    yield 1.5
    undo()
    yield 3.0
    helper = bpy.data.objects.get(helper_name)
    check("shape mask: Ctrl+Z of Perfect Shape gives the edited cage back",
          helper is not None and module("object_masks")._ordered_polygon_points(helper) == edited)
    ok, detail = yield from _wait_mask_in_step(helper_name)
    check("shape mask: ...and the mask image follows it", ok, detail)


def _scene_fingerprint():
    result = {}
    for obj in sorted(bpy.data.objects, key=lambda item: item.name):
        modifiers = tuple(
            (m.name, m.type, m.show_viewport, m.show_render, getattr(getattr(m, "node_group", None), "name", None))
            for m in obj.modifiers
        )
        materials = tuple((m.name if m else None) for m in getattr(getattr(obj, "data", None), "materials", ()) or ())
        result["O:" + obj.name] = (
            obj.type, obj.hide_viewport, obj.hide_render, modifiers, materials,
            tuple(c.name for c in obj.users_collection), tuple(round(v, 4) for v in obj.matrix_world.translation),
        )
    for material in bpy.data.materials:
        if material.users and material.node_tree:
            result["M:" + material.name] = (
                len(material.node_tree.nodes), len(material.node_tree.links),
                round(float(material.get("fbp_opacity", -1.0)), 4),
            )
    for group in bpy.data.node_groups:
        if group.users:
            result["G:" + group.name] = (len(group.nodes), len(group.links))
    return result


def _difference(a, b):
    return {key: (a.get(key), b.get(key)) for key in sorted(set(a) | set(b)) if a.get(key) != b.get(key)}


def case_redo():
    yield from make_layers(3)
    names = layer_names()

    def operator(idname, **properties):
        def run():
            group, name = idname.split(".")
            with override():
                getattr(getattr(bpy.ops, group), name)("EXEC_DEFAULT", True, **properties)
        return run

    def opacity():
        bpy.data.objects[names[2]].fbp_opacity = 0.35
        push("Opacity")

    cases = (
        ("clipping mask", names[1], operator("fbp.toggle_clipping_mask", rig_name=names[1])),
        ("blend mode", names[1], operator("fbp.set_layer_blend_mode", mode="MULTIPLY", rig_name=names[1])),
        ("effect", names[0], operator("fbp.add_effect", effect_id="GAUSSIAN_BLUR")),
        ("opacity", names[2], opacity),
        ("solo", names[2], operator("fbp.toggle_solo", rig_name=names[2])),
        ("holdout", names[2], operator("fbp.toggle_layer_holdout", rig_name=names[2])),
    )
    for label, layer, action in cases:
        select_only(layer)
        push("Select " + layer)
        yield 1.5
        before = _scene_fingerprint()
        action()
        yield 2.5
        after = _scene_fingerprint()
        check(f"redo / {label}: the action changes the scene", after != before)
        undo()
        yield 2.5
        restored = _scene_fingerprint()
        check(f"redo / {label}: Ctrl+Z restores the scene", restored == before, _difference(before, restored))
        redo()
        yield 2.5
        again = _scene_fingerprint()
        check(f"redo / {label}: Redo gives the result back", again == after, _difference(after, again))


CASES = (
    ("pen", case_pen),
    ("shape_gizmo", case_shape_gizmo),
    ("quick_shape", case_quick_shape),
    ("groups", case_groups),
    ("tab", case_tab),
    ("cage", case_cage),
    ("shape_mask", case_shape_mask),
    ("redo", case_redo),
)


def run_all():
    wanted = {name.strip() for name in os.environ.get("FBP_UNDO_CASES", "").split(",") if name.strip()}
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
