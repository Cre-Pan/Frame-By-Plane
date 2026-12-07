"""Grease Pencil shape gizmo: its frame, its edits and the shape settings.

Dragging the gizmo needs real input events and is checked in an interactive
Blender session; this test drives the same code the drags use.

Run with Blender 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python better_grease_pencil/tests/shape_gizmo_regression.py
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


def near(a, b, tolerance=1.0e-5):
    return (Vector(a) - Vector(b)).length < tolerance


try:
    tools = importlib.import_module(PACKAGE_NAME + ".shape_tools")
    gizmo = importlib.import_module(PACKAGE_NAME + ".shape_gizmo")

    # 1. Homographies: four points to four points, and back.
    source = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    quad = [(0.0, 0.0), (2.0, 0.2), (1.6, 1.5), (-0.3, 1.0)]
    h = gizmo.h_from_points(source, quad)
    assert all(near(gizmo.h_apply(h, s), q) for s, q in zip(source, quad))
    assert not gizmo.h_is_affine(h)
    assert gizmo.h_is_affine(gizmo._about((1.0, 2.0), gizmo._rotation2(0.3)))

    # 2. A rectangle drawn with the shape tools, selected.
    gp = bpy.data.grease_pencils.new("FBP Gizmo")
    obj = bpy.data.objects.new("FBP Gizmo", gp)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    layer = gp.layers.new("Layer", set_active=True)
    drawing = layer.frames.new(1).drawing
    frame = tools.ShapeFrame(Vector((0.0, 0.0, 0.0)), Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Matrix.Identity(4))
    style = {"radius": 0.02, "opacity": 1.0, "material": 0, "color": None, "fill": None}
    shape_id = tools._next_shape_id(drawing)
    rect = tools.place_shape(drawing, tools.RECT, {"rx": 2.0, "ry": 1.0}, frame, style, None, shape_id)
    drawing.strokes[rect[0]].select = True
    gizmo.reset_state()
    target = gizmo.read_target(bpy.context)
    assert target is not None and target.parametric
    assert all(abs(a - b) < 1.0e-5 for a, b in zip(target.box, (-2.0, 2.0, -1.0, 1.0))), target.box
    assert near(target.pivot, (0.0, 0.0, 0.0))

    # 3. Turning the gizmo and the selection keeps the shape a rectangle
    #    with its settings, turned; the totals count it.
    editor = gizmo.Editor(target)
    m = gizmo._about((0.0, 0.0), gizmo._rotation2(math.radians(30.0)))
    editor.commit(m, totals=gizmo._totals_plus(editor.totals0, rotation=math.radians(30.0)))
    shape = tools.read_shape(drawing, rect[0])
    assert not shape["params"]["edited"], shape
    u = Vector(shape["u"])
    assert abs(u.length - 2.0) < 1.0e-5 and abs(math.degrees(math.atan2(u.z, u.x)) - 30.0) < 1.0e-3, u
    assert abs(gizmo._STATE["totals"]["rotation"] - math.radians(30.0)) < 1.0e-9
    target = gizmo.read_target(bpy.context)
    assert target.key == gizmo._STATE["key"] and abs(gizmo._STATE["totals"]["rotation"] - math.radians(30.0)) < 1.0e-9

    # 4. Scaling along the gizmo's own (turned) sides keeps it a rectangle.
    editor = gizmo.Editor(target)
    local = gizmo._about((0.0, 0.0), Matrix(((1.5, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))))
    hh = editor.h0 @ local
    editor.commit(hh @ editor.h0.inverted_safe(), h=hh)
    shape = tools.read_shape(drawing, rect[0])
    assert not shape["params"]["edited"] and abs(Vector(shape["u"]).length - 3.0) < 1.0e-4, (shape["params"], shape["u"])

    # 5. Slanting it makes plain points of it (no longer a rectangle).
    target = gizmo.read_target(bpy.context)
    editor = gizmo.Editor(target)
    shear = Matrix(((1.0, 0.4, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)))
    hh = editor.h0 @ shear
    editor.commit(hh @ editor.h0.inverted_safe(), h=hh)
    assert tools.read_shape(drawing, rect[0])["params"]["edited"]
    target = gizmo.read_target(bpy.context)
    assert target is not None and not target.parametric
    # The gizmo kept its slant: its sides are no longer square.
    a, b = gizmo.h_linear(gizmo._STATE["h"])
    assert abs(a.dot(b)) > 1.0e-3, (a, b)

    # 6. Moved by something else: the gizmo follows the strokes.
    target = gizmo.read_target(bpy.context)
    pivot = Vector(gizmo._STATE["pivot"])
    stroke = drawing.strokes[rect[0]]
    for point in stroke.points:
        p = Vector(point.position)
        point.position = (p.x + 1.0, p.y, p.z + 0.5)
    drawing.tag_positions_changed()
    target = gizmo.read_target(bpy.context)
    assert near(gizmo._STATE["pivot"], pivot + Vector((1.0, 0.0, 0.5)), 1.0e-4), (gizmo._STATE["pivot"], pivot)

    # 7. Shape handles: the star's count corner is the first point after the
    #    top, clockwise; its valley the first one.
    star_id = tools._next_shape_id(drawing)
    star = tools.place_shape(drawing, tools.STAR, {"rx": 1.0, "ry": 1.0, "sides": 5, "inner": 0.5}, frame, style, None, star_id)
    vertices = gizmo._shape_vertices({"kind": tools.STAR, "rx": 1.0, "ry": 1.0, "params": {"sides": 5, "inner": 0.5}})
    count = vertices[gizmo._count_index(tools.STAR)]
    assert count[0] > 0.5 and count[1] > 0.0, count  # upper right point
    valley = vertices[1]
    assert valley[0] > 0.0 and valley[1] > 0.0 and math.hypot(*valley) < 0.6, valley

    # 8. A new selection forgets the gizmo.
    for i in range(len(drawing.strokes)):
        drawing.strokes[i].select = i in star
    target = gizmo.read_target(bpy.context)
    assert target.key == gizmo._STATE["key"] and gizmo._STATE["totals"]["rotation"] == 0.0

    # 9. Turned by Blender's R: the star stays a star with its handles.
    target = gizmo.read_target(bpy.context)
    assert target.parametric
    turn = Matrix.Rotation(math.radians(20.0), 3, "Y")
    for index in star:
        for point in drawing.strokes[index].points:
            point.position = turn @ Vector(point.position)
    drawing.tag_positions_changed()
    target = gizmo.read_target(bpy.context)
    assert target.parametric, target.shape and target.shape["params"]
    assert abs(gizmo._STATE["totals"]["rotation"]) > math.radians(19.0), gizmo._STATE["totals"]

    # 10. The corner marks follow the outline, outside the line, with a margin.
    def project(point):
        return Vector((point.x * 100.0, point.z * 100.0))

    for roundness in (0.0, 0.6):
        rounded = dict(target.shape["params"], roundness=roundness, corner_type="SQUIRCLE")
        target.shape["params"] = rounded
        tools.place_shape(drawing, tools.STAR, dict(rounded, rx=target.shape["rx"], ry=target.shape["ry"]), tools.ShapeFrame(target.shape["center"], target.shape["x_axis"], target.shape["y_axis"], Matrix.Identity(4)), style, star, star_id)
        outline = [project(Vector(p.position)) for p in drawing.strokes[star[0]].points]
        width = 0.02 * 100.0
        vertices = gizmo._shape_vertices(target.shape)
        for index in (gizmo._count_index(tools.STAR), 1):
            mark = gizmo._outline_mark(target, project, vertices, index)
            assert len(mark) >= 3, mark
            for point in mark:
                gap = min(gizmo._segment_distance(point, a, b) for a, b in zip(outline, outline[1:] + outline[:1]))
                assert gap > width + gizmo._MARK_OFFSET_PX * 0.7, (roundness, index, gap)

    # 11. The inner radius mark sits inside the star, clear of its line.
    def inside(point, polygon):
        result = False
        for a, b in zip(polygon, polygon[1:] + polygon[:1]):
            if (a.y > point.y) != (b.y > point.y) and point.x < a.x + (point.y - a.y) * (b.x - a.x) / (b.y - a.y):
                result = not result
        return result

    mark = gizmo._outline_mark(target, project, vertices, 1, inside=True)
    assert len(mark) >= 3 and all(inside(p, outline) for p in mark), mark
    for point in mark:
        gap = min(gizmo._segment_distance(point, a, b) for a, b in zip(outline, outline[1:] + outline[:1]))
        assert gap > width + gizmo._MARK_OFFSET_PX * 0.7, gap

    # 12. Ctrl on a corner (perspective): the box's corner keeps the quad
    #     convex, so the corner stops before the middle; the drawn box keeps
    #     the same gap on every side.
    square = [Vector(q) for q in source]
    limits = gizmo._convex_limits(square, 2)
    assert near(gizmo._keep_convex(Vector((1.5, 1.2)), limits), (1.5, 1.2))
    stopped = gizmo._keep_convex(Vector((-1.0, -1.0)), limits)
    assert stopped is not None and stopped.x + stopped.y > 1.0 + 1.0e-6, stopped
    pulled = list(square)
    pulled[2] = stopped
    hp = gizmo.h_from_points(source, pulled)
    for q in ((0.5, 0.5), (0.1, 0.9), (0.9, 0.1), (0.99, 0.99)):
        assert (gizmo.h_apply(hp, q) - Vector((0.5, 0.5))).length < 1.0, q
    flat = gizmo.Plane(Vector((0.0, 0.0, 0.0)), Vector((1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)))
    hq = gizmo.h_from_points(source, quad)
    corners = gizmo._frame_corners(hq, (0.0, 1.0, 0.0, 1.0), project, flat)
    inner = [Vector(gizmo.h_apply(hq, q)) * 100.0 for q in source]
    screen = [c * 100.0 for c in corners]
    for k in range(4):
        a, b = screen[k], screen[(k + 1) % 4]
        gap = min(gizmo._segment_distance(p, a, b) for p in (inner[k], inner[(k + 1) % 4]))
        assert abs(gap - gizmo._MARGIN_PX) < 0.05, (k, gap)

    print("FBPTEST gp shape gizmo: PASS")
except Exception:
    traceback.print_exc()
    sys.exit(1)
