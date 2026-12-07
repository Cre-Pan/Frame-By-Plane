"""Grease Pencil shape tools: geometry of every shape and the strokes written.

The tools themselves (toolbar, Tool Header, dragging) need real input events
and are checked in an interactive Blender session.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python better_grease_pencil/tests/shape_tools_regression.py
"""

import importlib
import math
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
if not INSTALLED_PACKAGE:
    addon.register()

try:
    tools = importlib.import_module(PACKAGE_NAME + ".shape_tools")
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
    # Full roundness: a square and a regular polygon become circles, with
    # Round or Squircle corners; a rectangle becomes a pill.
    for corner_type in ("ROUND", "SQUIRCLE"):
        for kind, extra in ((tools.RECT, {"rx": 1.0, "ry": 1.0}), (tools.POLYGON, {"rx": 1.0, "ry": 1.0, "sides": 3}), (tools.POLYGON, {"rx": 1.0, "ry": 1.0, "sides": 6})):
            full = tools.shape_strokes_2d(kind, dict(params, roundness=1.0, corner_type=corner_type, corner_points=6, **extra))[0][0]
            radii = [math.hypot(*k[1]) for k in full]
            assert max(radii) - min(radii) < 1.0e-6, (corner_type, kind, extra, min(radii), max(radii))
    pill = tools.shape_strokes_2d(tools.RECT, dict(params, roundness=1.0, corner_type="SQUIRCLE"))[0][0]
    # Every point of the pill's round ends is 1 from the center of its end.
    for _l, (x, y), _r in pill:
        if abs(x) > 1.0 + 1.0e-6:
            assert abs(math.hypot(abs(x) - 1.0, y) - 1.0) < 1.0e-6, (x, y)
    # Half roundness keeps the Squircle shape (not yet a circle).
    half = tools.shape_strokes_2d(tools.RECT, dict(params, rx=1.0, ry=1.0, roundness=0.5, corner_type="SQUIRCLE"))[0][0]
    radii = [math.hypot(*k[1]) for k in half]
    assert max(radii) - min(radii) > 0.05, radii
    # An open polyline: a corner reaches the line's end, not half the side;
    # two corners stop where they touch.
    quick = importlib.import_module(PACKAGE_NAME + ".quick_shape")
    reach = quick.corner_reach([(0, 0), (1, 0), (1, 4)], False)
    assert set(reach) == {1} and abs(reach[1] - 0.98) < 1.0e-9, reach
    reach = quick.corner_reach([(0, 0), (4, 0), (4, 1), (8, 1)], False)
    assert abs(reach[1] - 0.5) < 1.0e-9 and abs(reach[2] - 0.5) < 1.0e-9, reach
    # Smooth line: a wavy path becomes few Bezier knots.
    path = [(i * 0.05, 0.3 * math.sin(i * 0.15)) for i in range(120)]
    knots = tools.smooth_knots(path, 0.5)
    assert 3 <= len(knots) < 30 and knots[0][1] == path[0] and knots[-1][1] == path[-1], len(knots)

    # The arrow head keeps its length whatever the arrow's length.
    for rx in (0.5, 4.0):
        head = tools.shape_strokes_2d(tools.ARROW, dict(params, rx=rx, head=0.3))[1][0]
        assert abs(head[1][1][0] - rx) < 1.0e-9 and abs(rx - head[0][1][0] - 0.3) < 1.0e-9, (rx, head)
    # A bent line: one Bezier segment through the middle at its bend.
    bent = tools.shape_strokes_2d(tools.LINE, dict(params, rx=2.0, ry=2.0, bend=0.5))[0][0]
    assert len(bent) == 2 and tools.shape_curve_type(tools.LINE, dict(params, ry=2.0, bend=0.5), 0) == "BEZIER"
    (_l0, p0, h0), (h1, p1, _r1) = bent
    middle = [0.125 * a + 0.375 * b + 0.375 * c + 0.125 * d for a, b, c, d in zip(p0, h0, h1, p1)]
    assert abs(middle[0]) < 1.0e-9 and abs(middle[1] - 1.0) < 1.0e-9, middle
    # The bent arrow's head follows the end of the shaft.
    head = tools.shape_strokes_2d(tools.ARROW, dict(params, rx=2.0, ry=2.0, bend=0.5, head=0.3))[1][0]
    wings = (head[0][1][1] + head[2][1][1]) / 2.0
    assert wings > 0.1, head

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

    # A bent line keeps its bend, as a Bezier stroke.
    bend_id = tools._next_shape_id(drawing)
    bent = tools.place_shape(drawing, tools.LINE, dict(params, ry=2.0, bend=0.4), frame, style, None, bend_id)
    assert drawing.strokes[bent[0]].curve_type == 2
    assert abs(tools.read_shape(drawing, bent[0])["params"]["bend"] - 0.4) < 1.0e-6
    bent = tools.place_shape(drawing, tools.LINE, dict(params, ry=2.0, bend=0.0), frame, style, bent, bend_id)
    assert drawing.strokes[bent[0]].curve_type == 1 and not tools.read_shape(drawing, bent[0])["params"]["edited"]
    drawing.remove_strokes(indices=bent)

    # 3. The shape keeps its settings; a hand edit is noticed.
    shape = tools.read_shape(drawing, line[0])
    assert shape["kind"] == tools.LINE and not shape["params"]["edited"], shape
    star_index = tools.find_shape_strokes(drawing, shape_id)[0]
    shape = tools.read_shape(drawing, star_index)
    assert shape["kind"] == tools.STAR and shape["params"]["sides"] == 7 and abs(shape["params"]["inner"] - 0.5) < 1.0e-6, shape
    assert not shape["params"]["edited"]
    drawing.strokes[star_index].points[3].position = (5.0, 0.0, 5.0)
    assert tools.read_shape(drawing, star_index)["params"]["edited"]

    # 4. The gizmo reads the selected shape in its own frame.
    gizmo = importlib.import_module(PACKAGE_NAME + ".shape_gizmo")
    bpy.context.view_layer.objects.active = obj
    rect_id = tools._next_shape_id(drawing)
    rect = tools.place_shape(drawing, tools.RECT, params, frame, style, None, rect_id)
    selection = drawing.attributes.new(".selection", "BOOLEAN", "CURVE")
    for i in range(len(drawing.strokes)):
        selection.data[i].value = i in rect
    target = gizmo.read_target(bpy.context)
    assert target is not None and target.parametric and target.shape["kind"] == tools.RECT
    assert all(abs(a - b) < 1.0e-5 for a, b in zip(target.box, (-2.0, 2.0, -1.0, 1.0))), target.box
    assert (target.pivot - Vector((1.0, 0.0, 0.0))).length < 1.0e-5, target.pivot

    # 5. Stroke Mode: Fill and Both give closed shapes a fill id (Fill also
    # hides the line); a line is never filled; Stroke leaves no fill.
    for mode, filled, hidden in (("STROKE", False, False), ("FILL", True, True), ("BOTH", True, False)):
        mode_id = tools._next_shape_id(drawing)
        ellipse = tools.place_shape(drawing, tools.ELLIPSE, params, frame, dict(style, mode=mode), None, mode_id)
        stroke = drawing.strokes[ellipse[0]]
        assert (stroke.fill_id != 0) == filled and stroke.hide_stroke == hidden, (mode, stroke.fill_id, stroke.hide_stroke)
        line_id = tools._next_shape_id(drawing)
        placed = tools.place_shape(drawing, tools.LINE, params, frame, dict(style, mode=mode), None, line_id)
        plain = drawing.strokes[placed[0]]
        assert plain.fill_id == 0 and not plain.hide_stroke, (mode, plain.fill_id)
        drawing.remove_strokes(indices=tools.find_shape_strokes(drawing, mode_id) + tools.find_shape_strokes(drawing, line_id))

    # 6. At the click (no drag yet) every shape is a dot at the cursor: no
    # line, arc or arrow of the plane's units before the first mouse move.
    from types import SimpleNamespace

    no_keys = SimpleNamespace(ctrl=False, oskey=False, alt=False, shift=False)
    identity = Matrix.Identity(4)
    plane = (Vector((0.0, 0.0, 0.0)), Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((0.0, -1.0, 0.0)))
    for kind in (tools.LINE, tools.ARC, tools.ARROW, tools.RECT, tools.ELLIPSE, tools.POLYGON, tools.STAR):
        press = SimpleNamespace(
            kind=kind, _plane=plane, _start=(3.0, 2.0), _current=(3.0, 2.0), _to_layer=identity, _snap=None,
            _params=dict(params, sides=5, inner=0.5, head=0.25, bend=0.0), _vertices=[], _path=[], _settings=None,
        )
        shape_frame, shape_params = tools.BGP_OT_GPShapeDraw._frame_and_params(press, no_keys)
        strokes = tools.shape_strokes_2d(kind, shape_params)
        points = [shape_frame.world(knot[1]) for knots, _cyclic, _types in strokes for knot in knots]
        far = max((p - Vector((3.0, 0.0, 2.0))).length for p in points)
        assert far < 1.0e-3, (kind, far)

    # 7. The Pen finds its selected stroke on every redraw: the same answer
    # as reading each point, fast on a busy drawing (40,000 points).
    import time

    big_obj = bpy.data.objects.new("PenBig", bpy.data.grease_pencils.new("PenBig"))
    big = big_obj.data.layers.new("L").frames.new(1).drawing
    big.add_strokes([200] * 200)
    selection = big.attributes.get(".selection") or big.attributes.new(".selection", "BOOLEAN", "POINT")
    for name in (".selection_handle_left", ".selection_handle_right"):
        if big.attributes.get(name) is None:
            big.attributes.new(name, "BOOLEAN", "POINT")
    tools._pen_deselect(big)
    assert tools._pen_selected_stroke(big) == -1
    selection.data[200 * 57 + 3].value = True
    big.attributes[".selection_handle_right"].data[200 * 57 + 199].value = True
    started = time.perf_counter()
    assert tools._pen_selected_stroke(big) == 57
    elapsed = time.perf_counter() - started
    # One RNA access per point took about 50 ms here; bulk reads take ~1 ms.
    assert elapsed < 0.02, elapsed
    selection.data[200 * 120].value = True
    assert tools._pen_selected_stroke(big) is None  # two strokes: no single one
    tools._pen_deselect(big)
    assert not any(item.value for item in selection.data)
    assert tools._pen_selected_stroke(big) == -1
    bpy.data.objects.remove(big_obj)

    print("FBPTEST gp shape tools: PASS")
except Exception:
    traceback.print_exc()
    sys.exit(1)
