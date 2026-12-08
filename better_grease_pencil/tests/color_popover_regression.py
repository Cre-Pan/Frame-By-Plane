"""Better Grease Pencil: Stroke / Fill color popover and header icons.

- A color picked in Edit Mode is never overwritten by the selection's previous
  color (the picker jumped back, to black / red when that color had no hue).
- Alpha slider in the popover; in Draw it is the brush's Mix Factor.
- Row of recently picked colors, kept in the preferences.
- No decorative Stroke / Fill icons next to a one-color side in Edit Mode.
- Quick Shape / Flat Strokes icons on the right of the tool header, moved
  first when the Viewport is too narrow.

    blender -b --factory-startup --python-exit-code 1 \\
        --python better_grease_pencil/tests/color_popover_regression.py
"""

import importlib
import os
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace

import bpy


PACKAGE_NAME = os.environ.get("BGP_TEST_PACKAGE", "bl_ext.user_default.better_grease_pencil")
import addon_utils  # noqa: E402

addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
addon = importlib.import_module(PACKAGE_NAME)
module = importlib.import_module(f"{PACKAGE_NAME}.vertex_colors")
header_icons = importlib.import_module(f"{PACKAGE_NAME}.header_icons")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_layout_stub import StubLayout  # noqa: E402


def close_color(actual, expected, epsilon=1.0e-4):
    return all(abs(float(a) - float(b)) <= epsilon for a, b in zip(actual, expected))


def point_colors(drawing):
    return [tuple(point.vertex_color) for stroke in drawing.strokes for point in stroke.points]


def make_dirty():
    """As after a depsgraph update: the next color change refreshes the selection first."""
    module._RUNTIME["edit_dirty"] = True
    module._RUNTIME["edit_last_dirty"] = 0.0
    module._RUNTIME["edit_suppress_dirty_until"] = 0.0
    module._RUNTIME["edit_last_sync"] = 0.0


RED = (0.8, 0.1, 0.1, 1.0)

