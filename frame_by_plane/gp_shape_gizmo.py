"""Shape gizmo for Grease Pencil Draw mode with the Select tools (Blender 5.3).

A box around the selected strokes of the active layer:

- corner squares scale (Shift: keep proportions, Alt: from the pivot);
- side bars scale on one axis;
- the center cross is the pivot: drag it to move the strokes, Ctrl+drag to
  move only the pivot; the box outline moves the strokes too;
- the triangle under the box rotates around the pivot (Ctrl: 15 degree steps);
- the white dot marks the stroke's first point.

When the selection is one shape drawn with the shape tools, the box follows
the shape's own frame and the shape is rebuilt from its settings, with
handles for them: the square above the box for sides or star points, the
chevron for the star's inner radius, the arc mark for the corner roundness,
the dot at the top of an arc for its curvature and the squares at the ends
of lines, arrows and arcs. A shape whose points were edited by hand, a
polyline and a smooth line are moved as points. Points and handles are
not shown in Draw mode.

The Select tools' header has, at its left, a toggle to show or hide the
gizmo and a button that puts the gizmo back around the selection.
"""

from __future__ import annotations

import math

import blf
import bpy
import gpu
from bpy.props import IntProperty
from bpy.types import Gizmo, GizmoGroup, Operator
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector, geometry

from . import gp_shape_tools as shapes
from .gp_quick_shape import _curve_point_range, _layer_to_world
from .registration import register_classes, unregister_classes
from .runtime import FBP_DATA_ERRORS, fbp_warn_once

SELECT_TOOLS = frozenset({"builtin.select", "builtin.select_box", "builtin.select_lasso", "builtin.select_circle"})

# Parts of the gizmo.
MOVE, CORNER, SIDE, ROTATE, COUNT, INNER, ROUND, BULGE, END, EDGE, KNOT = (
    0, 1, 5, 9, 10, 11, 12, 13, 14, 16, 100,
)
_MAX_PARTS = KNOT + 3 * 256

_HIT_PX = 8.0
_SQUARE_PX = 5.0
_STALK_PX = 22.0
_COUNT_STEP_PX = 14.0

COLOR_LINE = (0.5, 0.5, 0.5, 0.9)
COLOR_SQUARE = (0.36, 0.36, 0.36, 1.0)
COLOR_BORDER = (0.12, 0.12, 0.12, 1.0)
COLOR_PILL = (0.15, 0.15, 0.15, 1.0)
COLOR_PILL_BORDER = (0.36, 0.36, 0.36, 1.0)
COLOR_WHITE = (0.95, 0.95, 0.95, 1.0)
COLOR_ACTIVE = (1.0, 0.62, 0.05, 1.0)

# Part under the mouse, and the edit being dragged (with the box to draw).
_HOVER = {"part": -1}
_ACTIVE = {}
# Pivots moved by hand, by selection.
_PIVOTS = {}


# -- target: what the gizmo edits ------------------------------------------------


def _active_tool_id(context):
    try:
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    except FBP_DATA_ERRORS:
        return ""
    return tool.idname if tool is not None else ""


def gizmo_enabled(context):
    if context.mode != "PAINT_GREASE_PENCIL":
        return False
    settings = shapes.tool_settings(context)
    if settings is None or not settings.show_gizmo:
        return False
    obj = context.active_object
    return obj is not None and obj.type == "GREASEPENCIL" and _active_tool_id(context) in SELECT_TOOLS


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
    except (TypeError, *FBP_DATA_ERRORS):
        values = [bool(item.value) for item in attribute.data]
    if attribute.domain == "CURVE":
        return [i for i in range(count) if values[i]]
    offsets = [0] * (count + 1)
    drawing.curve_offsets.foreach_get("value", offsets)
    return [i for i in range(count) if any(values[offsets[i]:offsets[i + 1]])]


def _stroke_positions(drawing, index, to_world):
    first, last = _curve_point_range(drawing, index)
    positions = drawing.attributes["position"].data
    return [to_world @ Vector(positions[i].vector) for i in range(first, last)]


def _bezier_knots(drawing, index, to_world):
    attributes = drawing.attributes
    if int(drawing.strokes[index].curve_type) != 2 or attributes.get("handle_left") is None:
        return None
    first, last = _curve_point_range(drawing, index)
    knots = []
    for i in range(first, last):
        knots.append((
            to_world @ Vector(attributes["handle_left"].data[i].vector),
            to_world @ Vector(attributes["position"].data[i].vector),
            to_world @ Vector(attributes["handle_right"].data[i].vector),
        ))
    return knots


