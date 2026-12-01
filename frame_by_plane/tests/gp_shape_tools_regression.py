"""Grease Pencil shape tools: geometry of every shape and the strokes written.

The tools themselves (toolbar, Tool Header, dragging) need real input events
and are checked in an interactive Blender session.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/gp_shape_tools_regression.py
"""

import importlib
import math
import os
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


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

try:
    tools = importlib.import_module(PACKAGE_NAME + ".gp_shape_tools")
    params = {"rx": 2.0, "ry": 1.0, "points": 24, "angle": math.radians(90.0), "head": 0.25}

    # 1. Every shape stays inside its box, with its own points.
    for kind, expected in (
        (tools.LINE, [2]), (tools.ARROW, [2, 3]), (tools.RECT, [4]), (tools.ELLIPSE, [24]),
    ):
        strokes = tools.shape_strokes_2d(kind, params)
        assert [len(s[0]) for s in strokes] == expected, (kind, [len(s[0]) for s in strokes])
        for knots, _cyclic, _types in strokes:
            for _left, (x, y), _right in knots:
                assert abs(x) <= 2.0 + 1.0e-6 and abs(y) <= 1.0 + 1.0e-6, (kind, x, y)
    for sides in (3, 5, 8):
        knots = tools.shape_strokes_2d(tools.POLYGON, dict(params, sides=sides))[0][0]
        assert len(knots) == sides
        # The first corner is at the top.
        assert abs(knots[0][1][0]) < 1.0e-9 and abs(knots[0][1][1] - 1.0) < 1.0e-9, knots[0]
    star = tools.shape_strokes_2d(tools.STAR, dict(params, rx=1.0, sides=6, inner=0.4))[0][0]
    assert len(star) == 12
    radii = [math.hypot(*k[1]) for k in star]
    assert all(abs(r - (1.0 if i % 2 == 0 else 0.4)) < 1.0e-9 for i, r in enumerate(radii)), radii
    # Arc: from (-rx, 0) to (rx, 0), bulging up, 3 Bezier points.
    arc = tools.shape_strokes_2d(tools.ARC, dict(params, points=3))[0][0]
    assert len(arc) == 3
    assert abs(arc[0][1][0] + 2.0) < 1.0e-9 and abs(arc[-1][1][0] - 2.0) < 1.0e-9 and arc[1][1][1] > 0.5, arc
    # Rounded corners: more points, still inside the box.
    rounded = tools.shape_strokes_2d(tools.RECT, dict(params, roundness=0.5, corner_type="ROUND", corner_points=2))[0][0]
    assert len(rounded) == 4 * 4, len(rounded)
    assert all(abs(k[1][0]) <= 2.0 + 1.0e-6 and abs(k[1][1]) <= 1.0 + 1.0e-6 for k in rounded)
    # Polyline: closed or open, rounded at its inner corners only.
    poly = tools.shape_strokes_2d(tools.POLYLINE, dict(params, vertices=[(0, 0), (1, 0), (1, 1)], roundness=0.4, corner_type="ROUND", corner_points=0))
    assert len(poly[0][0]) == 4 and not poly[0][1], poly
    # Smooth line: a wavy path becomes few Bezier knots.
    path = [(i * 0.05, 0.3 * math.sin(i * 0.15)) for i in range(120)]
    knots = tools.smooth_knots(path, 0.5)
    assert 3 <= len(knots) < 30 and knots[0][1] == path[0] and knots[-1][1] == path[-1], len(knots)

    # 2. Writing: strokes get the style, the shape tags, and are rewritten
    #    in place with another number of points.
    gp = bpy.data.grease_pencils.new("FBP Shapes")
    obj = bpy.data.objects.new("FBP Shapes", gp)
    bpy.context.scene.collection.objects.link(obj)
    layer = gp.layers.new("Layer", set_active=True)
    drawing = layer.frames.new(1).drawing
    frame = tools.ShapeFrame(Vector((1.0, 0.0, 0.0)), Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Matrix.Identity(4))
    style = {"radius": 0.02, "opacity": 0.8, "material": 0, "color": (1.0, 0.0, 0.0, 1.0), "fill": (0.0, 0.0, 1.0, 1.0)}
    shape_id = tools._next_shape_id(drawing)
    indices = tools.place_shape(drawing, tools.STAR, dict(params, sides=5, inner=0.5), frame, style, None, shape_id)
    assert len(indices) == 1 and len(drawing.strokes[indices[0]].points) == 10
    stroke = drawing.strokes[indices[0]]
    assert stroke.cyclic and abs(stroke.points[0].radius - 0.02) < 1.0e-6 and abs(stroke.points[0].opacity - 0.8) < 1.0e-6
    assert tuple(round(c, 3) for c in stroke.points[0].vertex_color) == (1.0, 0.0, 0.0, 1.0)
    assert tuple(round(c, 3) for c in drawing.attributes["fill_color"].data[indices[0]].color) == (0.0, 0.0, 1.0, 1.0)
    top = stroke.points[0].position
    assert abs(top[0] - 1.0) < 1.0e-6 and abs(top[2] - 1.0) < 1.0e-6, tuple(top)
    assert tools.find_shape_strokes(drawing, shape_id) == indices
    assert drawing.attributes["fbp_shape_kind"].data[indices[0]].value == tools.KIND_CODES[tools.STAR]
    assert tuple(drawing.attributes["fbp_shape_u"].data[indices[0]].vector) == (2.0, 0.0, 0.0)
    indices = tools.place_shape(drawing, tools.STAR, dict(params, sides=7, inner=0.5), frame, style, indices, shape_id)
    assert len(drawing.strokes) == 1 and len(drawing.strokes[0].points) == 14
    # An arrow is two strokes of the same shape.
    arrow_id = tools._next_shape_id(drawing)
    assert arrow_id == shape_id + 1
    arrow = tools.place_shape(drawing, tools.ARROW, params, frame, dict(style, fill=None), None, arrow_id)
    assert len(arrow) == 2 and tools.find_shape_strokes(drawing, arrow_id) == arrow
    # Fewer strokes when the shape changes into one with fewer.
    line = tools.place_shape(drawing, tools.LINE, params, frame, style, arrow, arrow_id)
    assert len(line) == 1 and len(drawing.strokes) == 2

    print("FBPTEST gp shape tools: PASS")
except Exception:
    traceback.print_exc()
    sys.exit(1)
