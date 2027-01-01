"""Grease Pencil Round Corners (Ctrl+B in Edit Mode).

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python better_grease_pencil/tests/round_corners_regression.py
"""

import importlib
import math
import os
import sys
import traceback

import bpy


# Better Grease Pencil installed as an extension (see tests/README.md).
INSTALLED_PACKAGE = True
PACKAGE_NAME = os.environ.get("BGP_TEST_PACKAGE", "bl_ext.user_default.better_grease_pencil")
import addon_utils  # noqa: E402

addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
addon = importlib.import_module(PACKAGE_NAME)
if not INSTALLED_PACKAGE:
    addon.register()


def make_stroke(drawing, coordinates, cyclic=False, bezier=False, selected=None):
    drawing.add_strokes([len(coordinates)])
    index = len(drawing.strokes) - 1
    if bezier:
        drawing.set_types(type="BEZIER", indices=[index])
    stroke = drawing.strokes[index]
    stroke.cyclic = cyclic
    count = len(coordinates)
    for i, (x, y) in enumerate(coordinates):
        point = stroke.points[i]
        point.position = (x, y, 0.0)
        point.radius = 0.01 * (i + 1)
        point.select = selected is None or i in selected
    if bezier:
        attributes = drawing.attributes
        for name, kind in (("handle_left", "FLOAT_VECTOR"), ("handle_right", "FLOAT_VECTOR"), ("handle_type_left", "INT8"), ("handle_type_right", "INT8")):
            if attributes.get(name) is None:
                attributes.new(name, kind, "POINT")
        attributes = drawing.attributes
        first = drawing.curve_offsets[index].value
        for i, (x, y) in enumerate(coordinates):
            px, py = coordinates[i - 1] if (cyclic or i > 0) else (x, y)
            nx, ny = coordinates[(i + 1) % count] if (cyclic or i + 1 < count) else (x, y)
            attributes["handle_left"].data[first + i].vector = (x + (px - x) / 3.0, y + (py - y) / 3.0, 0.0)
            attributes["handle_right"].data[first + i].vector = (x + (nx - x) / 3.0, y + (ny - y) / 3.0, 0.0)
            attributes["handle_type_left"].data[first + i].value = 0
            attributes["handle_type_right"].data[first + i].value = 0
    return index


def positions(drawing, index):
    return [tuple(round(c, 5) for c in p.position) for p in drawing.strokes[index].points]