class Target:
    """The strokes under the gizmo and their box, in world space."""

    def __init__(self):
        self.obj = self.layer = self.drawing = None
        self.to_world = self.to_layer = None
        self.strokes = []
        self.shape = None  # dict from shapes.read_shape, axes in world space
        self.parametric = False
        self.origin = self.x_axis = self.y_axis = self.normal = None
        self.box = (0.0, 0.0, 0.0, 0.0)  # min x, max x, min y, max y
        self.pivot = None
        self.first = None
        self.bezier = None  # knots of a single Bezier stroke
        self.key = None

    # Frame helpers.
    def world(self, x, y):
        return self.origin + self.x_axis * x + self.y_axis * y

    def local(self, point):
        offset = point - self.origin
        return offset.dot(self.x_axis), offset.dot(self.y_axis)

    def copy(self):
        other = Target()
        other.__dict__.update(self.__dict__)
        return other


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
    strokes = _selected_strokes(drawing)
    if not strokes:
        return None
    target = Target()
    target.obj, target.layer, target.drawing = obj, layer, drawing
    target.to_world = _layer_to_world(obj, layer)
    target.to_layer = target.to_world.inverted_safe()
    linear = target.to_world.to_3x3()
    shape_ids = set()
    attribute = drawing.attributes.get("fbp_shape_id")
    if attribute is not None and attribute.domain == "CURVE":
        shape_ids = {int(attribute.data[i].value) for i in strokes}
    if len(shape_ids) == 1 and 0 not in shape_ids:
        shape_id = next(iter(shape_ids))
        strokes = shapes.find_shape_strokes(drawing, shape_id)
        shape = shapes.read_shape(drawing, strokes[0])
        if shape is not None:
            for index in strokes[1:]:
                other = shapes.read_shape(drawing, index)
                if other is None or other["params"].get("edited"):
                    shape["params"]["edited"] = True
            center = target.to_world @ shape["center"]
            u, v = linear @ shape["u"], linear @ shape["v"]
            shape["center"], shape["rx"], shape["ry"] = center, u.length, v.length
            x_axis = u.normalized() if u.length > 1.0e-12 else None
            y_axis = v.normalized() if v.length > 1.0e-12 else None
            if x_axis is not None and y_axis is not None and abs(x_axis.dot(y_axis)) < 1.0e-3:
                target.shape = shape
                target.parametric = not shape["params"]["edited"]
                target.origin, target.x_axis = center, x_axis
                target.y_axis = (y_axis - x_axis * y_axis.dot(x_axis)).normalized()
    target.strokes = strokes
    if target.shape is None:
        if region is None or rv3d is None:
            return None
        origin, x_axis, y_axis, _normal = shapes.drawing_plane(context, region, rv3d, obj)
        target.origin, target.x_axis, target.y_axis = origin, x_axis, y_axis
    target.normal = target.x_axis.cross(target.y_axis).normalized()
    points = []
    for index in strokes:
        points += _stroke_positions(drawing, index, target.to_world)
    if not points:
        return None
    target.first = points[0]
    xs, ys = zip(*(target.local(p) for p in points))
    target.box = (min(xs), max(xs), min(ys), max(ys))
    if target.shape is None:
        # The box's frame sits at its center, like a shape's.
        cx, cy = (target.box[0] + target.box[1]) / 2.0, (target.box[2] + target.box[3]) / 2.0
        target.origin = target.world(cx, cy)
        target.box = (target.box[0] - cx, target.box[1] - cx, target.box[2] - cy, target.box[3] - cy)
    # Draw mode shows no points or handles: the box edits the strokes as a
    # whole. (Points and handles are edited in Edit Mode.)
    target.bezier = None
    target.key = (obj.name, layer.name, target.shape["id"] if target.shape else tuple(strokes))
    pivot = _PIVOTS.get(target.key)
    if pivot is None:
        box = target.box
        pivot = target.world((box[0] + box[1]) / 2.0, (box[2] + box[3]) / 2.0)
    target.pivot = pivot
    return target


# -- screen layout of the parts -------------------------------------------------


def _screen(region, rv3d, point):
    result = view3d_utils.location_3d_to_region_2d(region, rv3d, point)
    return Vector((result.x, result.y)) if result is not None else None


def _end_kinds(target):
    return target.parametric and target.shape["kind"] in (shapes.LINE, shapes.ARROW, shapes.ARC)


