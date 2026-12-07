"""Shape gizmo for Grease Pencil Draw mode with the Select tools (Blender 5.3).

A box around the selected strokes of the active layer, a little larger than
them so it never covers them:

- corner squares scale (Shift: keep proportions, Alt: from the pivot), with
  Ctrl they move only their corner: a perspective deformation (the corner
  stops before the box would fold inward);
- side bars scale on one axis (Shift, Alt as above), with Ctrl they slide
  along themselves and slant the selection;
- the circle above the box rotates the box and the selection around the
  pivot (Ctrl: 15 degree steps, Shift: 1 degree); with Blender's own G, R
  and S the box follows the selection;
- the triangle under the box rotates only the box, not the selection;
- the cross is the pivot: drag it, it snaps to the box's center, corners and
  sides and shows its guides (Ctrl: free);
- the box outline moves the selection.

Ctrl, Alt and Shift work also when held before the click. The box keeps its
own rotation, slant and perspective while the selection stays the same; a new
selection (or Reset Gizmo in the header) starts from a box around the strokes
again.

When the selection is one shape drawn with the shape tools, the shape keeps
its own settings, with handles for them:

- a dot inside the first corner: drag it toward the inside or the outside of
  the corner to round it more or less;
- an arc outside the next corner (clockwise from the top) of polygons and
  stars: turn it clockwise to add sides or points, back to remove them;
- a chevron in the first valley of stars: drag it in or out for the inner
  radius;
- the dot at the top of an arc for its curvature and the squares at the ends
  of lines, arrows and arcs.

A shape whose points were edited by hand, a polyline and a smooth line are
moved as points. Points and handles are not shown in Draw mode.

The Select tools' header has, at its left, the Shape Gizmo toggle, Reset
Gizmo and the gizmo's Location, Rotation and Scale since the selection was
made.
"""

from __future__ import annotations

import math

import blf
import bpy
import gpu
from bpy.props import IntProperty
from bpy.types import Gizmo, GizmoGroup, Operator, Panel
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector, geometry
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once
from ._shared.registration import register_classes, unregister_classes

from . import shape_tools as shapes
from .quick_shape import _curve_point_range, _layer_to_world

SELECT_TOOLS = frozenset({"builtin.select", "builtin.select_box", "builtin.select_lasso", "builtin.select_circle"})

# Parts of the gizmo.
PIVOT, CORNER, SIDE, ROTATE, COUNT, INNER, ROUND, BULGE, END, EDGE, SPIN = (
    0, 1, 5, 9, 10, 11, 12, 13, 14, 16, 17,
)
_MAX_PARTS = SPIN + 1

_HIT_PX = 8.0
_SQUARE_PX = 5.0
_STALK_PX = 22.0
_MARGIN_PX = 12.0
_ROUND_MARGIN_PX = 14.0
_MARK_OFFSET_PX = 11.0  # gap between the stroke's edge and a corner mark
_COUNT_STEP = math.radians(15.0)
_SNAP_PX = 14.0
_MITER_LIMIT = 8.0  # how far a sharp corner of the box may reach, in margins
_CONVEX_ROOM = 0.1  # a corner stops this far (of its start) from bending the box inward

COLOR_LINE = (0.5, 0.5, 0.5, 0.9)
COLOR_SQUARE = (0.36, 0.36, 0.36, 1.0)
COLOR_BORDER = (0.12, 0.12, 0.12, 1.0)
COLOR_PILL = (0.15, 0.15, 0.15, 1.0)
COLOR_PILL_BORDER = (0.36, 0.36, 0.36, 1.0)
COLOR_WHITE = (0.95, 0.95, 0.95, 1.0)
COLOR_ACTIVE = (1.0, 0.62, 0.05, 1.0)
COLOR_GUIDE = (1.0, 0.62, 0.05, 0.55)

# Part under the mouse, and the edit being dragged (with the box to draw).
_HOVER = {"part": -1}
_ACTIVE = {}
# The gizmo of the current selection: its plane, box, homography, pivot,
# the strokes' fingerprint and the totals shown in the header.
_STATE = {}


# -- plane and homography ---------------------------------------------------------


class Plane:
    """An orthonormal frame: world points to 2D plane coordinates and back."""

    def __init__(self, origin, x_axis, y_axis):
        self.origin = Vector(origin)
        self.x = Vector(x_axis).normalized()
        y = Vector(y_axis) - self.x * Vector(y_axis).dot(self.x)
        self.y = y.normalized()
        self.n = self.x.cross(self.y).normalized()

    def to2d(self, point):
        d = point - self.origin
        return Vector((d.dot(self.x), d.dot(self.y)))

    def height(self, point):
        return (point - self.origin).dot(self.n)

    def to3d(self, q, height=0.0):
        return self.origin + self.x * q[0] + self.y * q[1] + self.n * height

    def vector3d(self, q):
        return self.x * q[0] + self.y * q[1]


def h_apply(h, q):
    v = h @ Vector((q[0], q[1], 1.0))
    w = v.z if abs(v.z) > 1.0e-12 else math.copysign(1.0e-12, v.z or 1.0)
    return Vector((v.x / w, v.y / w))


def h_affine(x_axis, y_axis, center):
    return Matrix((
        (x_axis[0], y_axis[0], center[0]),
        (x_axis[1], y_axis[1], center[1]),
        (0.0, 0.0, 1.0),
    ))


def h_is_affine(h):
    w = h[2][2] if abs(h[2][2]) > 1.0e-12 else 1.0
    return abs(h[2][0] / w) < 1.0e-9 and abs(h[2][1] / w) < 1.0e-9


def h_linear(h):
    """2x2 linear part of an affine homography, as two column vectors."""
    w = h[2][2] if abs(h[2][2]) > 1.0e-12 else 1.0
    return Vector((h[0][0] / w, h[1][0] / w)), Vector((h[0][1] / w, h[1][1] / w))