try:
    rounding = importlib.import_module(PACKAGE_NAME + ".round_corners")
    if not hasattr(bpy.types, "BGP_OT_round_corners"):
        bpy.utils.register_class(rounding.BGP_OT_GPRoundCorners)

    gp = bpy.data.grease_pencils.new("FBP Round Corners")
    obj = bpy.data.objects.new("FBP Round Corners", gp)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    layer = gp.layers.new("Layer", set_active=True)
    drawing = layer.frames.new(1).drawing
    square = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    # 0: open L, middle point selected; 1: closed square, all selected;
    # 2: Bezier L; 3: not selected at all.
    make_stroke(drawing, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)], selected={1})
    make_stroke(drawing, square, cyclic=True)
    make_stroke(drawing, [(0.0, 2.0), (1.0, 2.0), (1.0, 3.0)], bezier=True, selected={1})
    make_stroke(drawing, [(3.0, 0.0), (4.0, 0.0), (4.0, 1.0)], selected=set())
    untouched = positions(drawing, 3)
    bpy.ops.object.mode_set(mode="EDIT")
    assert bpy.context.mode == "EDIT_GREASE_PENCIL", bpy.context.mode

    # Round with 0 points: the corner is cut straight (bevel).
    result = bpy.ops.bgp.round_corners(width=0.25, corner_type="ROUND", corner_points=0)
    assert result == {"FINISHED"}, result
    drawing = layer.frames[0].drawing
    assert positions(drawing, 0) == [(0.0, 0.0, 0.0), (0.75, 0.0, 0.0), (1.0, 0.25, 0.0), (1.0, 1.0, 0.0)], positions(drawing, 0)
    assert len(drawing.strokes[1].points) == 8, len(drawing.strokes[1].points)
    assert positions(drawing, 3) == untouched
    # Radius of the new points comes from their neighbours.
    radii = [round(p.radius, 5) for p in drawing.strokes[0].points]
    assert abs(radii[1] - (0.02 + (0.01 - 0.02) * 0.25)) < 1.0e-6 and abs(radii[2] - (0.02 + (0.03 - 0.02) * 0.25)) < 1.0e-6, radii
    # The new points are selected.
    assert all(p.select for p in list(drawing.strokes[0].points)[1:3])
    bpy.ops.ed.undo_push(message="test")

    # Round corners lie on the circle tangent to both sides.
    bpy.ops.object.mode_set(mode="OBJECT")
    gp2 = bpy.data.grease_pencils.new("FBP Round Corners 2")
    obj2 = bpy.data.objects.new("FBP Round Corners 2", gp2)
    bpy.context.scene.collection.objects.link(obj2)
    bpy.context.view_layer.objects.active = obj2
    layer2 = gp2.layers.new("Layer", set_active=True)
    drawing2 = layer2.frames.new(1).drawing
    make_stroke(drawing2, square, cyclic=True)
    make_stroke(drawing2, [(0.0, 2.0), (1.0, 2.0), (1.0, 3.0)], bezier=True, selected={1})
    make_stroke(drawing2, [(0.0, 5.0), (1.0, 5.0), (1.0, 5.2)], selected={1})
    bpy.ops.object.mode_set(mode="EDIT")
    result = bpy.ops.bgp.round_corners(width=0.3, corner_type="ROUND", corner_points=3)
    assert result == {"FINISHED"}, result
    drawing2 = layer2.frames[0].drawing
    points = positions(drawing2, 0)
    assert len(points) == 4 * 5, len(points)
    for x, y, _z in points:
        for cx, cy in ((0.3, 0.3), (0.7, 0.3), (0.7, 0.7), (0.3, 0.7)):
            if abs(x - 0.5) > 0.2 + 1.0e-6 and abs(y - 0.5) > 0.2 + 1.0e-6 and (x - 0.5) * (cx - 0.5) > 0 and (y - 0.5) * (cy - 0.5) > 0:
                assert abs(math.hypot(x - cx, y - cy) - 0.3) < 1.0e-4, (x, y)
    # Bezier: the split sides stay straight, the corner points have aligned
    # handles and the curve passes through them.
    stroke = drawing2.strokes[1]
    assert stroke.curve_type == 2 and len(stroke.points) == 7, (stroke.curve_type, len(stroke.points))
    first = drawing2.curve_offsets[1].value
    attributes = drawing2.attributes
    types = [attributes["handle_type_left"].data[first + i].value for i in range(7)]
    assert types[2:5] == [3, 3, 3], types
    left = attributes["handle_left"].data[first + 1].vector
    assert abs(left[1] - 2.0) < 1.0e-6, tuple(left)
    assert abs(stroke.points[1].position[0] - 0.7) < 1.0e-5 and abs(stroke.points[5].position[1] - 2.3) < 1.0e-5
    # A short side limits how far the corner reaches.
    short = positions(drawing2, 2)
    assert abs(short[-2][1] - 5.0 - 0.2 * 0.98) < 1.0e-4 or short[-2][1] - 5.0 <= 0.2, short
    assert all(y >= 5.0 - 1.0e-6 for _x, y, _z in short)

    # Squircle (default): smooth corners inside the sharp shape.
    bpy.ops.object.mode_set(mode="OBJECT")
    gp3 = bpy.data.grease_pencils.new("FBP Round Corners 3")
    obj3 = bpy.data.objects.new("FBP Round Corners 3", gp3)
    bpy.context.scene.collection.objects.link(obj3)
    bpy.context.view_layer.objects.active = obj3
    layer3 = gp3.layers.new("Layer", set_active=True)
    make_stroke(layer3.frames.new(1).drawing, square, cyclic=True)
    bpy.ops.object.mode_set(mode="EDIT")
    result = bpy.ops.bgp.round_corners(width=0.5)
    assert result == {"FINISHED"}, result
    drawing2 = layer3.frames[0].drawing
    points = positions(drawing2, 0)
    assert len(points) == 4 * (1 + 7), len(points)  # corners meet in the middle of each side
    assert all(-1.0e-6 <= x <= 1.0 + 1.0e-6 and -1.0e-6 <= y <= 1.0 + 1.0e-6 for x, y, _z in points)
    # At its full width a Squircle square is a circle.
    radii = [math.hypot(x - 0.5, y - 0.5) for x, y, _z in points]
    assert max(radii) - min(radii) < 1.0e-4, (min(radii), max(radii))

    # Rounding again rounds only what still turns: the points do not multiply.
    for _repeat in range(3):
        bpy.ops.bgp.round_corners(width=0.5)
    again = len(layer3.frames[0].drawing.strokes[0].points)
    bpy.ops.bgp.round_corners(width=0.5)
    settled = len(layer3.frames[0].drawing.strokes[0].points)
    assert settled == again < 400, (again, settled)

    print("FBPTEST gp round corners: PASS")
except Exception:
    traceback.print_exc()
    sys.exit(1)