try:
    scene = bpy.context.scene
    data = bpy.data.grease_pencils.new("BGP Popover")
    obj = bpy.data.objects.new("BGP Popover", data)
    scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    material = bpy.data.materials.new("BGP Popover Ink")
    bpy.data.materials.create_gpencil_data(material)
    data.materials.append(material)
    layer = data.layers.new("Layer", set_active=True)
    drawing = layer.frames.new(scene.frame_current).drawing
    drawing.add_strokes([3, 2])
    for stroke in drawing.strokes:
        for point in stroke.points:
            point.vertex_color = RED
        stroke.fill_color = (0.1, 0.1, 0.8, 1.0)
    state = obj.bgp_gp_vertex_color_state

    # -- Edit Mode: the picker keeps the color it is dragging ---------------------
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.grease_pencil.select_all(action="SELECT")
    module._sync_edit_state(bpy.context, force=True)
    assert close_color(state.stroke_color, RED), tuple(state.stroke_color)

    writes = []
    original_set = module._set_state_value

    def spy(target_state, name, value):
        changed = original_set(target_state, name, value)
        if changed and name in {"stroke_color", "fill_color"}:
            writes.append((name, tuple(round(component, 4) for component in value)))
        return changed

    module._set_state_value = spy
    try:
        # A drag: each step comes after a depsgraph update marked the
        # selection dirty. The refresh it triggers used to write the previous
        # color back into the picker's property.
        steps = ((0.6, 0.2, 0.1, 1.0), (0.3, 0.3, 0.05, 1.0), (0.0, 0.0, 0.0, 1.0), (0.05, 0.4, 0.2, 1.0))
        for color in steps:
            make_dirty()
            state.stroke_color = color
            assert close_color(state.stroke_color, color), (tuple(state.stroke_color), color)
            assert all(close_color(value, color) for value in point_colors(drawing)), point_colors(drawing)
        assert not [write for write in writes if write[0] == "stroke_color"], writes

        # The sync timer does not refresh the side being dragged either...
        writes.clear()
        for point in drawing.strokes[0].points:
            point.vertex_color = (0.9, 0.9, 0.1, 1.0)
        make_dirty()
        module._sync_edit_state(bpy.context)
        assert close_color(state.stroke_color, steps[-1]), tuple(state.stroke_color)
        assert module._RUNTIME["edit_held"] and module._RUNTIME["edit_dirty"]
        # ...until the picker lets go: then the selection is read again.
        module._RUNTIME["edit_stroke_edited"] = 0.0
        make_dirty()
        module._sync_edit_state(bpy.context)
        assert not module._RUNTIME["edit_held"]
        assert writes and writes[-1][0] == "stroke_color", writes
    finally:
        module._set_state_value = original_set
    for stroke in drawing.strokes:
        for point in stroke.points:
            point.vertex_color = RED
    module._clear_color_edits()
    module._sync_edit_state(bpy.context, force=True)

    # Undo forgets the drag: the restored colors show at once.
    state.stroke_color = (0.2, 0.4, 0.6, 1.0)
    module._commit_edit_color_undo()
    assert bpy.ops.ed.undo() == {"FINISHED"}
    obj = bpy.data.objects["BGP Popover"]
    state = obj.bgp_gp_vertex_color_state
    data = obj.data
    drawing = data.layers.active.current_frame().drawing
    assert close_color(state.stroke_color, RED), tuple(state.stroke_color)

    # -- Alpha slider and recent colors in the popover --------------------------
    for property_name in ("stroke_color", "fill_color"):
        stub = StubLayout()
        module._draw_color_popover(stub, bpy.context, property_name)
        alpha = [call for call in stub.calls if call[0] == "prop" and call[2].get("index") == 3]
        assert alpha and alpha[0][1][1] == property_name and alpha[0][2].get("slider"), stub.calls

    # Alpha from the slider reaches the selection.
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.grease_pencil.select_all(action="SELECT")
    module._sync_edit_state(bpy.context, force=True)
    state.stroke_color = RED[:3] + (0.4,)
    assert all(close_color(value, RED[:3] + (0.4,)) for value in point_colors(drawing)), point_colors(drawing)

    assert module.parse_recent_colors("") == ()
    assert module.parse_recent_colors("1,0,0,1;bad;0,1,0") == ((1.0, 0.0, 0.0, 1.0),)
    colors = ()
    for index in range(module.RECENT_COLOR_LIMIT + 3):
        colors = module.push_recent_color(colors, (index / 20.0, 0.0, 0.0, 1.0))
    assert len(colors) == module.RECENT_COLOR_LIMIT
    assert close_color(colors[0], ((module.RECENT_COLOR_LIMIT + 2) / 20.0, 0.0, 0.0, 1.0))
    colors = module.push_recent_color(colors, colors[3])
    assert len(colors) == module.RECENT_COLOR_LIMIT and close_color(colors[0], colors[0])
    assert len({tuple(round(c, 4) for c in color) for color in colors}) == len(colors)
    text = module.format_recent_colors(colors)
    assert all(close_color(a, b) for a, b in zip(module.parse_recent_colors(text), colors))

    preferences = module._recent_preferences(bpy.context)
    assert preferences is not None
    preferences.gp_recent_colors = ""
    # A picked color is remembered once the picker settles (one entry per drag).
    state.stroke_color = (0.2, 0.7, 0.3, 1.0)
    state.stroke_color = (0.25, 0.7, 0.3, 1.0)
    assert module._RECENT_PENDING["color"] is not None
    module._commit_recent_color()
    recent = module.recent_colors(bpy.context)
    assert len(recent) == 1 and close_color(recent[0], (0.25, 0.7, 0.3, 1.0)), recent
    assert module.remember_recent_color((0.9, 0.5, 0.1, 1.0), bpy.context)
    assert not module.remember_recent_color((0.9, 0.5, 0.1, 1.0), bpy.context)
    recent = module.recent_colors(bpy.context)
    assert close_color(recent[0], (0.9, 0.5, 0.1, 1.0)) and len(recent) == 2

    stub = StubLayout()
    module._draw_color_popover(stub, bpy.context, "fill_color")
    swatches = [call for call in stub.calls if call[0] == "operator" and call[1][0] == "bgp.use_recent_gp_color"]
    assert len(swatches) == 2, stub.calls

    pixels = module.recent_swatch_pixels((1.0, 0.0, 0.0, 0.5), size=4)
    assert len(pixels) == 4 * 4 * 4 and all(0.0 <= value <= 1.0 for value in pixels)

    # Clicking a recent swatch uses it like a picked color.
    assert bpy.ops.bgp.use_recent_gp_color(target="STROKE", index=1) == {"FINISHED"}
    assert close_color(state.stroke_color, (0.25, 0.7, 0.3, 1.0)), tuple(state.stroke_color)
    assert all(close_color(value, (0.25, 0.7, 0.3, 1.0)) for value in point_colors(drawing))
    assert bpy.ops.bgp.use_recent_gp_color(target="FILL", index=9) == {"CANCELLED"}
    module._commit_recent_color()
    module._commit_edit_color_undo()

    # -- Edit Mode strip: no decorative Stroke / Fill icons --------------------------
    stub = StubLayout()
    assert not module._draw_side_icon(stub, "STROKE", [object()], 0)
    assert not stub.calls
    stub = StubLayout()
    assert module._draw_side_icon(stub, "FILL", [object(), object()], 0)
    assert stub.calls[0][0] == "popover" and stub.calls[0][2]["icon"] not in {"GP_DRAW_STROKE", "GP_DRAW_FILL"}
    stub = StubLayout()
    module._draw_header_color_pair(stub, bpy.context, enabled=True)
    icons = {call[2].get("icon") for call in stub.calls}
    assert not icons & {"GP_DRAW_STROKE", "GP_DRAW_FILL"} or any(
        call[0] == "operator" and call[1][0] == "grease_pencil.set_stroke_type" for call in stub.calls
    ), stub.calls
    labels = [call for call in stub.calls if call[0] == "label" and call[2].get("icon") in {"GP_DRAW_STROKE", "GP_DRAW_FILL"}]
    assert not labels, labels

    # -- Draw: Alpha is the brush's Mix Factor -----------------------------------
    bpy.ops.object.mode_set(mode="PAINT_GREASE_PENCIL")
    _paint, brush, owner, gp_settings = module._draw_brush_context(bpy.context)
    module._sync_draw_state(bpy.context, force=True)
    if module._uses_mix_factor(brush, gp_settings):
        gp_settings.stroke_type = "STROKE"
        state.stroke_color = (0.1, 0.2, 0.9, 0.35)
        assert abs(gp_settings.vertex_color_factor - 0.35) < 1.0e-5, gp_settings.vertex_color_factor
        assert close_color(owner.color, (0.1, 0.2, 0.9))
        gp_settings.vertex_color_factor = 0.8
        module._sync_draw_state(bpy.context)
        assert abs(state.stroke_color[3] - 0.8) < 1.0e-5, tuple(state.stroke_color)
        assert close_color(state.stroke_color[:3], (0.1, 0.2, 0.9))
        # The Fill stroke type paints the Fill color: its Alpha is the factor.
        gp_settings.stroke_type = "FILL"
        module._sync_draw_state(bpy.context)
        state.fill_color = (0.9, 0.9, 0.1, 0.5)
        assert abs(gp_settings.vertex_color_factor - 0.5) < 1.0e-5
        gp_settings.stroke_type = "STROKE"
        module._sync_draw_state(bpy.context)
        assert abs(state.stroke_color[3] - 0.5) < 1.0e-5
    else:
        print("BGPTEST skip mix factor: no Draw brush in background")
    bpy.ops.object.mode_set(mode="OBJECT")

    # -- Header icons: right side, first when the Viewport is too narrow ---------------
    assert header_icons.is_patched()
    header = bpy.types.VIEW3D_HT_tool_header
    assert header.draw_mode_settings is header_icons._mode_settings
    assert header.draw_tool_settings is header_icons._tool_settings
    assert "flat_strokes" in header_icons._ITEMS
    ui = SimpleNamespace(system=SimpleNamespace(ui_scale=1.0))
    draw = SimpleNamespace(mode="PAINT_GREASE_PENCIL", preferences=ui, workspace=None, tool_settings=None)
    assert header_icons.fits_on_right(draw, 2, region_width=1900)
    assert not header_icons.fits_on_right(draw, 2, region_width=1000)
    edit = SimpleNamespace(mode="EDIT_GREASE_PENCIL", preferences=ui)
    module._RUNTIME["stroke_unique"] = module._RUNTIME["fill_unique"] = 1
    narrow_edit = header_icons.left_units(edit)
    module._RUNTIME["stroke_unique"] = module._RUNTIME["fill_unique"] = 12
    assert header_icons.left_units(edit) > narrow_edit + 10
    module._RUNTIME["stroke_unique"] = module._RUNTIME["fill_unique"] = 0
    # Flat Strokes draws its icon only for a Grease Pencil object.
    stub = StubLayout()
    flat = importlib.import_module(f"{PACKAGE_NAME}.flat_strokes")
    assert flat.draw_header_toggle(stub, SimpleNamespace(object=obj))
    assert not flat.draw_header_toggle(StubLayout(), SimpleNamespace(object=None))
    # Disabling restores Blender's own header functions.
    originals = dict(header._bgp_header_icons_originals)
    addon_utils.disable(PACKAGE_NAME, default_set=True)
    assert not header_icons.is_patched()
    assert header.draw_mode_settings is originals["draw_mode_settings"]
    assert header.draw_tool_settings is originals["draw_tool_settings"]
    print("BGPTEST color popover: PASS")
except Exception:
    traceback.print_exc()
    sys.exit(1)