def _solve(rows, values):
    n = len(values)
    m = [list(row) + [values[i]] for i, row in enumerate(rows)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1.0e-12:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c and m[r][c] != 0.0:
                f = m[r][c] / m[c][c]
                for k in range(c, n + 1):
                    m[r][k] -= f * m[c][k]
    return [m[i][n] / m[i][i] for i in range(n)]


def h_from_points(source, target):
    """Homography taking the 4 ``source`` points to the 4 ``target`` points."""
    rows, values = [], []
    for (x, y), (u, v) in zip(source, target):
        rows.append([x, y, 1.0, 0.0, 0.0, 0.0, -u * x, -u * y])
        values.append(u)
        rows.append([0.0, 0.0, 0.0, x, y, 1.0, -v * x, -v * y])
        values.append(v)
    s = _solve(rows, values)
    if s is None:
        return None
    return Matrix(((s[0], s[1], s[2]), (s[3], s[4], s[5]), (s[6], s[7], 1.0)))


def _rotation2(angle):
    c, s = math.cos(angle), math.sin(angle)
    return Matrix(((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0)))


def _translation2(d):
    return Matrix(((1.0, 0.0, d[0]), (0.0, 1.0, d[1]), (0.0, 0.0, 1.0)))


def _about(point, h):
    return _translation2(point) @ h @ _translation2(-Vector(point))


# -- target: what the gizmo edits ------------------------------------------------


def _active_tool_id(context):
    try:
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    except DATA_ERRORS:
        return ""
    return tool.idname if tool is not None else ""


def tool_mode(context):
    """"select" with a Select tool (the gizmo of the selection), "shape" with
    a shape tool (the controls of the shape just drawn), else None."""
    tool = _active_tool_id(context)
    if tool in SELECT_TOOLS:
        return "select"
    if tool in shapes.TOOL_IDS.values():
        return "shape"
    return None


# Kinds whose own controls show while their tool is active.
CONTROL_PARTS = frozenset({COUNT, INNER, ROUND, BULGE})


def gizmo_enabled(context):
    if context.mode != "PAINT_GREASE_PENCIL":
        return False
    obj = context.active_object
    if obj is None or obj.type != "GREASEPENCIL":
        return False
    mode = tool_mode(context)
    _watch_tool(context, mode)
    if mode == "shape":
        return bool(shapes._LAST)
    settings = shapes.tool_settings(context)
    return mode == "select" and settings is not None and settings.show_gizmo


# -- the last shape drawn: its controls, and its selection --------------------------

_TOOL = {"mode": None}


def _last_shape_strokes(context, drawing):
    last = shapes._LAST
    if not last or last.get("drawing") != int(drawing.as_pointer()):
        return []
    obj = context.active_object
    if obj is None or obj.name != last.get("object") or obj.data.layers.active is None or obj.data.layers.active.name != last.get("layer"):
        return []
    return shapes.find_shape_strokes(drawing, last["id"])


def _watch_tool(context, mode):
    """Switching to a Select tool selects the shape just drawn (once)."""
    previous = _TOOL["mode"]
    _TOOL["mode"] = mode
    if mode != "select" or previous == "select":
        return
    settings = shapes.tool_settings(context)
    last = shapes._LAST
    if settings is None or not settings.select_last_shape or not last or last.get("selected"):
        return
    if not bpy.app.timers.is_registered(_select_last_shape):
        bpy.app.timers.register(_select_last_shape, first_interval=0.0)


def _select_last_shape():
    context = bpy.context
    last = shapes._LAST
    if not last or last.get("selected") or context.mode != "PAINT_GREASE_PENCIL":
        return None
    obj = context.active_object
    layer = obj.data.layers.active if obj is not None and obj.type == "GREASEPENCIL" else None
    frame = layer.current_frame() if layer is not None else None
    drawing = frame.drawing if frame is not None else None
    if drawing is None:
        return None
    try:
        strokes = _last_shape_strokes(context, drawing)
        if strokes:
            _deselect_all(drawing)
            for index in strokes:
                _select_stroke(drawing, index)
            last["selected"] = True
            drawing.tag_positions_changed()
    except DATA_ERRORS:
        return None
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
    return None


def _selected_strokes(drawing):
    count = len(drawing.strokes)
    if count == 0:
        return []
    attribute = drawing.attributes.get(".selection")
    if attribute is None:
        return list(range(count))
    values = [False] * len(attribute.data)
    try:
        attribute.data.foreach_get("value", values)
    except (TypeError, *DATA_ERRORS):
        values = [bool(item.value) for item in attribute.data]
    if attribute.domain == "CURVE":
        return [i for i in range(count) if values[i]]
    offsets = [0] * (count + 1)
    drawing.curve_offsets.foreach_get("value", offsets)
    return [i for i in range(count) if any(values[offsets[i]:offsets[i + 1]])]


def _all_positions(drawing):
    """All point positions of the drawing, as an (n, 3) array."""
    import numpy  # lazy: loading the add-on must not import numpy
    data = drawing.attributes["position"].data
    flat = numpy.empty(3 * len(data), dtype=numpy.float32)
    try:
        data.foreach_get("vector", flat)
    except (TypeError, *DATA_ERRORS):
        flat = numpy.array([c for item in data for c in item.vector], dtype=numpy.float32)
    return flat.reshape(-1, 3)


def _range_indices(ranges):
    """Point indices of the curve ranges, and each one's place in its curve."""
    import numpy  # lazy: loading the add-on must not import numpy
    if not ranges:
        return numpy.empty(0, dtype=numpy.int64), numpy.empty(0)
    indices = numpy.concatenate([numpy.arange(first, last) for first, last in ranges])
    places = numpy.concatenate([numpy.arange(last - first) for first, last in ranges])
    return indices, places.astype(numpy.float64)


class Target:
    """The strokes under the gizmo, in world space, and the gizmo's frame."""

    def __init__(self):
        self.obj = self.layer = self.drawing = None
        self.to_world = self.to_layer = None
        self.strokes = []
        self.shape = None  # dict from shapes.read_shape, axes in world space
        self.parametric = False
        self.plane = None
        self.point_source = None  # (positions, ranges, to_world)
        self._points = None
        self.controls_only = False  # a shape tool: only the shape's own controls
        self.key = None
        self.check = 0.0
        # The gizmo: local box coordinates to plane coordinates.
        self.h = Matrix.Identity(3)
        self.box = (0.0, 0.0, 0.0, 0.0)  # min x, max x, min y, max y (local)
        self.pivot = None

    @property
    def points(self):
        """World points of the strokes."""
        if self._points is None:
            self._points = _world_points(*self.point_source) if self.point_source else []
        return self._points

    @points.setter
    def points(self, value):
        self._points = value

    # Shape frame helpers (parametric shapes).
    def shape_world(self, x, y):
        shape = self.shape
        return shape["center"] + shape["x_axis"] * x + shape["y_axis"] * y

    # Gizmo helpers.
    def local_to_world(self, q):
        return self.plane.to3d(h_apply(self.h, q))

    def world_to_local(self, point):
        return h_apply(self.h.inverted_safe(), self.plane.to2d(point))

    def copy(self):
        other = Target()
        other.__dict__.update(self.__dict__)
        return other


def _fingerprint(positions, ranges):
    """A number that changes when any point of the ranges moves."""
    import numpy  # lazy: loading the add-on must not import numpy
    indices, places = _range_indices(ranges)
    if not len(indices):
        return 0.0
    p = positions[indices].astype(numpy.float64)
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    return float(len(indices) * 0.001 + numpy.sum(x + 1.618 * y + 2.718 * z + 0.01 * places * (x - y)))


def _world_points(positions, ranges, to_world):
    import numpy  # lazy: loading the add-on must not import numpy
    indices, _places = _range_indices(ranges)
    if not len(indices):
        return []
    p = positions[indices].astype(numpy.float64)
    m = numpy.array(to_world, dtype=numpy.float64)
    world = p @ m[:3, :3].T + m[:3, 3]
    return [Vector(row) for row in world]


def _read_shape_frame(target, strokes):
    """The shape of ``strokes`` (one shape), its frame in world space and its
    plane; the target is parametric when the shape was not edited by hand."""
    drawing = target.drawing
    linear = target.to_world.to_3x3()
    shape = shapes.read_shape(drawing, strokes[0])
    if shape is None:
        return
    for index in strokes[1:]:
        other = shapes.read_shape(drawing, index)
        if other is None or other["params"].get("edited"):
            shape["params"]["edited"] = True
    center = target.to_world @ shape["center"]
    u, v = linear @ shape["u"], linear @ shape["v"]
    x_axis = u.normalized() if u.length > 1.0e-12 else None
    y_axis = v.normalized() if v.length > 1.0e-12 else None
    if x_axis is not None and y_axis is not None and abs(x_axis.dot(y_axis)) < 1.0e-3:
        shape["center"], shape["rx"], shape["ry"] = center, u.length, v.length
        shape["x_axis"] = x_axis
        shape["y_axis"] = (y_axis - x_axis * y_axis.dot(x_axis)).normalized()
        target.shape = shape
        target.parametric = not shape["params"]["edited"]
        target.plane = Plane(center, shape["x_axis"], shape["y_axis"])


def _retag_shape(target, m):
    """Blender's G, R or S moved a whole shape without changing its form:
    move its frame along, so it keeps its settings and handles."""
    plane = _STATE["plane"]
    drawing = target.drawing
    attributes = drawing.attributes
    to_world, to_layer = target.to_world, target.to_layer

    def through(layer_point):
        world = to_world @ layer_point
        return to_layer @ plane.to3d(h_apply(m, plane.to2d(world)), plane.height(world))

    for index in target.strokes:
        center = Vector(attributes["fbp_shape_center"].data[index].vector)
        moved = through(center)
        for name in ("fbp_shape_u", "fbp_shape_v"):
            axis = Vector(attributes[name].data[index].vector)
            attributes[name].data[index].vector = through(center + axis) - moved
        attributes["fbp_shape_center"].data[index].vector = moved
        attributes["fbp_shape_check"].data[index].value = shapes.stroke_checksum(drawing, index)
    target.shape, target.parametric = None, False
    _read_shape_frame(target, target.strokes)


def _shape_through(target, m):
    """The target's shape moved by ``m`` (in the gizmo's plane), in memory."""
    plane = _STATE["plane"]
    shape = target.shape

    def through(world):
        return plane.to3d(h_apply(m, plane.to2d(world)), plane.height(world))

    center = shape["center"]
    moved = through(center)
    u = through(center + shape["x_axis"] * shape["rx"]) - moved
    v = through(center + shape["y_axis"] * shape["ry"]) - moved
    if u.length < 1.0e-12 or v.length < 1.0e-12:
        return
    shape["center"], shape["rx"], shape["ry"] = moved, u.length, v.length
    shape["x_axis"], shape["y_axis"] = u.normalized(), v.normalized()
    target.parametric = True


def _apply_retag():
    m = _STATE.pop("retag", None)
    if m is None:
        return None
    try:
        target = read_target(bpy.context)
        if target is not None and target.shape is not None:
            _retag_shape(target, m)
            _STATE["parametric"] = target.parametric
    except (KeyError, AttributeError, *DATA_ERRORS):
        return None
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()
    return None


def read_target(context, region=None, rv3d=None):
    obj = context.active_object
    if obj is None or obj.type != "GREASEPENCIL":
        return None
    layer = obj.data.layers.active
    if layer is None or layer.lock or getattr(layer, "hide", False):
        return None
    frame = layer.current_frame()
    drawing = frame.drawing if frame is not None else None
    if drawing is None:
        return None
    controls = tool_mode(context) == "shape"
    strokes = _last_shape_strokes(context, drawing) if controls else _selected_strokes(drawing)
    if not strokes:
        return None
    target = Target()
    target.controls_only = controls
    target.obj, target.layer, target.drawing = obj, layer, drawing
    target.to_world = _layer_to_world(obj, layer)
    target.to_layer = target.to_world.inverted_safe()
    shape_ids = set()
    attribute = drawing.attributes.get("fbp_shape_id")
    if attribute is not None and attribute.domain == "CURVE":
        shape_ids = {int(attribute.data[i].value) for i in strokes}
    shape_key = None
    if len(shape_ids) == 1 and 0 not in shape_ids:
        shape_id = next(iter(shape_ids))
        shape_key = ("shape", shape_id)
        strokes = shapes.find_shape_strokes(drawing, shape_id)
        _read_shape_frame(target, strokes)
    target.strokes = strokes
    if target.plane is None:
        same = _STATE.get("drawing") == int(drawing.as_pointer()) and _STATE.get("plane") is not None
        if same:
            target.plane = _STATE["plane"]
        else:
            if region is None or rv3d is None:
                return None
            origin, x_axis, y_axis, _normal = shapes.drawing_plane(context, region, rv3d, obj)
            target.plane = Plane(origin, x_axis, y_axis)
    positions = _all_positions(drawing)
    ranges = [_curve_point_range(drawing, index) for index in strokes]
    if not any(last > first for first, last in ranges):
        return None
    # The world points are made only when they are needed (a new selection,
    # an outside change): not on every redraw.
    target.point_source = (positions, ranges, target.to_world)
    target.check = _fingerprint(positions, ranges)
    target.key = (obj.name, layer.name, "controls" if controls else "", shape_key or tuple(strokes))
    _attach_state(target)
    return target


def _fit(target, angle):
    """A box around the points, turned by ``angle`` in the plane: (h, box)."""
    plane = target.plane
    rotation = _rotation2(angle)
    back = _rotation2(-angle)
    flat = [h_apply(back, plane.to2d(p)) for p in target.points]
    xs, ys = [q.x for q in flat], [q.y for q in flat]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    center = h_apply(rotation, (cx, cy))
    h = h_affine(h_apply(rotation, (1.0, 0.0)), h_apply(rotation, (0.0, 1.0)), center)
    box = (min(xs) - cx, max(xs) - cx, min(ys) - cy, max(ys) - cy)
    return h, box


def _zero_totals():
    return {"location": Vector((0.0, 0.0)), "rotation": 0.0, "scale": [1.0, 1.0]}


def _attach_state(target):
    """Give the target the gizmo of its selection: the one kept for it, a
    new one for a new selection, a refitted one after an outside change."""
    pointer = int(target.drawing.as_pointer())
    if _STATE.get("key") != target.key or _STATE.get("drawing") != pointer:
        had_totals = _STATE.get("totals") is not None and _STATE["totals"] != _zero_totals()
        _STATE.clear()
        h, box = _fit(target, 0.0)
        _STATE.update(
            key=target.key, drawing=pointer, plane=target.plane, h=h, box=box,
            pivot=target.plane.to3d(h_apply(h, (0.0, 0.0))), check=target.check,
            totals=_zero_totals(), angle=0.0, points=_plane_points(target),
            parametric=target.parametric,
        )
        if had_totals:
            _schedule_header_sync()
    elif _STATE.get("refit") or abs(_STATE.get("check", 0.0) - target.check) > 1.0e-6 * max(1.0, abs(target.check)):
        # The shape's settings changed (keep the pivot), or the strokes were
        # changed by something else, as Undo: a box around them again.
        keep_pivot = _STATE.pop("refit", False)
        if keep_pivot or not _follow(target):
            _STATE["plane"] = target.plane
            h, box = _fit(target, _STATE.get("angle", 0.0) if target.shape is None else 0.0)
            pivot = _STATE["pivot"] if keep_pivot else target.plane.to3d(h_apply(h, (0.0, 0.0)))
            _STATE.update(h=h, box=box, pivot=pivot)
        _STATE.update(check=target.check, points=_plane_points(target), parametric=target.parametric or "retag" in _STATE)
    elif target.shape is not None and _STATE.get("plane") is not target.plane:
        # A shape is read again each time: keep the gizmo in the plane it
        # was made in, as long as the shape did not change.
        target.plane = _STATE["plane"]
    if "retag" in _STATE and target.shape is not None and not target.parametric:
        # Blender's G/R/S is still moving the shape and its frame is not
        # written yet: show it where it is, so the gizmo does not flicker.
        _shape_through(target, _STATE["retag"])
    # The gizmo's box is kept in its own plane.
    target.plane = _STATE["plane"]
    target.h = _STATE["h"]
    target.box = _STATE["box"]
    target.pivot = _STATE["pivot"]


def _plane_points(target):
    plane = _STATE.get("plane") or target.plane
    return [plane.to2d(p) for p in target.points]


def _follow(target):
    """The strokes were moved, turned or scaled by something else (Blender's
    G, R, S): the gizmo follows them when an affine map explains the change.
    Returns False when it does not (a new box is fitted)."""
    before = _STATE.get("points")
    plane = _STATE.get("plane")
    if not before or plane is None or len(before) != len(target.points) or len(before) < 3:
        return False
    after = [plane.to2d(p) for p in target.points]
    # Least squares affine map: after = A @ (before, 1).
    sums = [[0.0] * 3 for _ in range(3)]
    rhs_x, rhs_y = [0.0] * 3, [0.0] * 3
    for b, a in zip(before, after):
        row = (b.x, b.y, 1.0)
        for i in range(3):
            for j in range(3):
                sums[i][j] += row[i] * row[j]
            rhs_x[i] += row[i] * a.x
            rhs_y[i] += row[i] * a.y
    first = _solve(sums, rhs_x)
    second = _solve(sums, rhs_y)
    if first is None or second is None:
        return False
    m = Matrix(((first[0], first[1], first[2]), (second[0], second[1], second[2]), (0.0, 0.0, 1.0)))
    size = max(max((p - before[0]).length for p in before), 1.0e-9)
    if any((h_apply(m, b) - a).length > 1.0e-4 * size for b, a in zip(before, after)):
        return False
    if target.shape is not None and not target.parametric and _STATE.get("parametric") and _similarity(h_linear(m), 1.0e-4):
        try:
            _retag_shape(target, m)
        except AttributeError:
            # Not while the viewport draws: right after it.
            _STATE["retag"] = m @ _STATE.get("retag", Matrix.Identity(3))
            if not bpy.app.timers.is_registered(_apply_retag):
                bpy.app.timers.register(_apply_retag, first_interval=0.0)
        except (KeyError, *DATA_ERRORS):
            pass
    pivot = _STATE["pivot"]
    pivot2 = plane.to2d(pivot)
    moved = h_apply(m, pivot2)
    _STATE["h"] = m @ _STATE["h"]
    _STATE["pivot"] = plane.to3d(moved, plane.height(pivot))
    angle = math.atan2(m[1][0] - m[0][1], m[0][0] + m[1][1])
    totals = _STATE.get("totals") or _zero_totals()
    _STATE["totals"] = _totals_plus(totals, location=moved - pivot2, rotation=angle)
    _STATE["angle"] = _STATE.get("angle", 0.0) + angle
    _schedule_header_sync()
    return True


def reset_state():
    _STATE.clear()


# -- screen layout of the parts -------------------------------------------------


def _screen(region, rv3d, point):
    result = view3d_utils.location_3d_to_region_2d(region, rv3d, point)
    return Vector((result.x, result.y)) if result is not None else None


def _end_kinds(target):
    return target.parametric and target.shape["kind"] in (shapes.LINE, shapes.ARROW, shapes.ARC)


def _cross2(a, b):
    return a[0] * b[1] - a[1] * b[0]


def _frame_corners(h, box, project, plane, margin_px=_MARGIN_PX):
    """The corners of ``box`` through ``h`` with each side pushed out by
    ``margin_px`` on screen, in plane coordinates: the same gap all around
    the selection, also when the box is in perspective. None off screen."""
    x0, x1, y0, y1 = box
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    step = max(x1 - x0, y1 - y0, 1.0e-6) * 1.0e-3
    # Bottom, right, top, left: a point, the side's direction and outward.
    sides = (
        ((cx, y0), (1.0, 0.0), (0.0, -1.0)), ((x1, cy), (0.0, 1.0), (1.0, 0.0)),
        ((cx, y1), (1.0, 0.0), (0.0, 1.0)), ((x0, cy), (0.0, 1.0), (-1.0, 0.0)),
    )
    lines = []
    for middle, along, out in sides:
        m = h_apply(h, middle)
        d = h_apply(h, (middle[0] + along[0] * step, middle[1] + along[1] * step)) - h_apply(h, (middle[0] - along[0] * step, middle[1] - along[1] * step))
        o = h_apply(h, (middle[0] + out[0] * step, middle[1] + out[1] * step)) - h_apply(h, (middle[0] - out[0] * step, middle[1] - out[1] * step))
        if d.length < 1.0e-15:
            if o.length < 1.0e-15:
                return None
            d = Vector((-o.y, o.x))
        d.normalize()
        normal = Vector((-d.y, d.x))
        if normal.dot(o) < 0.0:
            normal.negate()
        a, b = project(plane.to3d(m)), project(plane.to3d(m + normal * step))
        if a is None or b is None:
            return None
        px = (b - a).length / step
        offset = margin_px / px if px > 1.0e-12 else 0.0
        lines.append((m + normal * offset, d, normal, offset))
    corners = []
    for j, source in enumerate(((x0, y0), (x1, y0), (x1, y1), (x0, y1))):
        p1, d1, n1, o1 = lines[j - 1]
        p2, d2, n2, o2 = lines[j]
        q = h_apply(h, source)
        limit = _MITER_LIMIT * max(o1, o2)
        denominator = _cross2(d1, d2)
        corner = None
        if abs(denominator) > 1.0e-9:
            corner = p1 + d1 * (_cross2(p2 - p1, d2) / denominator)
        if corner is None or (corner - q).length > limit:
            # Nearly parallel sides: a short corner, not a long spike.
            push = (corner - q) if corner is not None else (n1 * o1 + n2 * o2)
            corner = q + push.normalized() * min(push.length, limit) if push.length > 1.0e-15 else q
        corners.append(corner)
    return corners


def gizmo_frame(target, region, rv3d):
    """The box as drawn: with its margin, in local, plane, world and screen
    space, with the pivot's snap targets."""
    project = lambda p: _screen(region, rv3d, p)  # noqa: E731
    plane = target.plane
    corners = _frame_corners(target.h, target.box, project, plane)
    if corners is None:
        return None
    inverse = target.h.inverted_safe()
    local = [tuple(h_apply(inverse, c)) for c in corners]
    xs, ys = [q[0] for q in local], [q[1] for q in local]
    box = (min(xs), max(xs), min(ys), max(ys))
    world = [plane.to3d(c) for c in corners]
    screen = [project(p) for p in world]
    if any(s is None for s in screen):
        return None
    x0, x1, y0, y1 = target.box
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0

    def middle(a, b):
        return ((local[a][0] + local[b][0]) / 2.0, (local[a][1] + local[b][1]) / 2.0)

    targets_local = [
        local[3], middle(3, 2), local[2],
        middle(3, 0), (cx, cy), middle(1, 2),
        local[0], middle(0, 1), local[1],
    ]
    targets = [target.local_to_world(q) for q in targets_local]
    return {
        "box": box, "local": local, "plane": corners, "world": world, "screen": screen,
        "targets": targets, "s_targets": [project(p) for p in targets],
        "center": project(target.local_to_world((cx, cy))),
    }


def _convex_limits(quad, n):
    """Where corner ``n`` of ``quad`` may go so that the quad stays convex,
    with some room: three half planes (unit normal, offset), p . n >= c."""
    a, p, b, c = quad[n - 1], quad[n], quad[(n + 1) % 4], quad[(n + 2) % 4]
    area = sum(_cross2(quad[i], quad[(i + 1) % 4]) for i in range(4))
    s = 1.0 if area >= 0.0 else -1.0
    lines = []
    for origin, direction, sign in ((a, a - c, s), (a, b - a, -s), (b, c - b, s)):
        if direction.length < 1.0e-12:
            continue
        normal = Vector((-direction.y, direction.x)) * (sign / direction.length)
        lines.append((normal, normal.dot(origin)))
    if not lines:
        return []
    room = min(normal.dot(p) - offset for normal, offset in lines)
    room = max(room, 0.0) * _CONVEX_ROOM
    return [(normal, offset + room) for normal, offset in lines]


def _keep_convex(point, limits, tolerance=1.0e-5):
    """The nearest place to ``point`` inside the limits."""
    # mathutils keeps single precision floats: a point put on a line is on it
    # only within a relative error of about 1e-7.
    def inside(q):
        return all(normal.dot(q) >= offset - tolerance * (1.0 + abs(offset) + q.length) for normal, offset in limits)

    if inside(point):
        return point
    candidates = [point + normal * (offset - normal.dot(point)) for normal, offset in limits]
    for i in range(len(limits)):
        for j in range(i + 1, len(limits)):
            (n1, c1), (n2, c2) = limits[i], limits[j]
            denominator = _cross2(n1, n2)
            if abs(denominator) > 1.0e-12:
                candidates.append(Vector(((c1 * n2.y - c2 * n1.y) / denominator, (n1.x * c2 - n2.x * c1) / denominator)))
    candidates = [q for q in candidates if inside(q)]
    if not candidates:
        return None
    return min(candidates, key=lambda q: (q - point).length)


def _shape_vertices(shape):
    """Outline vertices of a rectangle, polygon or star, in shape coordinates,
    clockwise from the top (the rectangle from its top left corner)."""
    kind, rx, ry = shape["kind"], shape["rx"], shape["ry"]
    params = shape["params"]
    if kind == shapes.RECT:
        return [(-rx, ry), (rx, ry), (rx, -ry), (-rx, -ry)]
    if kind == shapes.POLYGON:
        sides = max(3, int(params.get("sides", 3)))
        return [
            (rx * math.cos(math.pi / 2.0 - 2.0 * math.pi * k / sides), ry * math.sin(math.pi / 2.0 - 2.0 * math.pi * k / sides))
            for k in range(sides)
        ]
    if kind == shapes.STAR:
        points = max(3, int(params.get("sides", 5)))
        inner = max(0.01, params.get("inner", 0.5))
        result = []
        for k in range(points * 2):
            angle = math.pi / 2.0 - math.pi * k / points
            scale = 1.0 if k % 2 == 0 else inner
            result.append((rx * scale * math.cos(angle), ry * scale * math.sin(angle)))
        return result
    return []


def _corner_screen(target, project, vertices, index):
    """A corner on screen: (vertex, unit directions of its two sides, unit
    bisector between them), or None."""
    count = len(vertices)
    v = project(target.shape_world(*vertices[index]))
    p = project(target.shape_world(*vertices[index - 1]))
    n = project(target.shape_world(*vertices[(index + 1) % count]))
    if v is None or p is None or n is None:
        return None
    e1, e2 = p - v, n - v
    if e1.length < 1.0e-6 or e2.length < 1.0e-6:
        return None
    e1, e2 = e1.normalized(), e2.normalized()
    bisector = e1 + e2
    if bisector.length < 1.0e-6:
        return None
    return v, e1, e2, bisector.normalized()


def _round_handle(target, project):
    """The roundness dot: inside the first corner, further in as the corner
    gets rounder. (vertex, inward direction, margin, span) in screen space."""
    vertices = _shape_vertices(target.shape)
    if not vertices:
        return None
    corner = _corner_screen(target, project, vertices, 0)
    center = project(target.shape_world(0.0, 0.0))
    if corner is None or center is None:
        return None
    v, _e1, _e2, inward = corner
    span = max(0.0, (center - v).length * 0.55 - _ROUND_MARGIN_PX)
    return v, inward, _ROUND_MARGIN_PX, span


def _stroke_radius_px(target, project):
    """Half the width of the shape's line, in pixels."""
    try:
        index = shapes.find_shape_strokes(target.drawing, target.shape["id"])[0]
        radius = target.drawing.strokes[index].points[0].radius * target.to_world.median_scale
    except (IndexError, KeyError, *DATA_ERRORS):
        return 0.0
    a = project(target.shape_world(0.0, 0.0))
    b = project(target.shape_world(1.0, 0.0))
    if a is None or b is None:
        return 0.0
    return radius * (b - a).length


def _walk(points, start, step, length):
    """Points along a closed outline from ``start``, one way, until
    ``length`` pixels."""
    count = len(points)
    result = [points[start]]
    left = length
    i = start
    for _ in range(count - 1):
        j = (i + step) % count
        segment = points[j] - points[i]
        if segment.length >= left:
            result.append(points[i] + segment * (left / max(segment.length, 1.0e-9)))
            return result
        left -= segment.length
        result.append(points[j])
        i = j
    return result


def _offset_line(line, outward, distance):
    """``line`` moved ``distance`` pixels to its outer side, with round
    joins, so it keeps clear of sharp corners."""
    result = []
    count = len(line)
    for i in range(count):
        normals = []
        for a, b in ((i - 1, i), (i, i + 1)):
            if 0 <= a and b < count and (line[b] - line[a]).length > 1.0e-6:
                normals.append(outward(line[b] - line[a]))
        if not normals:
            continue
        if len(normals) == 1:
            result.append(line[i] + normals[0] * distance)
            continue
        n1, n2 = normals
        if (line[i + 1] - line[i]).dot(n1) > 1.0e-6 * (line[i + 1] - line[i]).length:
            # A hollow corner: the two sides' offsets meet in one point.
            middle = n1 + n2
            if middle.length > 1.0e-6:
                reach = min(distance / max(middle.normalized().dot(n1), 0.25), 4.0 * distance)
                result.append(line[i] + middle.normalized() * reach)
            continue
        turn = math.atan2(n1.x * n2.y - n1.y * n2.x, n1.dot(n2))
        steps = max(1, int(abs(turn) / math.radians(12.0)))
        start = math.atan2(n1.y, n1.x)
        for k in range(steps + 1):
            t = start + turn * k / steps
            result.append(line[i] + Vector((math.cos(t), math.sin(t))) * distance)
    # Inside a hollow corner the two sides' offsets cross: drop what comes
    # closer to the line than ``distance``.
    segments = list(zip(line, line[1:]))
    return [p for p in result if min(_segment_distance(p, a, b) for a, b in segments) >= distance * 0.98]


def _outline_mark(target, project, vertices, index, inside=False):
    """A mark along the shape's own outline at one corner, outside the line
    (``inside``: inside it) with a margin: it follows the corner's rounding
    and size."""
    shape = target.shape
    params = dict(shape["params"], rx=shape["rx"], ry=shape["ry"])
    strokes = shapes.shape_strokes_2d(shape["kind"], params)
    if not strokes:
        return []
    outline = []
    for _left, point, _right in strokes[0][0]:
        screen = project(target.shape_world(*point))
        if screen is None:
            return []
        if not outline or (screen - outline[-1]).length > 0.5:
            outline.append(screen)
    corner = project(target.shape_world(*vertices[index]))
    if len(outline) < 3 or corner is None:
        return []
    area = sum(a.x * b.y - b.x * a.y for a, b in zip(outline, outline[1:] + outline[:1]))

    def outward(direction):
        d = direction.normalized()
        normal = Vector((-d.y, d.x)) if area < 0.0 else Vector((d.y, -d.x))
        return -normal if inside else normal

    nearest = min(range(len(outline)), key=lambda i: (outline[i] - corner).length)
    count = len(vertices)
    neighbors = (project(target.shape_world(*vertices[(index + k) % count])) for k in (-1, 1))
    side_px = min((n - corner).length if n is not None else 0.0 for n in neighbors)
    distance = _stroke_radius_px(target, project) + _MARK_OFFSET_PX
    # Long enough to show the corner's rounding, and to reach out of a
    # hollow corner (a star's valley).
    half = max(10.0, 1.5 * distance, min(45.0, side_px * (0.16 + 0.3 * params.get("roundness", 0.0))))
    half = min(half, side_px * 0.5) if side_px > 0.0 else half
    back = _walk(outline, nearest, -1, half)
    ahead = _walk(outline, nearest, 1, half)
    line = list(reversed(back[1:])) + ahead
    return _offset_line(line, outward, distance)


def _count_index(kind):
    """The corner of the side or point count: the first one clockwise after
    the top."""
    return 2 if kind == shapes.STAR else 1


def layout_parts(target, region, rv3d):
    """Screen positions of the parts: [(part, shape, data)]; draw order."""
    project = lambda p: _screen(region, rv3d, p)  # noqa: E731
    frame = gizmo_frame(target, region, rv3d)
    if frame is None:
        return []
    corners = frame["screen"]
    ends = _end_kinds(target)
    parts = []
    if not ends:
        parts.append((EDGE, "box", corners))
    center = frame["center"] or sum(corners, Vector((0.0, 0.0))) / 4.0
    bottom = (corners[0] + corners[1]) / 2.0
    top = (corners[2] + corners[3]) / 2.0
    up = top - bottom
    if up.length < 1.0e-3:
        up = Vector((0.0, 1.0))
    up.normalize()
    down = -up
    if not ends:
        # Rotate: the circle above the box turns the box and the selection,
        # the triangle under it only the box.
        parts.append((None, "stalk", (top, top + up * (_STALK_PX - 5.5))))
        parts.append((ROTATE, "circle", (top + up * _STALK_PX, up)))
        parts.append((None, "stalk", (bottom, bottom + down * (_STALK_PX - 6.0))))
        parts.append((SPIN, "triangle", (bottom + down * _STALK_PX, -down)))
        sides = (((corners[3], corners[0]), (corners[1], corners[2])), ((corners[0], corners[1]), (corners[2], corners[3])))
        for n, (a, b) in enumerate(sides[0] + sides[1]):
            parts.append((SIDE + n, "pill", (a, b)))
        for n, corner in enumerate(corners):
            outward = corner - center
            parts.append((CORNER + n, "square", (corner, outward.normalized() if outward.length > 1.0e-6 else up)))
    shape = target.shape
    if target.parametric:
        kind = shape["kind"]
        rx = shape["rx"]
        params = shape["params"]
        if ends:
            parts.append((END, "square", (project(target.shape_world(-rx, 0.0)), up)))
            parts.append((END + 1, "square", (project(target.shape_world(rx, 0.0)), up)))
        if kind == shapes.ARC:
            sagitta = rx * math.tan(params.get("angle", math.radians(90.0)) / 4.0)
            apex = project(target.shape_world(0.0, sagitta))
            parts.append((BULGE, "dot", (apex, up)))
        elif kind in (shapes.LINE, shapes.ARROW):
            # The middle of the line: pull it to bend the line.
            apex = project(target.shape_world(0.0, shapes.bend_height(dict(params, rx=rx, ry=shape["ry"]))))
            if apex is not None:
                parts.append((BULGE, "dot", (apex, up)))
        vertices = _shape_vertices(shape)
        if kind in (shapes.POLYGON, shapes.STAR) and vertices:
            arc = _outline_mark(target, project, vertices, _count_index(kind))
            if len(arc) > 1:
                parts.append((COUNT, "arc", arc))
        if kind == shapes.STAR and vertices:
            valley = _outline_mark(target, project, vertices, 1, inside=True)
            if len(valley) > 1:
                parts.append((INNER, "arc", valley))
        if kind in (shapes.RECT, shapes.POLYGON, shapes.STAR):
            handle = _round_handle(target, project)
            if handle is not None:
                v, inward, margin, span = handle
                position = v + inward * (margin + params.get("roundness", 0.0) * span)
                parts.append((ROUND, "dot", (position, inward)))
    if not ends:
        pivot = project(target.pivot)
        if pivot is not None:
            parts.append((PIVOT, "cross", (pivot,)))
    if target.controls_only:
        parts = [part for part in parts if part[0] in CONTROL_PARTS]
    return parts


def _segment_distance(p, a, b):
    ab = b - a
    t = 0.0 if ab.length_squared < 1.0e-9 else max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    return (a + ab * t - p).length


def _pill_ends(a, b):
    middle = (a + b) / 2.0
    half = min((b - a).length * 0.2, 36.0)
    direction = (b - a).normalized() if (b - a).length > 1.0e-6 else Vector((1.0, 0.0))
    return middle - direction * half, middle + direction * half


def hit_part(parts, mouse):
    """Part under the mouse (region pixels), or -1."""
    best, best_distance = -1, _HIT_PX
    edge = None
    for part, shape, data in parts:
        if part is None:
            continue
        if shape == "box":
            edge = data
            continue
        if shape == "pill":
            distance = _segment_distance(mouse, *_pill_ends(*data)) - 1.0
        elif shape == "arc":
            distance = min(_segment_distance(mouse, a, b) for a, b in zip(data, data[1:])) - 1.0
        else:
            distance = (data[0] - mouse).length
        # The shape's own handles and the pivot win over the box's parts.
        if part in (PIVOT, BULGE, END, END + 1, ROUND, COUNT, INNER):
            distance -= 2.0
        if distance < best_distance:
            best, best_distance = part, distance
    if best < 0 and edge is not None:
        for a, b in zip(edge, edge[1:] + edge[:1]):
            if _segment_distance(mouse, a, b) < 4.0:
                return EDGE
    return best


# -- drawing -------------------------------------------------------------------


def _shader(name):
    return gpu.shader.from_builtin(name)


def _draw_lines(points, color, width=1.0, closed=False):
    if len(points) < 2:
        return
    shader = _shader("POLYLINE_UNIFORM_COLOR")
    coords = [tuple(p) for p in points] + ([tuple(points[0])] if closed else [])
    batch = batch_for_shader(shader, "LINE_STRIP", {"pos": coords})
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_segments(pairs, color, width=1.0):
    if not pairs:
        return
    shader = _shader("POLYLINE_UNIFORM_COLOR")
    coords = [tuple(p) for pair in pairs for p in pair]
    batch = batch_for_shader(shader, "LINES", {"pos": coords})
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_fill(points, color):
    shader = _shader("UNIFORM_COLOR")
    coords = [tuple(p) for p in points]
    indices = [(0, i, i + 1) for i in range(1, len(coords) - 1)]
    batch = batch_for_shader(shader, "TRIS", {"pos": coords}, indices=indices)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _rounded_rect(center, half_x, half_y, radius, x_dir):
    y_dir = Vector((-x_dir.y, x_dir.x))
    radius = min(radius, half_x, half_y)
    points = []
    for cx, cy, start in ((half_x - radius, half_y - radius, 0.0), (-half_x + radius, half_y - radius, 90.0),
                          (-half_x + radius, -half_y + radius, 180.0), (half_x - radius, -half_y + radius, 270.0)):
        for step in range(5):
            angle = math.radians(start + 22.5 * step)
            x, y = cx + radius * math.cos(angle), cy + radius * math.sin(angle)
            points.append(center + x_dir * x + y_dir * y)
    return points


def _circle(center, radius, steps=16):
    return [center + Vector((math.cos(2.0 * math.pi * k / steps), math.sin(2.0 * math.pi * k / steps))) * radius for k in range(steps)]


def _draw_guides(guides):
    """The pivot's snap targets and the box's middle lines and diagonals."""
    lines, dots, snapped = guides
    _draw_segments(lines, COLOR_GUIDE, 1.0)
    for n, point in enumerate(dots):
        if point is None:
            continue
        outline = _circle(point, 3.5 if n == snapped else 2.2, 12)
        _draw_fill(outline, COLOR_ACTIVE if n == snapped else COLOR_WHITE)


def draw_parts(parts, hover, active, label=None, guides=None):
    gpu.state.blend_set("ALPHA")
    dragging = active is not None
    box_active = dragging and (active in (ROTATE, SPIN, EDGE) or CORNER <= active < ROTATE)
    line_color = COLOR_ACTIVE if box_active else COLOR_LINE
    if guides:
        _draw_guides(guides)
    for part, shape, data in parts:
        lit = part is not None and (part == active or (not dragging and part == hover))
        if shape == "box":
            _draw_lines(data, line_color, 1.0, closed=True)
        elif shape == "stalk":
            _draw_lines(data, line_color, 1.0)
        elif shape == "square":
            center, _direction = data
            outline = _rounded_rect(center, _SQUARE_PX, _SQUARE_PX, 1.5, Vector((1.0, 0.0)))
            _draw_fill(outline, COLOR_ACTIVE if lit else COLOR_SQUARE)
            _draw_lines(outline, COLOR_BORDER, 1.0, closed=True)
        elif shape == "pill":
            a, b = _pill_ends(*data)
            direction = (b - a).normalized() if (b - a).length > 1.0e-6 else Vector((1.0, 0.0))
            outline = _rounded_rect((a + b) / 2.0, (b - a).length / 2.0 + 3.0, 3.0, 3.0, direction)
            _draw_fill(outline, COLOR_ACTIVE if lit else COLOR_PILL)
            _draw_lines(outline, COLOR_ACTIVE if lit else COLOR_PILL_BORDER, 1.0, closed=True)
        elif shape == "circle":
            outline = _circle(data[0], 5.5)
            _draw_fill(outline, COLOR_ACTIVE if lit else COLOR_SQUARE)
            _draw_lines(outline, COLOR_BORDER, 1.0, closed=True)
        elif shape == "triangle":
            tip, direction = data[0], data[1]
            side = Vector((-direction.y, direction.x))
            points = [tip + direction * 6.0, tip - direction * 4.0 + side * 6.0, tip - direction * 4.0 - side * 6.0]
            _draw_fill(points, COLOR_ACTIVE if lit else COLOR_SQUARE)
            _draw_lines(points, COLOR_BORDER, 1.0, closed=True)
        elif shape == "dot":
            outline = _circle(data[0], 4.5 if part is None else 5.0)
            _draw_fill(outline, COLOR_ACTIVE if lit else COLOR_WHITE)
            _draw_lines(outline, COLOR_BORDER, 1.0, closed=True)
        elif shape == "cross":
            center = data[0]
            color = COLOR_ACTIVE if lit else COLOR_WHITE
            for a, b in (((-4, -4), (4, 4)), ((-4, 4), (4, -4))):
                _draw_lines([center + Vector(a), center + Vector(b)], COLOR_BORDER, 4.0)
            for a, b in (((-4, -4), (4, 4)), ((-4, 4), (4, -4))):
                _draw_lines([center + Vector(a), center + Vector(b)], color, 2.0)
        elif shape == "chevron":
            center, e1, e2 = data
            points = [center + e1 * 8.0, center, center + e2 * 8.0]
            _draw_lines(points, COLOR_BORDER, 5.0)
            _draw_lines(points, COLOR_ACTIVE if lit else COLOR_WHITE, 3.0)
        elif shape == "arc":
            _draw_lines(data, COLOR_BORDER, 5.0)
            _draw_lines(data, COLOR_ACTIVE if lit else COLOR_WHITE, 3.0)
    if label:
        position, text = label
        font = 0
        blf.size(font, 13.0)
        blf.color(font, 1.0, 1.0, 1.0, 1.0)
        blf.enable(font, blf.SHADOW)
        blf.shadow(font, 3, 0.0, 0.0, 0.0, 1.0)
        blf.position(font, position.x + 12.0, position.y + 6.0, 0.0)
        blf.draw(font, text)
        blf.disable(font, blf.SHADOW)
    gpu.state.blend_set("NONE")


# While an edit runs, Blender does not draw the gizmo: a draw handler shows
# the box being dragged instead.
_DRAW = {"handle": None}


def _draw_active():
    if not _ACTIVE:
        return
    context = bpy.context
    region, rv3d = context.region, context.region_data
    target = _ACTIVE.get("target")
    if region is None or rv3d is None or target is None:
        return
    try:
        parts = layout_parts(target, region, rv3d)
        if parts:
            draw_parts(parts, -1, _ACTIVE.get("part"), _ACTIVE.get("label"), _ACTIVE.get("guides"))
    except DATA_ERRORS as exc:
        warn_once("shape_gizmo.draw_active", "Could not draw the shape gizmo", exc)


def _start_drawing():
    if _DRAW["handle"] is None:
        _DRAW["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_active, (), "WINDOW", "POST_PIXEL")


def _stop_drawing():
    if _DRAW["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_DRAW["handle"], "WINDOW")
        except (ValueError, RuntimeError):
            pass
        _DRAW["handle"] = None


class BGP_GT_GPShapeBox(Gizmo):
    bl_idname = "BGP_GT_gp_shape_box"

    def _parts(self, context):
        target = _ACTIVE.get("target") or getattr(self.group, "target", None)
        if target is None:
            return []
        return layout_parts(target, context.region, context.region_data)

    def draw(self, context):
        if _ACTIVE:
            return
        try:
            parts = self._parts(context)
            if not parts:
                return
            active = _ACTIVE.get("part")
            hover = _HOVER["part"] if self.is_highlight else -1
            draw_parts(parts, hover, active, _ACTIVE.get("label"), _ACTIVE.get("guides"))
        except DATA_ERRORS as exc:
            warn_once("shape_gizmo.draw", "Could not draw the shape gizmo", exc)

    def test_select(self, context, location):
        try:
            parts = self._parts(context)
        except DATA_ERRORS:
            return -1
        part = hit_part(parts, Vector(location)) if parts else -1
        _HOVER["part"] = part
        return part


class BGP_GGT_GPShapeBox(GizmoGroup):
    bl_idname = "BGP_GGT_gp_shape_box"
    bl_label = "Shape Gizmo"
    bl_space_type = "VIEW_3D"
    bl_region_type = "WINDOW"
    bl_options = {"PERSISTENT", "SHOW_MODAL_ALL"}

    @classmethod
    def poll(cls, context):
        return gizmo_enabled(context)

    @classmethod
    def setup_keymap(cls, keyconfig):
        # Blender's gizmo keymap leaves out Alt (it emulates the middle
        # mouse button there): this one takes a click with any modifier, so
        # Alt, Ctrl and Shift can be held before the click.
        keymap = keyconfig.keymaps.new(name="Shape Gizmo (Better Grease Pencil)", space_type="VIEW_3D", region_type="WINDOW")
        keymap.keymap_items.new("gizmogroup.gizmo_tweak", "LEFTMOUSE", "PRESS", any=True)
        return keymap

    def setup(self, context):
        gizmo = self.gizmos.new(BGP_GT_GPShapeBox.bl_idname)
        for part in range(_MAX_PARTS):
            props = gizmo.target_set_operator(BGP_OT_GPShapeGizmoEdit.bl_idname, index=part)
            props.part = part
        self.box = gizmo
        self.target = None

    def draw_prepare(self, context):
        try:
            self.target = read_target(context, context.region, context.region_data)
        except DATA_ERRORS as exc:
            self.target = None
            warn_once("shape_gizmo.read", "Could not read the selected strokes", exc)
        if self.target is None and not _ACTIVE and _STATE:
            # Nothing selected: the gizmo forgets everything.
            _STATE.clear()
            _schedule_header_sync()
        self.box.hide = self.target is None and not _ACTIVE


# -- editing -------------------------------------------------------------------


def _read_style(drawing, index):
    attributes = drawing.attributes
    first, _last = _curve_point_range(drawing, index)
    style = {"radius": 0.01, "opacity": 1.0, "material": int(drawing.strokes[index].material_index), "color": None, "fill": None}
    for name in ("radius", "opacity"):
        attribute = attributes.get(name)
        if attribute is not None:
            style[name] = float(attribute.data[first].value)
    color = attributes.get("vertex_color")
    if color is not None:
        style["color"] = tuple(color.data[first].color)
    fill = attributes.get("fill_color")
    if fill is not None and fill.domain == "CURVE":
        style["fill"] = tuple(fill.data[index].color)
    return style


def _snapshot(drawing, strokes):
    attributes = drawing.attributes
    names = [name for name in ("position", "handle_left", "handle_right") if attributes.get(name) is not None]
    data = {}
    for index in strokes:
        first, last = _curve_point_range(drawing, index)
        data[index] = {name: [Vector(attributes[name].data[i].vector) for i in range(first, last)] for name in names}
    frames = {}
    for index in strokes:
        frames[index] = {
            name: Vector(attributes[name].data[index].vector)
            for name in ("fbp_shape_center", "fbp_shape_u", "fbp_shape_v")
            if attributes.get(name) is not None and attributes[name].domain == "CURVE"
        }
    return data, frames


def _similarity(linear, tolerance=1.0e-6):
    a, b = linear
    la, lb = a.length, b.length
    if la < 1.0e-12 or lb < 1.0e-12:
        return False
    return abs(a.dot(b)) <= tolerance * la * lb and abs(la - lb) <= tolerance * max(la, lb)


class Editor:
    """Applies a map of the plane (a 3x3 homography) to the selection,
    starting each time from the strokes as they were when the edit began."""

    def __init__(self, target):
        self.target = target
        self.points, self.frames = _snapshot(target.drawing, target.strokes)
        self.drawing_pointer = int(target.drawing.as_pointer())
        self.h0, self.box0, self.pivot0 = target.h.copy(), tuple(target.box), target.pivot.copy()
        totals = _STATE.get("totals") or _zero_totals()
        self.totals0 = {"location": Vector(totals["location"]), "rotation": totals["rotation"], "scale": list(totals["scale"])}
        self.angle0 = _STATE.get("angle", 0.0)
        self.params = None
        if target.parametric:
            shape = target.shape
            self.params = dict(shape["params"])
            self.params.pop("edited", None)
            self.params["rx"], self.params["ry"] = shape["rx"], shape["ry"]
        self.styles = [_read_style(target.drawing, i) for i in target.strokes]
        # Shapes still made from their settings: they stay so after a move,
        # a rotation or a uniform scale.
        self.valid = set()
        for index in target.strokes:
            shape = shapes.read_shape(target.drawing, index)
            if shape is not None and not shape["params"].get("edited"):
                self.valid.add(index)

    def alive(self):
        return int(self.target.drawing.as_pointer()) == self.drawing_pointer

    # Writing.
    def map_points(self, m):
        """Write the snapshot through ``m`` (plane coordinates)."""
        target = self.target
        plane = target.plane
        drawing = target.drawing
        attributes = drawing.attributes
        to_world, to_layer = target.to_world, target.to_layer

        def through(layer_point):
            world = to_world @ layer_point
            q = h_apply(m, plane.to2d(world))
            return to_layer @ plane.to3d(q, plane.height(world))

        for index in target.strokes:
            first, _last = _curve_point_range(drawing, index)
            for name, values in self.points[index].items():
                data = attributes[name].data
                for offset, value in enumerate(values):
                    data[first + offset].vector = through(value)
            frame = self.frames.get(index) or {}
            center = frame.get("fbp_shape_center")
            for name, value in frame.items():
                attribute = attributes[name]
                if name == "fbp_shape_center":
                    attribute.data[index].vector = through(value)
                elif center is not None:
                    attribute.data[index].vector = through(center + value) - through(center)
        if self.valid and h_is_affine(m) and _similarity(h_linear(m)) and attributes.get("fbp_shape_check") is not None:
            for index in self.valid:
                attributes["fbp_shape_check"].data[index].value = shapes.stroke_checksum(drawing, index)
        drawing.tag_positions_changed()

    def rebuild(self, center, x_axis, y_axis, params):
        target = self.target
        kind = target.shape["kind"]
        frame = shapes.ShapeFrame(center, x_axis, y_axis, target.to_layer)
        indices = shapes.find_shape_strokes(target.drawing, target.shape["id"])
        style = self.styles[0]
        shapes.place_shape(target.drawing, kind, params, frame, style, indices, target.shape["id"])
        self.rebuilt = (frame, params)
        # The arrow head keeps its own style; new points stay selected.
        for n, index in enumerate(shapes.find_shape_strokes(target.drawing, target.shape["id"])):
            if n < len(self.styles) and self.styles[n] != style:
                _restyle(target.drawing, index, self.styles[n])
            if not target.controls_only:
                _select_stroke(target.drawing, index)
        target.drawing.tag_positions_changed()

    def apply(self, m):
        """Move the selection by ``m``: a shape keeps its settings when the
        map keeps its corners square."""
        target = self.target
        if target.parametric and h_is_affine(m):
            shape = target.shape
            plane = target.plane
            # The plane's axes are the shape's own when the edit began.
            a = plane.to2d(plane.origin + shape["x_axis"])
            b = plane.to2d(plane.origin + shape["y_axis"])
            ma, mb = h_linear(m)
            axis_a = ma * a.x + mb * a.y
            axis_b = ma * b.x + mb * b.y
            la, lb = axis_a.length, axis_b.length
            orthogonal = la > 1.0e-12 and lb > 1.0e-12 and abs(axis_a.dot(axis_b)) <= 1.0e-6 * la * lb
            uniform = abs(la - lb) <= 1.0e-6 * max(la, lb)
            if orthogonal and (uniform or shape["kind"] != shapes.ARC):
                params = dict(self.params)
                params["rx"] *= la
                params["ry"] *= lb
                center2 = h_apply(m, plane.to2d(shape["center"]))
                center = plane.to3d(center2, plane.height(shape["center"]))
                x_axis = plane.vector3d(axis_a / la)
                y_axis = plane.vector3d(axis_b / lb)
                self.rebuild(center, x_axis, y_axis, params)
                return
        self.map_points(m)

    def restore(self):
        target = self.target
        if target.parametric:
            shape = target.shape
            self.rebuild(shape["center"], shape["x_axis"], shape["y_axis"], dict(self.params))
        else:
            self.map_points(Matrix.Identity(3))
        _STATE.update(h=self.h0, box=self.box0, pivot=self.pivot0, angle=self.angle0)
        _STATE["totals"] = {"location": Vector(self.totals0["location"]), "rotation": self.totals0["rotation"], "scale": list(self.totals0["scale"])}
        self.refresh_check()

    def refresh_check(self):
        target = self.target
        drawing = target.drawing
        strokes = target.strokes
        if target.shape is not None:
            strokes = shapes.find_shape_strokes(drawing, target.shape["id"]) or strokes
        positions = _all_positions(drawing)
        ranges = [_curve_point_range(drawing, i) for i in strokes]
        _STATE["check"] = _fingerprint(positions, ranges)
        plane = _STATE.get("plane") or target.plane
        _STATE["points"] = [plane.to2d(p) for p in _world_points(positions, ranges, target.to_world)]

    def commit(self, m, h=None, totals=None):
        """Apply ``m`` and keep the gizmo's new frame."""
        self.apply(m)
        _STATE["h"] = h if h is not None else m @ self.h0
        _STATE["box"] = self.box0
        _STATE["pivot"] = self.pivot_through(m)
        if totals is not None:
            _STATE["totals"] = totals
        self.refresh_check()

    def pivot_through(self, m):
        plane = self.target.plane
        return plane.to3d(h_apply(m, plane.to2d(self.pivot0)), plane.height(self.pivot0))


def _gizmo_angle(h, box):
    cx, cy = (box[0] + box[1]) / 2.0, (box[2] + box[3]) / 2.0
    d = h_apply(h, (cx + 1.0, cy)) - h_apply(h, (cx, cy))
    return math.atan2(d.y, d.x)


def _totals_plus(totals, location=None, rotation=None, scale=None):
    result = {"location": Vector(totals["location"]), "rotation": totals["rotation"], "scale": list(totals["scale"])}
    if location is not None:
        result["location"] += location
    if rotation is not None:
        result["rotation"] += rotation
    if scale is not None:
        result["scale"] = [result["scale"][0] * scale[0], result["scale"][1] * scale[1]]
    return result


class BGP_OT_GPShapeGizmoEdit(Operator):
    """Drag to edit the selected strokes"""

    bl_idname = "bgp.gp_shape_gizmo_edit"
    bl_label = "Edit Shape"
    bl_options = {"UNDO", "BLOCKING", "INTERNAL"}

    part: IntProperty(name="Part", default=-1, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.mode == "PAINT_GREASE_PENCIL"

    def invoke(self, context, event):
        region, rv3d = context.region, context.region_data
        if region is None or rv3d is None or region.type != "WINDOW":
            return {"CANCELLED"}
        target = read_target(context, region, rv3d)
        if target is None:
            return {"CANCELLED"}
        self.region, self.rv3d = region, rv3d
        self.target = target
        self.mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self.press = self._plane_point(self.mouse)
        if self.press is None:
            return {"CANCELLED"}
        self.editor = Editor(target)
        self.frame = gizmo_frame(target, region, rv3d)
        if self.frame is None:
            return {"CANCELLED"}
        _ACTIVE.clear()
        _ACTIVE.update(part=self.part, target=target)
        _start_drawing()
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    # Geometry helpers.
    def _plane_point(self, mouse):
        plane = self.target.plane
        start = view3d_utils.region_2d_to_origin_3d(self.region, self.rv3d, mouse)
        direction = view3d_utils.region_2d_to_vector_3d(self.region, self.rv3d, mouse)
        return geometry.intersect_line_plane(start, start + direction, plane.origin, plane.n)

    def _screen(self, point):
        return _screen(self.region, self.rv3d, point)

    def modal(self, context, event):
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_CTRL", "RIGHT_CTRL", "LEFT_ALT", "RIGHT_ALT", "OSKEY"}:
            try:
                self._apply(context, event)
            except DATA_ERRORS as exc:
                warn_once("shape_gizmo.edit", "Could not edit the shape", exc)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            return self._end(context, cancel=False)
        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            return self._end(context, cancel=True)
        if event.type in {"RET", "NUMPAD_ENTER", "SPACE"} and event.value == "PRESS":
            return self._end(context, cancel=False)
        return {"RUNNING_MODAL"}

    def _end(self, context, cancel):
        if cancel:
            try:
                self.editor.restore()
            except DATA_ERRORS:
                pass
        elif self.target.controls_only and getattr(self.editor, "rebuilt", None):
            _adopt_settings(context, self.target.shape["kind"], *self.editor.rebuilt)
        _ACTIVE.clear()
        _stop_drawing()
        context.area.header_text_set(None)
        context.area.tag_redraw()
        _sync_header()
        return {"CANCELLED"} if cancel else {"FINISHED"}

    # The edit.
    def _apply(self, context, event):
        editor = self.editor
        if not editor.alive():
            return
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        point = self._plane_point(mouse)
        if point is None:
            return
        part = self.part
        ctrl = event.ctrl or event.oskey
        guides = None
        if part == PIVOT:
            label, guides = self._pivot(point, mouse, ctrl)
        elif part == EDGE:
            label = self._move(point)
        elif CORNER <= part < SIDE:
            label = self._perspective(part, point) if ctrl else self._scale(part, point, event)
        elif SIDE <= part < ROTATE:
            label = self._shear(part, point) if ctrl else self._scale(part, point, event)
        elif part == ROTATE:
            label = self._rotate(point, event, ctrl)
        elif part == SPIN:
            label = self._spin(point, event, ctrl)
        else:
            label = self._shape_edit(part, point, mouse, event)
        shown = read_target(context, self.region, self.rv3d) or self.target
        _ACTIVE.update(target=shown, label=(mouse, label) if label else None, guides=guides)
        context.area.header_text_set(label)

    def _local(self, point):
        return h_apply(self.editor.h0.inverted_safe(), self.target.plane.to2d(point))

    def _pivot(self, point, mouse, ctrl):
        """Move the pivot only; it snaps to the box (Ctrl: free)."""
        frame = self.frame
        snapped = -1
        if not ctrl:
            best = _SNAP_PX
            for n, screen in enumerate(frame["s_targets"]):
                if screen is None:
                    continue
                distance = (mouse - screen).length
                if distance <= best:
                    best, snapped = distance, n
        pivot = frame["targets"][snapped] if snapped >= 0 else point
        plane = self.target.plane
        _STATE["pivot"] = plane.to3d(plane.to2d(pivot), plane.height(self.editor.pivot0))
        s = frame["s_targets"]
        lines = [(s[a], s[b]) for a, b in ((3, 5), (1, 7), (0, 8), (2, 6)) if s[a] is not None and s[b] is not None]
        return None, (lines, s, snapped)

    def _move(self, point):
        plane = self.target.plane
        delta = plane.to2d(point) - plane.to2d(self.press)
        self.editor.commit(_translation2(delta), totals=_totals_plus(self.editor.totals0, location=delta))
        return "%.3f, %.3f" % (delta.x, delta.y)

    def _scale(self, part, point, event):
        editor = self.editor
        x0, x1, y0, y1 = self.frame["box"]
        corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        if part < SIDE:
            n = part - CORNER
            grab, anchor = corners[n], corners[(n + 2) % 4]
            axes = (True, True)
        else:
            n = part - SIDE
            middle_y, middle_x = (y0 + y1) / 2.0, (x0 + x1) / 2.0
            grab, anchor = (((x0, middle_y), (x1, middle_y)), ((x1, middle_y), (x0, middle_y)),
                            ((middle_x, y0), (middle_x, y1)), ((middle_x, y1), (middle_x, y0)))[n]
            axes = (n < 2, n >= 2)
        if event.alt:
            anchor = tuple(self._local(editor.pivot0))
        press, now = self._local(self.press), self._local(point)
        moved = (grab[0] + now[0] - press[0], grab[1] + now[1] - press[1])
        scale = [1.0, 1.0]
        for axis in (0, 1):
            if axes[axis]:
                span = grab[axis] - anchor[axis]
                if abs(span) > 1.0e-9:
                    scale[axis] = (moved[axis] - anchor[axis]) / span
        if event.shift:
            uniform = max(scale, key=abs) if axes == (True, True) else (scale[0] if axes[0] else scale[1])
            scale = [uniform, uniform]
        for axis in (0, 1):
            if abs(scale[axis]) < 1.0e-4:
                scale[axis] = math.copysign(1.0e-4, scale[axis] or 1.0)
        local = _about(anchor, Matrix(((scale[0], 0.0, 0.0), (0.0, scale[1], 0.0), (0.0, 0.0, 1.0))))
        h = editor.h0 @ local
        editor.commit(h @ editor.h0.inverted_safe(), h=h, totals=_totals_plus(editor.totals0, scale=scale))
        return "%.0f%% x %.0f%%" % (scale[0] * 100.0, scale[1] * 100.0)

    def _shear(self, part, point):
        """Ctrl on a side: slide it along itself; the opposite side stays."""
        editor = self.editor
        x0, x1, y0, y1 = self.frame["box"]
        n = part - SIDE
        press, now = self._local(self.press), self._local(point)
        if n < 2:
            # Left or right side: slides along y.
            side, other = (x0, x1) if n == 0 else (x1, x0)
            span = side - other
            k = (now[1] - press[1]) / span if abs(span) > 1.0e-9 else 0.0
            local = Matrix(((1.0, 0.0, 0.0), (k, 1.0, -k * other), (0.0, 0.0, 1.0)))
        else:
            side, other = (y0, y1) if n == 2 else (y1, y0)
            span = side - other
            k = (now[0] - press[0]) / span if abs(span) > 1.0e-9 else 0.0
            local = Matrix(((1.0, k, -k * other), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)))
        h = editor.h0 @ local
        editor.commit(h @ editor.h0.inverted_safe(), h=h)
        return "%s: %.0f°" % (bpy.app.translations.pgettext_iface("Slant"), math.degrees(math.atan(k)))

    def _perspective(self, part, point):
        """Ctrl on a corner: only that corner moves, the others stay. The
        corner follows the mouse and stops before the box would bend
        inward (past the center), where the selection would fly apart."""
        editor = self.editor
        plane = self.target.plane
        local = self.frame["local"]
        quad = [Vector(c) for c in self.frame["plane"]]
        n = part - CORNER
        wanted = quad[n] + (plane.to2d(point) - plane.to2d(self.press))
        limits = _convex_limits(quad, n)
        corner = _keep_convex(wanted, limits)
        if corner is None:
            return None
        # The drawn corner sits a margin outside the box: move the box's
        # corner until the drawn one is under the mouse. At the limit the
        # corner just stays on it.
        free = (corner - wanted).length < 1.0e-12
        for _attempt in range(8 if free else 0):
            quad[n] = corner
            h = h_from_points(local, quad)
            if h is None:
                return None
            drawn = _frame_corners(h, editor.box0, self._screen, plane)
            if drawn is None:
                break
            error = wanted - drawn[n]
            if error.length <= 1.0e-6 * max(1.0, (quad[n] - quad[n - 2]).length):
                break
            estimate = corner + error
            moved = _keep_convex(estimate, limits)
            if moved is None:
                break
            corner = moved
            if (moved - estimate).length > 1.0e-12:
                break
        quad[n] = corner
        h = h_from_points(local, quad)
        if h is None:
            return None
        editor.commit(h @ editor.h0.inverted_safe(), h=h)
        return bpy.app.translations.pgettext_iface("Perspective")

    def _angle(self, point, event, ctrl):
        plane = self.target.plane
        p = plane.to2d(self.editor.pivot0)
        a = plane.to2d(self.press) - p
        b = plane.to2d(point) - p
        angle = math.atan2(b.y, b.x) - math.atan2(a.y, a.x)
        angle = (angle + math.pi) % (2.0 * math.pi) - math.pi
        if ctrl:
            step = math.radians(15.0)
            angle = round(angle / step) * step
        elif event.shift:
            angle = round(angle / math.radians(1.0)) * math.radians(1.0)
        return angle, p

    def _rotate(self, point, event, ctrl):
        """The box and the selection turn around the pivot."""
        editor = self.editor
        angle, p = self._angle(point, event, ctrl)
        _STATE["angle"] = editor.angle0 + angle
        editor.commit(_about(p, _rotation2(angle)), totals=_totals_plus(editor.totals0, rotation=angle))
        return "%.1f°" % math.degrees(angle)

    def _spin(self, point, event, ctrl):
        """Only the box turns: it stays around the selection."""
        editor = self.editor
        angle, _p = self._angle(point, event, ctrl)
        base = _gizmo_angle(editor.h0, editor.box0)
        h, box = _fit(self.target, base + angle)
        _STATE.update(h=h, box=box, angle=base + angle)
        return "%.1f°" % math.degrees(angle)

    def _shape_edit(self, part, point, mouse, event):
        """Handles of the shape's own settings: rebuild with new settings."""
        target = self.target
        editor = self.editor
        if not target.parametric:
            return None
        shape = target.shape
        kind = shape["kind"]
        params = dict(editor.params)
        center = shape["center"]
        x_axis, y_axis = shape["x_axis"], shape["y_axis"]
        offset = point - center
        local = (offset.dot(x_axis), offset.dot(y_axis))
        rx = params["rx"]
        label = None
        if part == COUNT:
            screen_center = self._screen(center)
            if screen_center is None:
                return None
            a, b = self.mouse - screen_center, mouse - screen_center
            if a.length < 1.0e-6 or b.length < 1.0e-6:
                return None
            turned = math.atan2(b.y, b.x) - math.atan2(a.y, a.x)
            turned = (turned + math.pi) % (2.0 * math.pi) - math.pi
            # Counter-clockwise on screen (up from the corner) adds sides or
            # points, clockwise removes them.
            steps = int(round(turned / _COUNT_STEP))
            params["sides"] = max(3, min(64, int(editor.params.get("sides", 3)) + steps))
            label = "%s: %d" % (bpy.app.translations.pgettext_iface("Points" if kind == shapes.STAR else "Sides"), params["sides"])
        elif part == INNER:
            points = params.get("sides", 5)
            angle = math.pi / 2.0 - math.pi / points
            unit = (local[0] / max(rx, 1.0e-9), local[1] / max(params["ry"], 1.0e-9))
            params["inner"] = max(0.05, min(1.0, unit[0] * math.cos(angle) + unit[1] * math.sin(angle)))
            label = "%s: %.2f" % (bpy.app.translations.pgettext_iface("Inner Radius"), params["inner"])
        elif part == ROUND:
            handle = _round_handle(target, self._screen)
            if handle is None:
                return None
            _v, inward, _margin, span = handle
            moved = (mouse - self.mouse).dot(inward)
            params["roundness"] = max(0.0, min(1.0, editor.params.get("roundness", 0.0) + moved / max(span, 1.0)))
            label = "%s: %.2f" % (bpy.app.translations.pgettext_iface("Roundness"), params["roundness"])
        elif part == BULGE and kind in (shapes.LINE, shapes.ARROW):
            half = max(params.get("ry", rx), 1.0e-9)
            params["bend"] = max(-4.0, min(4.0, local[1] / half))
            label = "%s: %.2f" % (bpy.app.translations.pgettext_iface("Bend"), params["bend"])
        elif part == BULGE:
            sagitta = local[1]
            if sagitta < 0.0:
                y_axis = -y_axis
                sagitta = -sagitta
            angle = 4.0 * math.atan2(sagitta, max(rx, 1.0e-9))
            params["angle"] = max(math.radians(5.0), min(math.radians(350.0), angle))
            label = "%s: %.0f°" % (bpy.app.translations.pgettext_iface("Angle"), math.degrees(params["angle"]))
        elif part in (END, END + 1):
            start = target.shape_world(-rx, 0.0)
            end = target.shape_world(rx, 0.0)
            if part == END:
                start = point
            else:
                end = point
            if event.ctrl or event.oskey:
                fixed = end if part == END else start
                screen_fixed = self._screen(fixed)
                if screen_fixed is not None:
                    from .quick_shape import quick_shape_settings, snap_screen_angle

                    snapped = snap_screen_angle(tuple(screen_fixed), tuple(mouse), quick_shape_settings(bpy.context)[2])
                    snapped_point = self._plane_point(Vector(snapped))
                    if snapped_point is not None:
                        if part == END:
                            start = snapped_point
                        else:
                            end = snapped_point
            chord = end - start
            if chord.length < 1.0e-6:
                return None
            normal = target.plane.n
            sign = 1.0 if y_axis.dot(normal.cross(x_axis)) >= 0.0 else -1.0
            x_axis = chord.normalized()
            y_axis = normal.cross(x_axis) * sign
            params["rx"] = params["ry"] = chord.length / 2.0
            center = (start + end) / 2.0
            label = "%s: %.3f" % (bpy.app.translations.pgettext_iface("Length"), chord.length)
        else:
            return None
        editor.rebuild(center, x_axis, y_axis, params)
        # The box follows the shape's new outline; the pivot stays.
        _STATE["refit"] = True
        return label


def _adopt_settings(context, kind, frame, params):
    """A control of the shape just drawn changed it: its tool's settings
    follow, so the next shape is drawn the same way."""
    last = shapes._LAST
    if last:
        last["params"] = dict(last.get("params") or {}, **{k: v for k, v in params.items() if k not in ("rx", "ry", "edited")})
        last["frame"] = frame
    settings = shapes.tool_settings(context)
    if settings is None:
        return
    values = {"roundness": params.get("roundness")}
    if kind == shapes.POLYGON:
        values["sides"] = params.get("sides")
    elif kind == shapes.STAR:
        values["star_points"] = params.get("sides")
        values["inner_radius"] = params.get("inner")
    elif kind == shapes.ARC:
        values["arc_angle"] = params.get("angle")
    elif kind in (shapes.LINE, shapes.ARROW):
        values["bend"] = params.get("bend")
    shapes._UPDATING["active"] = True
    try:
        for name, value in values.items():
            if value is not None and hasattr(settings, name):
                setattr(settings, name, value)
    except (TypeError, ValueError, *DATA_ERRORS):
        pass
    finally:
        shapes._UPDATING["active"] = False


def _deselect_all(drawing):
    attributes = drawing.attributes
    for name in (".selection", ".selection_handle_left", ".selection_handle_right"):
        attribute = attributes.get(name)
        if attribute is not None:
            values = [False] * len(attribute.data)
            attribute.data.foreach_set("value", values)


def _select_stroke(drawing, index):
    attribute = drawing.attributes.get(".selection")
    if attribute is None:
        return
    if attribute.domain == "CURVE":
        attribute.data[index].value = True
        return
    first, last = _curve_point_range(drawing, index)
    for i in range(first, last):
        attribute.data[i].value = True


def _restyle(drawing, index, style):
    attributes = drawing.attributes
    first, last = _curve_point_range(drawing, index)
    for i in range(first, last):
        attributes["radius"].data[i].value = style["radius"]
        attributes["opacity"].data[i].value = style["opacity"]
        if style.get("color") is not None and attributes.get("vertex_color") is not None:
            attributes["vertex_color"].data[i].color = style["color"]


# -- header: toggle, reset and the gizmo's transform -------------------------------

_HEADER = {"updating": False, "reset_pending": False}


def _sync_header():
    """Show the gizmo's totals in the header fields."""
    settings = shapes.tool_settings(bpy.context)
    if settings is None:
        return
    totals = _STATE.get("totals") or _zero_totals()
    _HEADER["updating"] = True
    try:
        settings.gizmo_location = tuple(totals["location"])
        settings.gizmo_rotation = totals["rotation"]
        settings.gizmo_scale = tuple(totals["scale"])
    except DATA_ERRORS:
        pass
    finally:
        _HEADER["updating"] = False


def _schedule_header_sync():
    """Show the gizmo's totals in the header (zero for a new selection) from
    a timer: drawing code cannot change data."""
    if _HEADER["reset_pending"]:
        return
    _HEADER["reset_pending"] = True

    def reset():
        _HEADER["reset_pending"] = False
        try:
            _sync_header()
        except DATA_ERRORS:
            pass
        return None

    try:
        bpy.app.timers.register(reset, first_interval=0.0)
    except (ValueError, RuntimeError):
        _HEADER["reset_pending"] = False


def _view3d_window(context):
    area = context.area
    if area is None or area.type != "VIEW_3D":
        return None, None
    for region in area.regions:
        if region.type == "WINDOW":
            return region, area.spaces.active.region_3d
    return None, None


def header_value_changed(context, which):
    """A field of the header was edited: move, turn or scale the selection
    around the pivot by the difference."""
    if _HEADER["updating"] or not _STATE.get("key"):
        return
    region, rv3d = _view3d_window(context)
    target = read_target(context, region, rv3d)
    if target is None or target.key != _STATE.get("key"):
        return
    settings = shapes.tool_settings(context)
    editor = Editor(target)
    totals = editor.totals0
    plane = target.plane
    pivot = plane.to2d(editor.pivot0)
    if which == "location":
        wanted = Vector(tuple(settings.gizmo_location))
        editor.commit(_translation2(wanted - totals["location"]), totals=dict(_totals_plus(totals), location=wanted))
    elif which == "rotation":
        angle = settings.gizmo_rotation - totals["rotation"]
        _STATE["angle"] = editor.angle0 + angle
        editor.commit(_about(pivot, _rotation2(angle)), totals=_totals_plus(totals, rotation=angle))
    elif which == "scale":
        wanted = list(settings.gizmo_scale)
        ratio = [wanted[i] / totals["scale"][i] if abs(totals["scale"][i]) > 1.0e-9 else 1.0 for i in (0, 1)]
        anchor = h_apply(editor.h0.inverted_safe(), pivot)
        local = _about(anchor, Matrix(((ratio[0], 0.0, 0.0), (0.0, ratio[1], 0.0), (0.0, 0.0, 1.0))))
        h = editor.h0 @ local
        editor.commit(h @ editor.h0.inverted_safe(), h=h, totals=dict(_totals_plus(totals), scale=wanted))
    if context.area is not None:
        context.area.tag_redraw()


class BGP_OT_GPShapeGizmoReset(Operator):
    """Put the gizmo and its pivot back around the selected strokes. The strokes do not change"""

    bl_idname = "bgp.gp_shape_gizmo_reset"
    bl_label = "Reset Gizmo"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return gizmo_enabled(context)

    def execute(self, context):
        reset_state()
        _sync_header()
        if context.area is not None:
            context.area.tag_redraw()
        return {"FINISHED"}


def draw_gizmo_toggle(self, context):
    """At the left of the Tool Header of the Select tools in Draw mode: the
    Shape Gizmo toggle, its reset and the gizmo's transform."""
    if context.mode != "PAINT_GREASE_PENCIL" or _active_tool_id(context) not in SELECT_TOOLS:
        return
    settings = shapes.tool_settings(context)
    if settings is None:
        return
    layout = self.layout
    row = layout.row(align=True)
    row.prop(settings, "show_gizmo", text="Shape Gizmo", icon="GIZMO", toggle=True)
    sub = row.row(align=True)
    sub.enabled = bool(settings.show_gizmo)
    sub.operator(BGP_OT_GPShapeGizmoReset.bl_idname, text="", icon="LOOP_BACK")
    row.popover(BGP_PT_GPShapeGizmoAdvanced.bl_idname, text="Advanced")
    if settings.show_gizmo and _STATE.get("key"):
        row = layout.row(align=True)
        row.label(text="", icon="CON_LOCLIKE")
        row.prop(settings, "gizmo_location", text="")
        row = layout.row(align=True)
        row.label(text="", icon="CON_ROTLIKE")
        sub = row.row(align=True)
        sub.ui_units_x = 3.5
        sub.prop(settings, "gizmo_rotation", text="")
        row = layout.row(align=True)
        row.label(text="", icon="CON_SIZELIKE")
        row.prop(settings, "gizmo_scale", text="")
    layout.separator()


class BGP_PT_GPShapeGizmoAdvanced(Panel):
    bl_idname = "BGP_PT_gp_shape_gizmo_advanced"
    bl_label = "Advanced"
    bl_space_type = "VIEW_3D"
    bl_region_type = "HEADER"

    def draw(self, context):
        settings = shapes.tool_settings(context)
        if settings is not None:
            self.layout.prop(settings, "select_last_shape")


class BGP_OT_GPDeleteSelected(Operator):
    bl_idname = "bgp.gp_delete_selected"
    bl_label = "Delete Selected"
    bl_description = "With a Select tool in Draw mode, X or Delete removes the selected points and strokes"
    bl_options = {"UNDO", "INTERNAL"}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (
            context.mode == "PAINT_GREASE_PENCIL" and obj is not None and obj.type == "GREASEPENCIL"
            and _active_tool_id(context) in SELECT_TOOLS
        )

    def execute(self, context):
        try:
            result = bpy.ops.grease_pencil.delete()
        except RuntimeError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        _STATE.clear()
        _schedule_header_sync()
        return {"FINISHED"} if "FINISHED" in result else {"CANCELLED"}


CLASSES = (
    BGP_OT_GPShapeGizmoEdit, BGP_OT_GPShapeGizmoReset, BGP_OT_GPDeleteSelected, BGP_PT_GPShapeGizmoAdvanced,
    BGP_GT_GPShapeBox, BGP_GGT_GPShapeBox,
)
_KEYMAP_ITEMS = []


def _register_keymap():
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig is None:
        return
    keymap = keyconfig.keymaps.new(name="Grease Pencil Draw Mode", space_type="EMPTY")
    for key in ("X", "DEL"):
        item = keymap.keymap_items.new(BGP_OT_GPDeleteSelected.bl_idname, key, "PRESS")
        _KEYMAP_ITEMS.append((keymap, item))


def register():
    register_classes(CLASSES)
    header = getattr(bpy.types, "VIEW3D_HT_tool_header", None)
    if header is not None:
        header.prepend(draw_gizmo_toggle)
    if not bpy.app.background:
        _register_keymap()


def unregister():
    header = getattr(bpy.types, "VIEW3D_HT_tool_header", None)
    if header is not None:
        try:
            header.remove(draw_gizmo_toggle)
        except (ValueError, RuntimeError):
            pass
    while _KEYMAP_ITEMS:
        keymap, item = _KEYMAP_ITEMS.pop()
        try:
            keymap.keymap_items.remove(item)
        except (ReferenceError, RuntimeError):
            pass
    _ACTIVE.clear()
    _stop_drawing()
    for timer in (_apply_retag, _select_last_shape):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    _STATE.clear()
    unregister_classes(CLASSES)