def layout_parts(target, region, rv3d):
    """Screen positions of the parts: [(part, shape, data)]; draw order."""
    project = lambda p: _screen(region, rv3d, p)  # noqa: E731
    x0, x1, y0, y1 = target.box
    corners = [project(target.world(x, y)) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    if any(c is None for c in corners):
        return []
    parts = [(EDGE, "box", corners)]
    width = (corners[1] - corners[0]).length
    height = (corners[3] - corners[0]).length
    center = sum(corners, Vector((0.0, 0.0))) / 4.0
    down = (corners[0] + corners[1]) / 2.0 - center
    up = (corners[2] + corners[3]) / 2.0 - center
    if down.length < 1.0e-3:
        axis = project(target.world(0.0, 1.0)) - project(target.world(0.0, 0.0))
        down = -axis.normalized() if axis.length > 1.0e-6 else Vector((0.0, -1.0))
        up = -down
    down, up = down.normalized(), up.normalized()
    ends = _end_kinds(target)
    # Rotate: a triangle under the box.
    bottom = (corners[0] + corners[1]) / 2.0
    parts.append((None, "stalk", (bottom, bottom + down * (_STALK_PX - 6.0))))
    parts.append((ROTATE, "triangle", (bottom + down * _STALK_PX, -down)))
    kind = target.shape["kind"] if target.parametric else None
    top = (corners[2] + corners[3]) / 2.0
    if kind in (shapes.POLYGON, shapes.STAR):
        parts.append((None, "stalk", (top, top + up * (_STALK_PX - _SQUARE_PX))))
        parts.append((COUNT, "square", (top + up * _STALK_PX, up)))
    if not ends:
        wide, tall = width > 2.0 * _HIT_PX, height > 2.0 * _HIT_PX
        sides = (((corners[3], corners[0]), (corners[1], corners[2])), ((corners[0], corners[1]), (corners[2], corners[3])))
        if wide and tall:
            for n, (a, b) in enumerate(sides[0] + sides[1]):
                parts.append((SIDE + n, "pill", (a, b)))
            for n, corner in enumerate(corners):
                parts.append((CORNER + n, "square", (corner, (corner - center).normalized())))
        elif wide or tall:
            # A flat box: a square at each end scales its length.
            first = 0 if wide else 2
            for n, (a, b) in enumerate(sides[0] if wide else sides[1]):
                parts.append((SIDE + first + n, "square", ((a + b) / 2.0, up)))
    shape = target.shape
    if target.parametric:
        rx, ry = shape["rx"], shape["ry"]
        params = shape["params"]
        if ends:
            parts.append((END, "square", (project(target.world(-rx, 0.0)), up)))
            parts.append((END + 1, "square", (project(target.world(rx, 0.0)), up)))
        if kind == shapes.ARC:
            sagitta = rx * math.tan(params.get("angle", math.radians(90.0)) / 4.0)
            apex = project(target.world(0.0, sagitta))
            parts.append((BULGE, "dot", (apex, up)))
        if kind == shapes.STAR:
            points = params.get("sides", 5)
            inner = params.get("inner", 0.5)
            # The inner corner nearest the bottom.
            k = min(range(1, 2 * points, 2), key=lambda k: abs(((math.pi / 2.0 - math.pi * k / points) + math.pi / 2.0 + math.pi) % (2.0 * math.pi) - math.pi))
            angle = math.pi / 2.0 - math.pi * k / points
            corner = project(target.world(rx * inner * math.cos(angle), ry * inner * math.sin(angle)))
            outward = project(target.world(rx * math.cos(angle), ry * math.sin(angle))) - corner
            outward = outward.normalized() if outward.length > 1.0e-6 else -up
            parts.append((INNER, "chevron", (corner + outward * 10.0, outward)))
        corner_vertex = _round_corner(target)
        if corner_vertex is not None:
            vertex = project(target.world(*corner_vertex))
            to_center = project(target.world(0.0, 0.0)) - vertex
            if to_center.length > 1.0e-6:
                out = -to_center.normalized()
                parts.append((ROUND, "arcmark", (vertex + out * 12.0, out)))
    if target.bezier is not None:
        for k, (left, point, right) in enumerate(target.bezier):
            a, b, c = project(left), project(point), project(right)
            if a is None or b is None or c is None:
                continue
            parts.append((None, "line", (a, c)))
            parts.append((KNOT + 3 * k, "handle", (a,)))
            parts.append((KNOT + 3 * k + 2, "handle", (c,)))
            parts.append((KNOT + 3 * k + 1, "knot", (b,)))
    first = project(target.first)
    if first is not None:
        parts.append((None, "dot", (first, up)))
    pivot = project(target.pivot)
    if pivot is not None:
        parts.append((MOVE, "cross", (pivot,)))
    return parts


def _round_corner(target):
    """Local position of the corner with the roundness mark, or None."""
    shape = target.shape
    kind = shape["kind"]
    rx, ry = shape["rx"], shape["ry"]
    if kind == shapes.RECT:
        return (rx, ry)
    if kind == shapes.POLYGON:
        sides = shape["params"].get("sides", 3)
        angle = math.pi / 2.0 - 2.0 * math.pi / sides
        return (rx * math.cos(angle), ry * math.sin(angle))
    if kind == shapes.STAR:
        points = shape["params"].get("sides", 5)
        angle = math.pi / 2.0 - 2.0 * math.pi / points
        return (rx * math.cos(angle), ry * math.sin(angle))
    return None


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
        else:
            distance = (data[0] - mouse).length
        # Points and handles win over the box parts when they overlap.
        if part >= KNOT or part in (MOVE, BULGE, END, END + 1):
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


def draw_parts(parts, hover, active, label=None):
    gpu.state.blend_set("ALPHA")
    dragging = active is not None
    line_color = COLOR_ACTIVE if dragging and active in (ROTATE, MOVE, EDGE) or (dragging and CORNER <= active < ROTATE) else COLOR_LINE
    for part, shape, data in parts:
        lit = part is not None and (part == active or (not dragging and part == hover))
        if shape == "box":
            _draw_lines(data, line_color, 1.0, closed=True)
        elif shape == "stalk":
            _draw_lines(data, line_color, 1.0)
        elif shape == "line":
            _draw_lines(data, COLOR_LINE, 1.0)
        elif shape == "square":
            center, direction = data
            outline = _rounded_rect(center, _SQUARE_PX, _SQUARE_PX, 1.5, Vector((1.0, 0.0)))
            _draw_fill(outline, COLOR_ACTIVE if lit else COLOR_SQUARE)
            _draw_lines(outline, COLOR_BORDER, 1.0, closed=True)
        elif shape == "pill":
            a, b = _pill_ends(*data)
            direction = (b - a).normalized() if (b - a).length > 1.0e-6 else Vector((1.0, 0.0))
            outline = _rounded_rect((a + b) / 2.0, (b - a).length / 2.0 + 3.0, 3.0, 3.0, direction)
            _draw_fill(outline, COLOR_ACTIVE if lit else COLOR_PILL)
            _draw_lines(outline, COLOR_ACTIVE if lit else COLOR_PILL_BORDER, 1.0, closed=True)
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
            center, direction = data
            side = Vector((-direction.y, direction.x))
            points = [center - direction * 3.0 + side * 6.0, center + direction * 3.0, center - direction * 3.0 - side * 6.0]
            _draw_lines(points, COLOR_BORDER, 5.0)
            _draw_lines(points, COLOR_ACTIVE if lit else COLOR_WHITE, 3.0)
        elif shape == "arcmark":
            center, direction = data
            base = math.atan2(direction.y, direction.x)
            points = [center + Vector((math.cos(base + t), math.sin(base + t))) * 7.0 - direction * 7.0
                      for t in (math.radians(a) for a in range(-60, 61, 15))]
            _draw_lines(points, COLOR_BORDER, 5.0)
            _draw_lines(points, COLOR_ACTIVE if lit else COLOR_WHITE, 3.0)
        elif shape == "knot":
            outline = _rounded_rect(data[0], 4.0, 4.0, 1.0, Vector((1.0, 0.0)))
            _draw_fill(outline, COLOR_ACTIVE if lit else COLOR_WHITE)
            _draw_lines(outline, COLOR_BORDER, 1.0, closed=True)
        elif shape == "handle":
            outline = _circle(data[0], 3.5, 12)
            _draw_fill(outline, COLOR_ACTIVE if lit else COLOR_SQUARE)
            _draw_lines(outline, COLOR_WHITE, 1.0, closed=True)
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


class FBP_GT_GPShapeBox(Gizmo):
    bl_idname = "FBP_GT_gp_shape_box"

    def _parts(self, context):
        target = _ACTIVE.get("target") or getattr(self.group, "target", None)
        if target is None:
            return []
        return layout_parts(target, context.region, context.region_data)

    def draw(self, context):
        try:
            parts = self._parts(context)
            if not parts:
                return
            active = _ACTIVE.get("part")
            hover = _HOVER["part"] if self.is_highlight else -1
            draw_parts(parts, hover, active, _ACTIVE.get("label"))
        except FBP_DATA_ERRORS as exc:
            fbp_warn_once("gp_shape_gizmo.draw", "Could not draw the shape gizmo", exc)

    def test_select(self, context, location):
        try:
            parts = self._parts(context)
        except FBP_DATA_ERRORS:
            return -1
        part = hit_part(parts, Vector(location)) if parts else -1
        _HOVER["part"] = part
        return part


class FBP_GGT_GPShapeBox(GizmoGroup):
    bl_idname = "FBP_GGT_gp_shape_box"
    bl_label = "Shape Gizmo"
    bl_space_type = "VIEW_3D"
    bl_region_type = "WINDOW"
    bl_options = {"PERSISTENT", "SHOW_MODAL_ALL"}

    @classmethod
    def poll(cls, context):
        return gizmo_enabled(context)

    def setup(self, context):
        gizmo = self.gizmos.new(FBP_GT_GPShapeBox.bl_idname)
        for part in range(_MAX_PARTS):
            props = gizmo.target_set_operator(FBP_OT_GPShapeGizmoEdit.bl_idname, index=part)
            props.part = part
        self.box = gizmo
        self.target = None

    def draw_prepare(self, context):
        try:
            self.target = read_target(context, context.region, context.region_data)
        except FBP_DATA_ERRORS as exc:
            self.target = None
            fbp_warn_once("gp_shape_gizmo.read", "Could not read the selected strokes", exc)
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


class FBP_OT_GPShapeGizmoEdit(Operator):
    """Drag to edit the selected strokes"""

    bl_idname = "fbp.gp_shape_gizmo_edit"
    bl_label = "Edit Shape"
    bl_options = {"UNDO", "BLOCKING", "INTERNAL"}

    part: IntProperty(name="Part", default=-1, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.mode == "PAINT_GREASE_PENCIL"

    def invoke(self, context, event):
        region, rv3d = context.region, context.region_data
        target = read_target(context, region, rv3d)
        if target is None or rv3d is None:
            return {"CANCELLED"}
        self.region, self.rv3d = region, rv3d
        self.target = target
        self.mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self.press = self._plane_point(self.mouse)
        if self.press is None:
            return {"CANCELLED"}
        self.points, self.frames = _snapshot(target.drawing, target.strokes)
        self.drawing_pointer = int(target.drawing.as_pointer())
        if target.parametric:
            shape = target.shape
            self.params = dict(shape["params"])
            self.params.pop("edited", None)
            self.params["rx"], self.params["ry"] = shape["rx"], shape["ry"]
            self.styles = [_read_style(target.drawing, i) for i in target.strokes]
        self.pivot_stored = target.key in _PIVOTS
        # Shapes still made from their settings: they stay so after a move,
        # a rotation or a uniform scale.
        self.valid = set()
        for index in target.strokes:
            shape = shapes.read_shape(target.drawing, index)
            if shape is not None and not shape["params"].get("edited"):
                self.valid.add(index)
        _ACTIVE.clear()
        _ACTIVE.update(part=self.part, target=target)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    # Geometry helpers.
    def _plane_point(self, mouse):
        target = self.target
        start = view3d_utils.region_2d_to_origin_3d(self.region, self.rv3d, mouse)
        direction = view3d_utils.region_2d_to_vector_3d(self.region, self.rv3d, mouse)
        return geometry.intersect_line_plane(start, start + direction, target.origin, target.normal)

    def _screen(self, point):
        return _screen(self.region, self.rv3d, point)

    def modal(self, context, event):
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_CTRL", "RIGHT_CTRL", "LEFT_ALT", "RIGHT_ALT"}:
            try:
                self._apply(context, event)
            except FBP_DATA_ERRORS as exc:
                fbp_warn_once("gp_shape_gizmo.edit", "Could not edit the shape", exc)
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
                self._restore()
            except FBP_DATA_ERRORS:
                pass
        _ACTIVE.clear()
        context.area.header_text_set(None)
        context.area.tag_redraw()
        return {"CANCELLED"} if cancel else {"FINISHED"}

    def _restore(self):
        target = self.target
        drawing = target.drawing
        if self.target.parametric:
            shape = target.shape
            self._rebuild(shape["center"], target.x_axis, target.y_axis, dict(self.params))
        else:
            self._write_points(Matrix.Identity(4))
        if target.key in _PIVOTS and not self.pivot_stored:
            del _PIVOTS[target.key]
        drawing.tag_positions_changed()

    # Writing.
    def _write_points(self, matrix):
        """Points of the strokes from the snapshot through ``matrix`` (world)."""
        target = self.target
        drawing = target.drawing
        attributes = drawing.attributes
        layer_matrix = target.to_layer @ matrix @ target.to_world
        linear = layer_matrix.to_3x3()
        for index in target.strokes:
            first, _last = _curve_point_range(drawing, index)
            for name, values in self.points[index].items():
                data = attributes[name].data
                for offset, value in enumerate(values):
                    data[first + offset].vector = layer_matrix @ value
            frame = self.frames.get(index) or {}
            for name, value in frame.items():
                attribute = attributes[name]
                attribute.data[index].vector = layer_matrix @ value if name == "fbp_shape_center" else linear @ value
        if self.valid:
            world = matrix.to_3x3()
            sx, sy = (world @ self.target.x_axis).length, (world @ self.target.y_axis).length
            if abs(sx - sy) <= 1.0e-6 * max(sx, sy, 1.0) and attributes.get("fbp_shape_check") is not None:
                for index in self.valid:
                    attributes["fbp_shape_check"].data[index].value = shapes.stroke_checksum(drawing, index)
        drawing.tag_positions_changed()

    def _rebuild(self, center, x_axis, y_axis, params):
        target = self.target
        kind = target.shape["kind"]
        frame = shapes.ShapeFrame(center, x_axis, y_axis, target.to_layer)
        indices = shapes.find_shape_strokes(target.drawing, target.shape["id"])
        style = self.styles[0]
        shapes.place_shape(target.drawing, kind, params, frame, style, indices, target.shape["id"])
        # The arrow head keeps its own style; new points stay selected.
        for n, index in enumerate(shapes.find_shape_strokes(target.drawing, target.shape["id"])):
            if n < len(self.styles) and self.styles[n] != style:
                _restyle(target.drawing, index, self.styles[n])
            _select_stroke(target.drawing, index)
        target.drawing.tag_positions_changed()

    # The edit.
    def _apply(self, context, event):
        target = self.target
        if int(target.drawing.as_pointer()) != self.drawing_pointer:
            return
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        point = self._plane_point(mouse)
        if point is None:
            return
        part = self.part
        shown = target.copy()
        label = None
        if part in (MOVE, EDGE):
            delta = point - self.press
            if part == MOVE and (event.ctrl or event.oskey):
                _PIVOTS[target.key] = target.pivot + delta
                shown.pivot = target.pivot + delta
                _ACTIVE.update(target=shown)
                return
            matrix = Matrix.Translation(delta)
            label = self._distance_label(delta)
        elif CORNER <= part < ROTATE:
            matrix, label = self._scale_matrix(part, point, event)
        elif part == ROTATE:
            matrix, label = self._rotate_matrix(point, event)
        elif part >= KNOT:
            self._knot_edit(part, point, event)
            _ACTIVE.update(target=read_target(context, self.region, self.rv3d) or shown)
            return
        else:
            label = self._shape_edit(part, point, mouse, event)
            _ACTIVE.update(target=read_target(context, self.region, self.rv3d) or shown, label=label)
            context.area.header_text_set(label[1] if label else None)
            return
        # Move, scale or rotate: the box follows the matrix.
        linear = matrix.to_3x3()
        shown.origin = matrix @ target.origin
        x_axis, y_axis = linear @ target.x_axis, linear @ target.y_axis
        sx, sy = x_axis.length, y_axis.length
        if sx > 1.0e-12 and sy > 1.0e-12:
            shown.x_axis, shown.y_axis = x_axis / sx, y_axis / sy
            x0, x1, y0, y1 = target.box
            shown.box = tuple(sorted((x0 * sx, x1 * sx))) + tuple(sorted((y0 * sy, y1 * sy)))
            if linear.determinant() < 0.0:
                # A mirror: keep the frame right handed for the box.
                pass
        shown.first = matrix @ target.first
        shown.pivot = target.pivot if (CORNER <= part < ROTATE and event.alt) or part == ROTATE else matrix @ target.pivot
        if target.key in _PIVOTS:
            _PIVOTS[target.key] = shown.pivot
        if target.parametric:
            params = dict(self.params)
            params["rx"] *= sx
            params["ry"] *= sy
            center = matrix @ target.shape["center"]
            self._rebuild(center, shown.x_axis, shown.y_axis, params)
        else:
            self._write_points(matrix)
        if target.bezier is not None:
            shown.bezier = [tuple(matrix @ p for p in knot) for knot in target.bezier]
        _ACTIVE.update(target=shown, label=(mouse, label) if label else None)
        context.area.header_text_set(label)

    def _distance_label(self, delta):
        return "%.3f, %.3f" % (delta.dot(self.target.x_axis), delta.dot(self.target.y_axis))

    def _scale_matrix(self, part, point, event):
        target = self.target
        x0, x1, y0, y1 = target.box
        corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        if part < SIDE:
            n = part - CORNER
            grab = corners[n]
            anchor = corners[(n + 2) % 4]
            axes = (True, True)
        else:
            n = part - SIDE
            middle_y, middle_x = (y0 + y1) / 2.0, (x0 + x1) / 2.0
            grab, anchor = (((x0, middle_y), (x1, middle_y)), ((x1, middle_y), (x0, middle_y)),
                            ((middle_x, y0), (middle_x, y1)), ((middle_x, y1), (middle_x, y0)))[n]
            axes = (n < 2, n >= 2)
        if event.alt:
            anchor = target.local(target.pivot)
        press = target.local(self.press)
        now = target.local(point)
        # The point grabbed follows the mouse, without a jump at the press.
        grab = (grab[0] + now[0] - press[0], grab[1] + now[1] - press[1])
        original = corners[part - CORNER] if part < SIDE else (((x0, (y0 + y1) / 2.0), (x1, (y0 + y1) / 2.0), ((x0 + x1) / 2.0, y0), ((x0 + x1) / 2.0, y1))[part - SIDE])
        scale = [1.0, 1.0]
        for axis in (0, 1):
            if axes[axis]:
                span = original[axis] - anchor[axis]
                if abs(span) > 1.0e-9:
                    scale[axis] = (grab[axis] - anchor[axis]) / span
        if event.shift:
            if axes == (True, True):
                uniform = max(scale, key=abs)
            else:
                uniform = scale[0] if axes[0] else scale[1]
            scale = [uniform, uniform]
        for axis in (0, 1):
            if abs(scale[axis]) < 1.0e-4:
                scale[axis] = math.copysign(1.0e-4, scale[axis] or 1.0)
        if target.parametric and target.shape["kind"] in (shapes.ARC, shapes.ARROW, shapes.LINE):
            uniform = scale[0] if axes[0] else scale[1]
            scale = [uniform, uniform]
        basis = Matrix((target.x_axis, target.y_axis, target.normal)).transposed()
        linear = basis @ Matrix.Diagonal((scale[0], scale[1], 1.0)) @ basis.transposed()
        anchor_world = target.world(*anchor)
        matrix = Matrix.Translation(anchor_world) @ linear.to_4x4() @ Matrix.Translation(-anchor_world)
        return matrix, "%.0f%% x %.0f%%" % (scale[0] * 100.0, scale[1] * 100.0)

    def _rotate_matrix(self, point, event):
        target = self.target
        pivot = target.pivot
        a = target.local(self.press)
        b = target.local(point)
        p = target.local(pivot)
        angle = math.atan2(b[1] - p[1], b[0] - p[0]) - math.atan2(a[1] - p[1], a[0] - p[0])
        angle = (angle + math.pi) % (2.0 * math.pi) - math.pi
        if event.ctrl or event.oskey:
            step = math.radians(15.0)
            angle = round(angle / step) * step
        if event.shift:
            angle = round(angle / math.radians(1.0)) * math.radians(1.0)
        rotation = Matrix.Rotation(angle, 4, target.normal)
        matrix = Matrix.Translation(pivot) @ rotation @ Matrix.Translation(-pivot)
        return matrix, "%.1f°" % math.degrees(angle)

    def _shape_edit(self, part, point, mouse, event):
        """Handles of the shape's own settings: rebuild with new settings."""
        target = self.target
        if not target.parametric:
            return None
        shape = target.shape
        kind = shape["kind"]
        params = dict(self.params)
        center = shape["center"]
        x_axis, y_axis = target.x_axis, target.y_axis
        local = target.local(point)
        rx, ry = params["rx"], params["ry"]
        label = None
        if part == COUNT:
            steps = round((mouse - self.mouse).dot(self._screen_up()) / _COUNT_STEP_PX)
            params["sides"] = max(3, min(64, int(self.params.get("sides", 3)) + steps))
            label = "%s: %d" % (bpy.app.translations.pgettext_iface("Points" if kind == shapes.STAR else "Sides"), params["sides"])
        elif part == INNER:
            points = params.get("sides", 5)
            k = min(range(1, 2 * points, 2), key=lambda k: abs(((math.pi / 2.0 - math.pi * k / points) + math.pi / 2.0 + math.pi) % (2.0 * math.pi) - math.pi))
            angle = math.pi / 2.0 - math.pi * k / points
            unit = (local[0] / max(rx, 1.0e-9), local[1] / max(ry, 1.0e-9))
            params["inner"] = max(0.05, min(1.0, unit[0] * math.cos(angle) + unit[1] * math.sin(angle)))
            label = "%s: %.2f" % (bpy.app.translations.pgettext_iface("Inner Radius"), params["inner"])
        elif part == ROUND:
            vertex = _round_corner(target)
            screen_vertex = self._screen(target.world(*vertex))
            screen_center = self._screen(target.world(0.0, 0.0))
            if screen_vertex is None or screen_center is None:
                return None
            inward = screen_center - screen_vertex
            distance = max(inward.length, 1.0)
            moved = (mouse - self.mouse).dot(inward.normalized())
            params["roundness"] = max(0.0, min(1.0, self.params.get("roundness", 0.0) + 1.5 * moved / distance))
            label = "%s: %.2f" % (bpy.app.translations.pgettext_iface("Roundness"), params["roundness"])
        elif part == BULGE:
            sagitta = local[1]
            if sagitta < 0.0:
                y_axis = -y_axis
                sagitta = -sagitta
            angle = 4.0 * math.atan2(sagitta, max(rx, 1.0e-9))
            params["angle"] = max(math.radians(5.0), min(math.radians(350.0), angle))
            label = "%s: %.0f°" % (bpy.app.translations.pgettext_iface("Angle"), math.degrees(params["angle"]))
        elif part in (END, END + 1):
            start = target.world(-rx, 0.0)
            end = target.world(rx, 0.0)
            if part == END:
                start = point
            else:
                end = point
            if event.ctrl or event.oskey:
                fixed, moving = (end, start) if part == END else (start, end)
                screen_fixed, screen_moving = self._screen(fixed), mouse
                if screen_fixed is not None:
                    from .gp_quick_shape import quick_shape_settings, snap_screen_angle

                    snapped = snap_screen_angle(tuple(screen_fixed), tuple(screen_moving), quick_shape_settings(bpy.context)[2])
                    snapped_point = self._plane_point(Vector(snapped))
                    if snapped_point is not None:
                        if part == END:
                            start = snapped_point
                        else:
                            end = snapped_point
            chord = end - start
            if chord.length < 1.0e-6:
                return None
            sign = 1.0 if y_axis.dot(target.normal.cross(x_axis)) >= 0.0 else -1.0
            x_axis = chord.normalized()
            y_axis = target.normal.cross(x_axis) * sign
            params["rx"] = params["ry"] = chord.length / 2.0
            center = (start + end) / 2.0
            label = "%s: %.3f" % (bpy.app.translations.pgettext_iface("Length"), chord.length)
        else:
            return None
        self._rebuild(center, x_axis, y_axis, params)
        return (mouse, label) if label else None

    def _screen_up(self):
        target = self.target
        a = self._screen(target.world(0.0, 0.0))
        b = self._screen(target.world(0.0, 1.0))
        if a is None or b is None or (b - a).length < 1.0e-9:
            return Vector((0.0, 1.0))
        return (b - a).normalized()

    def _knot_edit(self, part, point, event):
        target = self.target
        index = target.strokes[0]
        drawing = target.drawing
        attributes = drawing.attributes
        first, _last = _curve_point_range(drawing, index)
        knot, which = divmod(part - KNOT, 3)
        original = self.points[index]
        if knot >= len(original["position"]):
            return
        to_layer = target.to_layer
        delta_world = point - self.press
        delta = to_layer.to_3x3() @ delta_world
        i = first + knot
        if which == 1:
            for name in ("position", "handle_left", "handle_right"):
                attributes[name].data[i].vector = original[name][knot] + delta
        else:
            name, other = ("handle_left", "handle_right") if which == 0 else ("handle_right", "handle_left")
            moved = original[name][knot] + delta
            attributes[name].data[i].vector = moved
            center = original["position"][knot]
            types = (attributes["handle_type_left"].data[i].value, attributes["handle_type_right"].data[i].value)
            if types[0] in (1, 3) or types[1] in (1, 3):
                # Aligned (or automatic) handles stay aligned, unless Shift.
                if event.shift:
                    attributes["handle_type_left"].data[i].value = 0
                    attributes["handle_type_right"].data[i].value = 0
                    attributes[other].data[i].vector = original[other][knot]
                else:
                    attributes["handle_type_left"].data[i].value = 3
                    attributes["handle_type_right"].data[i].value = 3
                    direction = center - moved
                    length = (original[other][knot] - center).length
                    if direction.length > 1.0e-9:
                        attributes[other].data[i].vector = center + direction.normalized() * length
        drawing.tag_positions_changed()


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


# -- header toggle -------------------------------------------------------------


class FBP_OT_GPShapeGizmoReset(Operator):
    """Put the gizmo and its pivot back around the selected strokes. The strokes do not change"""

    bl_idname = "fbp.gp_shape_gizmo_reset"
    bl_label = "Reset Gizmo"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return gizmo_enabled(context)

    def execute(self, context):
        target = read_target(context, context.region, context.region_data)
        if target is not None:
            _PIVOTS.pop(target.key, None)
        else:
            _PIVOTS.clear()
        if context.area is not None:
            context.area.tag_redraw()
        return {"FINISHED"}


def draw_gizmo_toggle(self, context):
    """At the left of the Tool Header of the Select tools in Draw mode: the
    Shape Gizmo toggle and its reset."""
    if context.mode != "PAINT_GREASE_PENCIL" or _active_tool_id(context) not in SELECT_TOOLS:
        return
    settings = shapes.tool_settings(context)
    if settings is None:
        return
    row = self.layout.row(align=True)
    row.prop(settings, "show_gizmo", text="Shape Gizmo", icon="GIZMO", toggle=True)
    sub = row.row(align=True)
    sub.enabled = bool(settings.show_gizmo)
    sub.operator(FBP_OT_GPShapeGizmoReset.bl_idname, text="", icon="LOOP_BACK")
    self.layout.separator()


CLASSES = (FBP_OT_GPShapeGizmoEdit, FBP_OT_GPShapeGizmoReset, FBP_GT_GPShapeBox, FBP_GGT_GPShapeBox)


def register():
    register_classes(CLASSES)
    header = getattr(bpy.types, "VIEW3D_HT_tool_header", None)
    if header is not None:
        header.prepend(draw_gizmo_toggle)


def unregister():
    header = getattr(bpy.types, "VIEW3D_HT_tool_header", None)
    if header is not None:
        try:
            header.remove(draw_gizmo_toggle)
        except (ValueError, RuntimeError):
            pass
    _ACTIVE.clear()
    _PIVOTS.clear()
    unregister_classes(CLASSES)
