"""Grease Pencil shape tools for the Draw mode toolbar.

Line, Arc, Arrow, Rectangle, Ellipse, Polygon, Star, Polyline and Smooth
Line. Drag to draw (Polyline: click each point, double-click or Enter to
finish). While drawing: mouse wheel for sides, star points or points, Shift
for precision, Ctrl to snap (angles, squares and circles), Alt to draw from
the center.

The Tool Header shows the brush, its colors (material, stroke and fill) and
size, then the shape's own settings: Width and Height, sides or points,
inner radius, corner type and roundness. Changing them also changes the
shape just drawn.

Every shape stroke keeps its parameters in curve attributes (``fbp_shape_*``)
so it can be rebuilt with other settings.
"""

from __future__ import annotations

import math
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty
from bpy.types import Operator, PropertyGroup, WorkSpaceTool
from bpy_extras import view3d_utils
from mathutils import Vector, geometry

from . import gp_quick_shape as quick
from .gp_quick_shape import (
    CORNER_TYPE_ITEMS,
    MAX_CORNER_POINTS,
    _HANDLE_ALIGN,
    _HANDLE_FREE,
    _curve_point_range,
    _layer_to_world,
    corner_knots,
    shape_knots,
)
from .registration import register_classes, unregister_classes
from .runtime import FBP_DATA_ERRORS, fbp_warn_once

LINE, ARC, ARROW = "LINE", "ARC", "ARROW"
RECT, ELLIPSE, POLYGON, STAR = "RECT", "ELLIPSE", "POLYGON", "STAR"
POLYLINE, SMOOTH = "POLYLINE", "SMOOTH"
KINDS = (LINE, ARC, ARROW, RECT, ELLIPSE, POLYGON, STAR, POLYLINE, SMOOTH)
KIND_CODES = {kind: index + 1 for index, kind in enumerate(KINDS)}
KIND_ITEMS = tuple((kind, kind.title(), "") for kind in KINDS)
BOX_KINDS = frozenset({RECT, ELLIPSE, POLYGON, STAR})
CORNER_KINDS = frozenset({RECT, POLYGON, STAR, POLYLINE})
# Open shapes that may still be filled (the Draw tool fills open strokes too).
OPEN_FILL_KINDS = frozenset({POLYLINE, SMOOTH})
CURVE_TYPE = {
    LINE: "POLY", ARC: "BEZIER", ARROW: "POLY", RECT: "POLY", ELLIPSE: "POLY",
    POLYGON: "POLY", STAR: "POLY", POLYLINE: "POLY", SMOOTH: "BEZIER",
}
ICON_DIR = os.path.join(os.path.dirname(__file__), "assets", "icons", "tools")
_CLICK_PX = 4.0
_PRECISION = 0.25
# Last shape drawn: what the Tool Header settings change.
_LAST = {}
_UPDATING = {"active": False}


# -- settings ------------------------------------------------------------------


def _size_changed(self, context):
    # The size fields set the last shape's size; the other settings keep
    # the size it has now (it may have been scaled since).
    if _LAST:
        _LAST["use_size"] = True
    _settings_changed(self, context)


def _settings_changed(self, context):
    if _UPDATING["active"]:
        return
    try:
        rebuild_last_shape(context)
    except FBP_DATA_ERRORS as exc:
        fbp_warn_once("gp_shape_tools.rebuild", "Could not change the last shape", exc)


def _gizmo_changed(context, which):
    try:
        from . import gp_shape_gizmo

        gp_shape_gizmo.header_value_changed(context, which)
    except FBP_DATA_ERRORS as exc:
        fbp_warn_once("gp_shape_tools.gizmo", "Could not change the selection", exc)


def _gizmo_location_changed(self, context):
    _gizmo_changed(context, "location")


def _gizmo_rotation_changed(self, context):
    _gizmo_changed(context, "rotation")


def _gizmo_scale_changed(self, context):
    _gizmo_changed(context, "scale")


class FBP_GPShapeToolSettings(PropertyGroup):
    size_x: FloatProperty(
        name="Width", description="Width of the shape. Click without dragging to draw a shape of this size",
        default=1.0, min=0.0, soft_max=20.0, subtype="DISTANCE", unit="LENGTH", update=_size_changed,
    )
    size_y: FloatProperty(
        name="Height", description="Height of the shape. Click without dragging to draw a shape of this size",
        default=1.0, min=0.0, soft_max=20.0, subtype="DISTANCE", unit="LENGTH", update=_size_changed,
    )
    sides: IntProperty(
        name="Sides", description="Sides of the polygon", default=3, min=3, max=64, update=_settings_changed,
    )
    star_points: IntProperty(
        name="Points", description="Points of the star", default=5, min=3, max=64, update=_settings_changed,
    )
    inner_radius: FloatProperty(
        name="Inner Radius", description="Inner radius of the star, as a share of the outer radius",
        default=0.5, min=0.05, max=1.0, subtype="FACTOR", update=_settings_changed,
    )
    ellipse_points: IntProperty(
        name="Points", description="Points of the ellipse", default=24, min=3, max=256, update=_settings_changed,
    )
    arc_angle: FloatProperty(
        name="Angle", description="How much of a circle the arc covers",
        default=math.radians(90.0), min=math.radians(5.0), max=math.radians(350.0), subtype="ANGLE",
        update=_settings_changed,
    )
    arc_points: IntProperty(
        name="Points", description="Points of the arc", default=3, min=3, max=256, update=_settings_changed,
    )
    head_size: FloatProperty(
        name="Head", description="Length of the arrow head. It stays the same whatever the arrow's length",
        default=0.25, min=0.001, soft_max=2.0, subtype="DISTANCE", unit="LENGTH", update=_settings_changed,
    )
    bend: FloatProperty(
        name="Bend", description="How much the line or the arrow bends: the height of its middle, as a share of half its length",
        default=0.0, min=-4.0, max=4.0, soft_min=-1.0, soft_max=1.0, update=_settings_changed,
    )
    corner_type: EnumProperty(
        name="Corner Type", description="How the corners are rounded",
        items=CORNER_TYPE_ITEMS, default="SQUIRCLE", update=_settings_changed,
    )
    roundness: FloatProperty(
        name="Roundness", description="How much the corners are rounded: 0 keeps them sharp, 1 rounds them until they touch (a square becomes a circle)",
        default=0.0, min=0.0, max=1.0, subtype="FACTOR", update=_settings_changed,
    )
    corner_points: IntProperty(
        name="Corner Points", description="Points inside each round corner. With 0 the corner is cut with a straight line, like a bevel",
        default=4, min=0, max=MAX_CORNER_POINTS, update=_settings_changed,
    )
    smoothness: FloatProperty(
        name="Smoothness", description="How much the smooth line is simplified into few points with handles",
        default=0.5, min=0.0, max=1.0, subtype="FACTOR",
    )
    gizmo_location: FloatVectorProperty(
        name="Gizmo Location", description="How far the shape gizmo moved the selection since it was selected",
        size=2, default=(0.0, 0.0), subtype="XYZ", unit="LENGTH", update=_gizmo_location_changed,
    )
    gizmo_rotation: FloatProperty(
        name="Gizmo Rotation", description="How much the shape gizmo turned the selection since it was selected",
        default=0.0, subtype="ANGLE", update=_gizmo_rotation_changed,
    )
    gizmo_scale: FloatVectorProperty(
        name="Gizmo Scale", description="How much the shape gizmo scaled the selection along its sides since it was selected",
        size=2, default=(1.0, 1.0), subtype="XYZ", update=_gizmo_scale_changed,
    )
    select_last_shape: BoolProperty(
        name="Select Last Shape",
        description="When you switch to a Select tool, the shape you just drew is selected, with its gizmo",
        default=True,
    )
    show_gizmo: BoolProperty(
        name="Shape Gizmo",
        description="With the Select tool, show a box around the selected strokes to move, scale and rotate them, "
        "with the handles of the shape's own settings (sides, points, roundness, arc, Bezier handles)",
        default=True,
    )


def tool_settings(context):
    return getattr(context.scene, "fbp_gp_shape_tool", None)


# -- shape geometry (2D, in the shape's own frame) ------------------------------


def _bulge_arc(rx, angle, points):
    """Knots of an arc from (-rx, 0) to (rx, 0) covering ``angle``, bulging up."""
    angle = max(math.radians(1.0), min(angle, math.radians(359.0)))
    radius = rx / math.sin(angle / 2.0)
    center_y = -radius * math.cos(angle / 2.0)
    t0 = math.atan2(0.0 - center_y, -rx)
    shape = {"kind": quick.ARC, "center": (0.0, center_y), "rx": radius, "ry": radius, "angle": 0.0, "t0": t0, "sweep": -angle}
    return shape_knots(shape, points)


def bend_height(params):
    """Height of the middle of a bent line or arrow (0: straight)."""
    return float(params.get("bend", 0.0)) * max(params.get("ry", params.get("rx", 0.0)), 0.0)


def _bent_shaft(rx, height):
    """Knots of a line from (-rx, 0) to (rx, 0) through (0, ``height``), and
    its direction at the end.

    A bent line is one Bezier segment shaped like a parabola, so its middle
    is exactly at ``height``."""
    if abs(height) < 1.0e-9:
        return quick._polyline_knots([(-rx, 0.0), (rx, 0.0)], False), (1.0, 0.0)
    lift = height * 4.0 / 3.0
    first = ((-rx - rx / 3.0 * 2.0, -lift), (-rx, 0.0), (-rx / 3.0, lift))
    last = ((rx / 3.0, lift), (rx, 0.0), (rx + rx / 3.0 * 2.0, -lift))
    length = math.hypot(rx, 2.0 * height)
    return [first, last], (rx / length, -2.0 * height / length)


def shape_curve_type(kind, params, stroke, curve_type=None):
    """Curve type of one stroke of a shape: a bent line or arrow shaft is a
    Bezier curve."""
    if kind in (LINE, ARROW) and stroke == 0 and abs(bend_height(params)) >= 1.0e-9:
        return "BEZIER"
    return curve_type or CURVE_TYPE[kind]


def _corner_options(kind, params, curve_type):
    if kind not in CORNER_KINDS or params.get("roundness", 0.0) <= 0.0:
        return None
    return (params.get("corner_type", "SQUIRCLE"), params["roundness"], params.get("corner_points", 4), curve_type)


def _outline(kind, vertices, cyclic, params, curve_type):
    rounding = _corner_options(kind, params, curve_type)
    if rounding is not None:
        knots, types = corner_knots(vertices, cyclic, 1, *rounding)
        return knots, types
    knots = quick._polyline_knots([tuple(v) for v in vertices], cyclic)
    return knots, [(_HANDLE_FREE, _HANDLE_FREE)] * len(knots)


def shape_strokes_2d(kind, params, curve_type=None):
    """Strokes of a shape in its own 2D frame: [(knots, cyclic, types)].

    The frame has the shape's center at the origin and its half sizes
    ``rx`` and ``ry`` along x and y. Lines, arrows and arcs go from
    (-rx, 0) to (rx, 0).
    """
    curve_type = curve_type or CURVE_TYPE[kind]
    rx, ry = max(params.get("rx", 0.0), 1.0e-6), max(params.get("ry", 0.0), 1.0e-6)
    if kind in (LINE, ARROW):
        free = (_HANDLE_FREE, _HANDLE_FREE)
        shaft, direction = _bent_shaft(rx, bend_height(params))
        strokes = [(shaft, False, [free] * 2)]
        if kind == ARROW:
            # The head keeps its own length (never longer than the arrow)
            # and follows the end of the shaft.
            head = min(max(params.get("head", 0.25), 1.0e-4), 2.0 * rx)
            wing = head * math.tan(math.radians(30.0))
            dx, dy = direction
            back = (rx - dx * head, -dy * head)
            tip = quick._polyline_knots(
                [(back[0] - dy * wing, back[1] + dx * wing), (rx, 0.0), (back[0] + dy * wing, back[1] - dx * wing)], False,
            )
            strokes.append((tip, False, [free] * 3))
        return strokes
    if kind == ARC:
        knots, _cyclic, types = _bulge_arc(rx, params.get("angle", math.radians(90.0)), params.get("points", 3))
        return [(knots, False, types)]
    if kind == ELLIPSE:
        shape = {
            "kind": quick.ELLIPSE, "center": (0.0, 0.0), "rx": rx, "ry": ry, "angle": 0.0,
            "ccw": False, "phase": math.pi / 2.0,
        }
        knots, cyclic, types = shape_knots(shape, params.get("points", 24))
        return [(knots, cyclic, types)]
    if kind == RECT:
        vertices = [(-rx, ry), (rx, ry), (rx, -ry), (-rx, -ry)]
    elif kind == POLYGON:
        sides = max(3, int(params.get("sides", 3)))
        vertices = [
            (rx * math.cos(math.pi / 2.0 - 2.0 * math.pi * k / sides), ry * math.sin(math.pi / 2.0 - 2.0 * math.pi * k / sides))
            for k in range(sides)
        ]
    elif kind == STAR:
        points = max(3, int(params.get("sides", 5)))
        inner = max(0.01, params.get("inner", 0.5))
        vertices = []
        for k in range(points * 2):
            angle = math.pi / 2.0 - math.pi * k / points
            scale = 1.0 if k % 2 == 0 else inner
            vertices.append((rx * scale * math.cos(angle), ry * scale * math.sin(angle)))
    elif kind == POLYLINE:
        vertices = [tuple(v) for v in params.get("vertices", ())]
        if len(vertices) < 2:
            return []
        cyclic = bool(params.get("cyclic", False))
        knots, types = _outline(kind, vertices, cyclic, params, curve_type)
        return [(knots, cyclic, types)]
    elif kind == SMOOTH:
        knots = params.get("knots") or []
        if len(knots) < 2:
            return []
        return [(knots, False, [(_HANDLE_ALIGN, _HANDLE_ALIGN)] * len(knots))]
    else:
        return []
    knots, types = _outline(kind, vertices, True, params, curve_type)
    return [(knots, True, types)]


def smooth_knots(points, smoothness):
    """Few Bezier knots with aligned handles along a free hand path."""
    if len(points) < 2:
        return []
    size = max(math.hypot(max(p[0] for p in points) - min(p[0] for p in points), max(p[1] for p in points) - min(p[1] for p in points)), 1.0e-9)
    keep = [0]
    quick._rdp(points, 0, len(points) - 1, size * (0.005 + 0.05 * smoothness), keep)
    keep.append(len(points) - 1)
    vertices = [points[i] for i in sorted(set(keep))]
    knots = []
    count = len(vertices)
    for i, p in enumerate(vertices):
        previous = vertices[i - 1] if i > 0 else p
        following = vertices[i + 1] if i + 1 < count else p
        tangent = (following[0] - previous[0], following[1] - previous[1])
        length = math.hypot(*tangent)
        tangent = (tangent[0] / length, tangent[1] / length) if length > 1.0e-12 else (0.0, 0.0)
        left = math.hypot(p[0] - previous[0], p[1] - previous[1]) / 3.0
        right = math.hypot(following[0] - p[0], following[1] - p[1]) / 3.0
        knots.append((
            (p[0] - tangent[0] * left, p[1] - tangent[1] * left),
            tuple(p),
            (p[0] + tangent[0] * right, p[1] + tangent[1] * right),
        ))
    return knots


# -- placement -----------------------------------------------------------------


def drawing_plane(context, region, rv3d, obj):
    """Origin and orthonormal axes (x right, y up on screen) of the plane new
    strokes are drawn on, in world space."""
    scene = context.scene
    tool = scene.tool_settings
    view_normal = (rv3d.view_rotation @ Vector((0.0, 0.0, 1.0))).normalized()
    placement = str(getattr(tool, "gpencil_stroke_placement_view3d", "ORIGIN"))
    origin = scene.cursor.location.copy() if placement == "CURSOR" else obj.matrix_world.translation.copy()
    lock = str(getattr(getattr(tool, "gpencil_sculpt", None), "lock_axis", "VIEW"))
    normal = {
        "AXIS_X": Vector((1.0, 0.0, 0.0)),
        "AXIS_Y": Vector((0.0, 1.0, 0.0)),
        "AXIS_Z": Vector((0.0, 0.0, 1.0)),
    }.get(lock, view_normal)
    if lock == "CURSOR":
        normal = (scene.cursor.matrix.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
    if abs(normal.dot(view_normal)) < 0.05:
        normal = view_normal
    if normal.dot(view_normal) < 0.0:
        normal = -normal
    right = rv3d.view_rotation @ Vector((1.0, 0.0, 0.0))
    x_axis = right - normal * right.dot(normal)
    if x_axis.length < 1.0e-6:
        up = rv3d.view_rotation @ Vector((0.0, 1.0, 0.0))
        x_axis = normal.cross(up)
    x_axis.normalize()
    y_axis = normal.cross(x_axis).normalized()
    return origin, x_axis, y_axis, normal


def screen_to_plane(region, rv3d, plane, screen):
    """2D point on the drawing plane under a screen point, or None."""
    origin, x_axis, y_axis, normal = plane
    start = view3d_utils.region_2d_to_origin_3d(region, rv3d, screen)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, screen)
    hit = geometry.intersect_line_plane(start, start + direction, origin, normal)
    if hit is None:
        return None
    offset = hit - origin
    return (offset.dot(x_axis), offset.dot(y_axis))


# -- stroke style --------------------------------------------------------------


def stroke_style(context, obj, plane_origin, region, rv3d):
    """Radius, opacity, material, stroke and fill colors of the active brush."""
    paint = context.scene.tool_settings.gpencil_paint
    brush = paint.brush
    style = {
        "radius": 0.01, "opacity": 1.0, "material": max(0, obj.active_material_index), "color": None, "fill": None,
        "mode": "STROKE",
    }
    if brush is None:
        return style
    try:
        if str(brush.use_locked_size) == "SCENE":
            style["radius"] = float(brush.unprojected_size) / 2.0
        else:
            center = view3d_utils.location_3d_to_region_2d(region, rv3d, plane_origin)
            if center is not None:
                a = view3d_utils.region_2d_to_location_3d(region, rv3d, center, plane_origin)
                b = view3d_utils.region_2d_to_location_3d(region, rv3d, center + Vector((1.0, 0.0)), plane_origin)
                style["radius"] = float(brush.size) / 2.0 * (b - a).length
        style["opacity"] = float(brush.strength)
    except FBP_DATA_ERRORS:
        pass
    gp_settings = getattr(brush, "gpencil_settings", None)
    if gp_settings is not None and gp_settings.use_material_pin and gp_settings.material is not None:
        for index, slot in enumerate(obj.material_slots):
            if slot.material == gp_settings.material:
                style["material"] = index
                break
    try:
        from . import gp_vertex_colors as colors

        mode = colors._draw_mode(gp_settings) if gp_settings is not None else "STROKE"
        style["mode"] = mode
        if gp_settings is not None and colors._draw_uses_vertex_color(context, gp_settings):
            _paint, _brush, owner, _settings = colors._draw_brush_context(context)
            brush_color = tuple(owner.color)[:3] + (1.0,) if owner is not None else None
            if mode == "FILL":
                # Stroke Mode Fill: the brush color fills the shape.
                style["fill"] = brush_color
            else:
                style["color"] = brush_color
                state = colors._state(context)
                if state is not None and mode == "BOTH":
                    style["fill"] = tuple(state.fill_color)[:3] + (1.0,)
    except (ImportError, *FBP_DATA_ERRORS):
        pass
    return style


# -- writing strokes -----------------------------------------------------------

_SHAPE_ATTRIBUTES = (
    ("fbp_shape_kind", "INT"), ("fbp_shape_id", "INT"),
    ("fbp_shape_center", "FLOAT_VECTOR"), ("fbp_shape_u", "FLOAT_VECTOR"), ("fbp_shape_v", "FLOAT_VECTOR"),
)
# The shape's own settings, so the gizmo can rebuild it: sides or points,
# inner radius / arc angle / arrow head, roundness (bend for lines and
# arrows), corner type and points.
_PARAM_ATTRIBUTES = (
    ("fbp_shape_count", "INT"), ("fbp_shape_ratio", "FLOAT"), ("fbp_shape_round", "FLOAT"),
    ("fbp_shape_corner", "INT"), ("fbp_shape_check", "FLOAT"),
)
_CORNER_CODES = {item[0]: index for index, item in enumerate(CORNER_TYPE_ITEMS)}
# Kinds the gizmo rebuilds from their settings; the others are moved as points.
PARAMETRIC_KINDS = frozenset({LINE, ARC, ARROW, RECT, ELLIPSE, POLYGON, STAR})


def _ensure_attribute(drawing, name, kind, domain):
    attribute = drawing.attributes.get(name)
    if attribute is None:
        attribute = drawing.attributes.new(name, kind, domain)
    return attribute


def _next_fill_id(drawing):
    attribute = drawing.attributes.get("fill_id")
    if attribute is None or attribute.domain != "CURVE" or not len(attribute.data):
        return 1
    values = [0] * len(attribute.data)
    try:
        attribute.data.foreach_get("value", values)
    except (TypeError, *FBP_DATA_ERRORS):
        values = [int(item.value) for item in attribute.data]
    return max(values) + 1


def _apply_stroke_mode(drawing, index, style, fillable):
    """Blender's Stroke Mode (Stroke, Fill, Both), as the Draw tool writes it:
    a fill id for a filled stroke, and its line hidden with Fill."""
    mode = style.get("mode")
    if mode not in ("STROKE", "FILL", "BOTH"):
        return
    stroke = drawing.strokes[index]
    filled = fillable and mode in ("FILL", "BOTH")
    try:
        if filled:
            if int(stroke.fill_id) == 0:
                stroke.fill_id = _next_fill_id(drawing)
        elif int(stroke.fill_id) != 0:
            stroke.fill_id = 0
        hidden = filled and mode == "FILL"
        if bool(stroke.hide_stroke) != hidden:
            stroke.hide_stroke = hidden
    except (AttributeError, TypeError, *FBP_DATA_ERRORS):
        pass


_CURVE_TYPE_CODES = {"CATMULL_ROM": 0, "POLY": 1, "BEZIER": 2, "NURBS": 3}


def write_stroke(drawing, index, knots, cyclic, types, curve_type, style, fillable=None):
    """Create (``index`` None) or replace the points of a stroke; returns its index.

    ``fillable`` (default: ``cyclic``) says if the stroke may be filled: lines
    and arrows never are, open polylines are, as with the Draw tool."""
    fillable = bool(cyclic) if fillable is None else bool(fillable)
    count = len(knots)
    if index is None:
        drawing.add_strokes([count])
        index = len(drawing.strokes) - 1
        stroke = drawing.strokes[index]
        stroke.material_index = style["material"]
    else:
        first, last = _curve_point_range(drawing, index)
        if last - first != count:
            drawing.resize_strokes(sizes=[count], indices=[index])
    if int(drawing.strokes[index].curve_type) != _CURVE_TYPE_CODES.get(curve_type, 1):
        drawing.set_types(type=curve_type, indices=[index])
    drawing.strokes[index].cyclic = bool(cyclic)
    if curve_type == "BEZIER":
        for name, kind in (
            ("handle_left", "FLOAT_VECTOR"), ("handle_right", "FLOAT_VECTOR"),
            ("handle_type_left", "INT8"), ("handle_type_right", "INT8"),
        ):
            _ensure_attribute(drawing, name, kind, "POINT")
    _ensure_attribute(drawing, "radius", "FLOAT", "POINT")
    _ensure_attribute(drawing, "opacity", "FLOAT", "POINT")
    if style.get("color") is not None:
        _ensure_attribute(drawing, "vertex_color", "FLOAT_COLOR", "POINT")
    if style.get("fill") is not None and fillable:
        _ensure_attribute(drawing, "fill_color", "FLOAT_COLOR", "CURVE")
    attributes = drawing.attributes
    first, _last = _curve_point_range(drawing, index)
    for offset, (left, point, right) in enumerate(knots):
        i = first + offset
        attributes["position"].data[i].vector = point
        attributes["radius"].data[i].value = style["radius"]
        attributes["opacity"].data[i].value = style["opacity"]
        if style.get("color") is not None:
            attributes["vertex_color"].data[i].color = style["color"]
        if curve_type == "BEZIER":
            attributes["handle_left"].data[i].vector = left
            attributes["handle_right"].data[i].vector = right
            attributes["handle_type_left"].data[i].value = types[offset][0]
            attributes["handle_type_right"].data[i].value = types[offset][1]
    if style.get("fill") is not None and fillable:
        attributes["fill_color"].data[index].color = style["fill"]
    _apply_stroke_mode(drawing, index, style, fillable)
    drawing.tag_positions_changed()
    return index


def stroke_checksum(drawing, index):
    """A number that changes when the stroke's points are edited by hand."""
    first, last = _curve_point_range(drawing, index)
    positions = drawing.attributes["position"].data
    total = float(last - first) * 0.001
    for i in range(first, last):
        x, y, z = positions[i].vector
        total += x + 1.618 * y + 2.718 * z + 0.01 * (i - first) * (x - y)
    return total


def _param_values(kind, params):
    if kind in (POLYGON, STAR):
        count = int(params.get("sides", 3 if kind == POLYGON else 5))
    else:
        count = int(params.get("points", 0))
    ratio = {STAR: "inner", ARC: "angle", ARROW: "head"}.get(kind)
    ratio = float(params.get(ratio, 0.0)) if ratio else 0.0
    corner = _CORNER_CODES.get(params.get("corner_type", "SQUIRCLE"), 0) * 1000 + int(params.get("corner_points", 4))
    # Lines and arrows have no corners: their bend takes the roundness slot.
    rounding = params.get("bend", 0.0) if kind in (LINE, ARROW) else params.get("roundness", 0.0)
    return count, ratio, float(rounding), corner


def tag_shape(drawing, index, kind, shape_id, center, u, v, params=None):
    """Keep the shape's kind, frame (layer space) and settings on its stroke."""
    values = (KIND_CODES[kind], shape_id, tuple(center), tuple(u), tuple(v))
    for (name, kind_name), value in zip(_SHAPE_ATTRIBUTES, values):
        attribute = _ensure_attribute(drawing, name, kind_name, "CURVE")
        if kind_name == "INT":
            attribute.data[index].value = value
        else:
            attribute.data[index].vector = value
    if params is None:
        return
    values = _param_values(kind, params) + (stroke_checksum(drawing, index),)
    for (name, kind_name), value in zip(_PARAM_ATTRIBUTES, values):
        _ensure_attribute(drawing, name, kind_name, "CURVE").data[index].value = value


def read_shape(drawing, index):
    """Kind, frame (layer space) and settings of a shape stroke, or None.

    ``params["edited"]`` is True when its points no longer match its settings
    (edited by hand), so it can only be moved as points.
    """
    attributes = drawing.attributes
    kind_attribute = attributes.get("fbp_shape_kind")
    if kind_attribute is None or kind_attribute.domain != "CURVE":
        return None
    code = int(kind_attribute.data[index].value)
    if not 1 <= code <= len(KINDS):
        return None
    kind = KINDS[code - 1]
    try:
        shape_id = int(attributes["fbp_shape_id"].data[index].value)
        center = Vector(attributes["fbp_shape_center"].data[index].vector)
        u = Vector(attributes["fbp_shape_u"].data[index].vector)
        v = Vector(attributes["fbp_shape_v"].data[index].vector)
    except (KeyError, *FBP_DATA_ERRORS):
        return None
    params = {}
    edited = kind not in PARAMETRIC_KINDS
    values = []
    for name, _kind_name in _PARAM_ATTRIBUTES:
        attribute = attributes.get(name)
        if attribute is None or attribute.domain != "CURVE":
            edited = True
            values = []
            break
        values.append(attribute.data[index].value)
    if values:
        count, ratio, roundness, corner, check = values
        if kind in (POLYGON, STAR):
            params["sides"] = max(3, int(count))
        elif kind in (ELLIPSE, ARC):
            params["points"] = max(3, int(count))
        if kind == STAR:
            params["inner"] = ratio
        elif kind == ARC:
            params["angle"] = ratio
        elif kind == ARROW:
            params["head"] = ratio
        if kind in (LINE, ARROW):
            params["bend"], roundness = roundness, 0.0
        params["roundness"] = roundness
        corner = int(corner)
        params["corner_type"] = CORNER_TYPE_ITEMS[max(0, min(len(CORNER_TYPE_ITEMS) - 1, corner // 1000))][0]
        params["corner_points"] = corner % 1000
        now = stroke_checksum(drawing, index)
        if abs(now - check) > 1.0e-4 * max(1.0, abs(now)):
            edited = True
    params["edited"] = edited
    return {"kind": kind, "id": shape_id, "center": center, "u": u, "v": v, "params": params}


def find_shape_strokes(drawing, shape_id):
    attribute = drawing.attributes.get("fbp_shape_id")
    if attribute is None or attribute.domain != "CURVE":
        return []
    return [i for i in range(len(drawing.strokes)) if attribute.data[i].value == shape_id]


def _next_shape_id(drawing):
    attribute = drawing.attributes.get("fbp_shape_id")
    if attribute is None:
        return 1
    return max((attribute.data[i].value for i in range(len(drawing.strokes))), default=0) + 1


class ShapeFrame:
    """The shape's frame: 2D shape coordinates to layer space."""

    def __init__(self, center, x_axis, y_axis, to_layer):
        self.center, self.x_axis, self.y_axis, self.to_layer = center, x_axis, y_axis, to_layer

    def world(self, point):
        return self.center + self.x_axis * point[0] + self.y_axis * point[1]

    def layer(self, point):
        return self.to_layer @ self.world(point)


def place_shape(drawing, kind, params, frame, style, indices=None, shape_id=None, curve_type=None):
    """Write the strokes of a shape; returns their indices."""
    curve_type = curve_type or CURVE_TYPE[kind]
    strokes = shape_strokes_2d(kind, params, curve_type)
    indices = list(indices or [])
    if len(indices) > len(strokes):
        drawing.remove_strokes(indices=indices[len(strokes):])
        indices = indices[:len(strokes)]
    result = []
    rx, ry = max(params.get("rx", 0.0), 1.0e-6), max(params.get("ry", 0.0), 1.0e-6)
    center = frame.to_layer @ frame.center
    u = frame.to_layer.to_3x3() @ (frame.x_axis * rx)
    v = frame.to_layer.to_3x3() @ (frame.y_axis * ry)
    for n, (knots, cyclic, types) in enumerate(strokes):
        located = [tuple(frame.layer(p) for p in triple) for triple in knots]
        index = indices[n] if n < len(indices) else None
        stroke_type = shape_curve_type(kind, params, n, curve_type)
        index = write_stroke(drawing, index, located, cyclic, types, stroke_type, style, cyclic or kind in OPEN_FILL_KINDS)
        if shape_id is not None:
            tag_shape(drawing, index, kind, shape_id, center, u, v, params)
        result.append(index)
    return result


def rebuild_last_shape(context):
    """Rebuild the shape just drawn with the current Tool Header settings."""
    if not _LAST:
        return
    settings = tool_settings(context)
    obj = bpy.data.objects.get(_LAST.get("object", ""))
    if settings is None or obj is None or obj.type != "GREASEPENCIL":
        return
    layer = obj.data.layers.get(_LAST.get("layer", ""))
    frame = layer.current_frame() if layer is not None else None
    drawing = frame.drawing if frame is not None else None
    if drawing is None or int(drawing.as_pointer()) != _LAST.get("drawing"):
        _LAST.clear()
        return
    indices = find_shape_strokes(drawing, _LAST["id"])
    if not indices:
        _LAST.clear()
        return
    kind = _LAST["kind"]
    try:
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    except FBP_DATA_ERRORS:
        tool = None
    # Only the tool that drew the shape changes it.
    if tool is None or tool.idname != TOOL_IDS.get(kind):
        return
    # Where the shape is now: it may have been moved, turned or scaled
    # since it was drawn. A shape changed by hand is left alone.
    shape = read_shape(drawing, indices[0])
    if shape is None or shape["params"].get("edited"):
        _LAST.pop("use_size", None)
        return
    to_world = _layer_to_world(obj, layer)
    linear = to_world.to_3x3()
    u, v = linear @ shape["u"], linear @ shape["v"]
    if u.length < 1.0e-12 or v.length < 1.0e-12:
        return
    shape_frame = ShapeFrame(to_world @ shape["center"], u.normalized(), v.normalized(), to_world.inverted_safe())
    params = dict(_LAST["params"])
    params.update(settings_params(settings, kind))
    params["rx"], params["ry"] = u.length, v.length
    if _LAST.pop("use_size", False):
        if kind in BOX_KINDS:
            params["rx"], params["ry"] = settings.size_x / 2.0, settings.size_y / 2.0
        elif kind in (LINE, ARROW, ARC):
            params["rx"] = params["ry"] = settings.size_x / 2.0
    _LAST["params"] = params
    _LAST["frame"] = shape_frame
    place_shape(drawing, kind, params, shape_frame, _LAST["style"], indices, _LAST["id"])
    for area in context.screen.areas if context.screen else ():
        if area.type == "VIEW_3D":
            area.tag_redraw()


def settings_params(settings, kind):
    params = {
        "corner_type": settings.corner_type,
        "roundness": settings.roundness,
        "corner_points": settings.corner_points,
    }
    if kind == POLYGON:
        params["sides"] = settings.sides
    elif kind == STAR:
        params["sides"] = settings.star_points
        params["inner"] = settings.inner_radius
    elif kind == ELLIPSE:
        params["points"] = settings.ellipse_points
    elif kind == ARC:
        params["angle"] = settings.arc_angle
        params["points"] = settings.arc_points
    elif kind == ARROW:
        params["head"] = settings.head_size
    if kind in (LINE, ARROW):
        params["bend"] = settings.bend
    return params


# -- drawing operator ----------------------------------------------------------


class FBP_OT_GPShapeDraw(Operator):
    """Draw a shape with the active brush: drag (Polyline: click each point, double-click or Enter to finish)"""

    bl_idname = "fbp.gp_shape_draw"
    bl_label = "Draw Shape"
    bl_options = {"REGISTER", "UNDO", "BLOCKING"}

    kind: EnumProperty(name="Shape", items=KIND_ITEMS, default=RECT, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (
            obj is not None and obj.type == "GREASEPENCIL" and str(context.mode) == "PAINT_GREASE_PENCIL"
            and context.area is not None and context.area.type == "VIEW_3D"
        )

    def _target_drawing(self, context):
        obj = context.active_object
        layer = obj.data.layers.active
        if layer is None or layer.lock or layer.hide:
            return None, None
        frame = layer.current_frame()
        scene_frame = context.scene.frame_current
        if frame is None or (context.scene.tool_settings.use_keyframe_insert_auto and frame.frame_number != scene_frame):
            frame = layer.frames.new(scene_frame)
        return layer, frame.drawing

    def invoke(self, context, event):
        obj = context.active_object
        self._region, self._rv3d = context.region, context.region_data
        if self._rv3d is None:
            return {"CANCELLED"}
        layer, drawing = self._target_drawing(context)
        if drawing is None:
            self.report({"WARNING"}, "The active layer is locked or hidden")
            return {"CANCELLED"}
        self._obj_name, self._layer_name = obj.name, layer.name
        self._drawing = drawing
        origin, x_axis, y_axis, normal = drawing_plane(context, self._region, self._rv3d, obj)
        self._plane = (origin, x_axis, y_axis, normal)
        self._to_layer = _layer_to_world(obj, layer).inverted_safe()
        self._style = stroke_style(context, obj, origin, self._region, self._rv3d)
        self._settings = tool_settings(context)
        mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        start = screen_to_plane(self._region, self._rv3d, self._plane, mouse)
        if start is None:
            return {"CANCELLED"}
        self._start_screen = mouse
        self._start = start
        self._cursor = mouse
        self._last_mouse = mouse
        self._current = start
        self._indices = []
        self._vertices = [start] if self.kind == POLYLINE else []
        self._path = [start]
        self._moved = False
        self._params = settings_params(self._settings, self.kind) if self._settings else {}
        self._shape_id = _next_shape_id(drawing)
        self._snap = quick.quick_shape_settings(context)[2]
        self._update(event)
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {"RUNNING_MODAL"}

    # Shape from the gesture: center, axes and half sizes in the plane.
    def _frame_and_params(self, event):
        origin, x_axis, y_axis, _normal = self._plane
        start, end = self._start, self._current
        params = dict(self._params)
        kind = self.kind
        ctrl = event.ctrl or event.oskey
        if kind in (LINE, ARROW, ARC):
            if ctrl:
                end = quick.snap_screen_angle(start, end, self._snap)
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = math.hypot(dx, dy)
            if length < 1.0e-9:
                dx, dy, length = 1.0, 0.0, 1.0e-6
            params["rx"] = length / 2.0
            params["ry"] = length / 2.0
            ux, uy = dx / length, dy / length
            if kind == ARC and event.alt:
                ux, uy = -ux, -uy
                start, end = end, start
            middle = ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
            frame_x = x_axis * ux + y_axis * uy
            frame_y = x_axis * -uy + y_axis * ux
            center = origin + x_axis * middle[0] + y_axis * middle[1]
            return ShapeFrame(center, frame_x, frame_y, self._to_layer), params
        if kind in BOX_KINDS:
            dx, dy = end[0] - start[0], end[1] - start[1]
            if ctrl:
                size = max(abs(dx), abs(dy))
                dx, dy = math.copysign(size, dx or 1.0), math.copysign(size, dy or 1.0)
            if event.alt:
                middle = start
                params["rx"], params["ry"] = abs(dx), abs(dy)
            else:
                middle = (start[0] + dx / 2.0, start[1] + dy / 2.0)
                params["rx"], params["ry"] = abs(dx) / 2.0, abs(dy) / 2.0
            center = origin + x_axis * middle[0] + y_axis * middle[1]
            return ShapeFrame(center, x_axis.copy(), y_axis.copy(), self._to_layer), params
        # Polyline and smooth line: points in the plane's own frame.
        frame = ShapeFrame(origin.copy(), x_axis.copy(), y_axis.copy(), self._to_layer)
        if kind == POLYLINE:
            vertices = list(self._vertices)
            following = end
            if ctrl and vertices:
                following = quick.snap_screen_angle(vertices[-1], following, self._snap)
            if not vertices or math.hypot(following[0] - vertices[-1][0], following[1] - vertices[-1][1]) > 1.0e-9:
                vertices.append(following)
            params["vertices"] = vertices
        else:
            params["knots"] = smooth_knots(self._path, self._settings.smoothness if self._settings else 0.5)
        return frame, params

    def _update(self, event):
        frame, params = self._frame_and_params(event)
        self._frame, self._shape_params = frame, params
        try:
            if self.kind in (POLYLINE, SMOOTH) and len(params.get("vertices") or params.get("knots") or ()) < 2:
                if self._indices:
                    self._drawing.remove_strokes(indices=self._indices)
                    self._indices = []
                return
            self._indices = place_shape(
                self._drawing, self.kind, params, frame, self._style, self._indices, self._shape_id,
            )
        except FBP_DATA_ERRORS as exc:
            fbp_warn_once("gp_shape_tools.update", "Could not draw the shape", exc)
        if bpy.context.area is not None:
            bpy.context.area.tag_redraw()

    def _header(self, context):
        tip = bpy.app.translations.pgettext_iface
        if self.kind == POLYLINE:
            text = tip("Click: add point, double-click or Enter: finish, Backspace: remove point, Ctrl: snap, Esc: cancel")
        else:
            text = tip("Wheel: sides/points, Shift: precise, Ctrl: snap, Alt: from center")
        context.area.header_text_set(text)

    def _wheel(self, up):
        settings = self._settings
        if settings is None:
            return
        step = 1 if up else -1
        _UPDATING["active"] = True
        try:
            if self.kind == POLYGON:
                settings.sides = max(3, settings.sides + step)
            elif self.kind == STAR:
                settings.star_points = max(3, settings.star_points + step)
            elif self.kind == ELLIPSE:
                settings.ellipse_points = max(3, settings.ellipse_points + step)
            elif self.kind == ARC:
                settings.arc_points = max(3, settings.arc_points + step)
            elif self.kind in (RECT, POLYLINE) and settings.corner_type == "ROUND":
                settings.corner_points = max(0, min(MAX_CORNER_POINTS, settings.corner_points + step))
        finally:
            _UPDATING["active"] = False
        self._params = settings_params(settings, self.kind)

    def _finish(self, context):
        context.area.header_text_set(None)
        if not self._indices:
            return {"CANCELLED"}
        settings = self._settings
        params = self._shape_params
        if settings is not None:
            _UPDATING["active"] = True
            try:
                if self.kind in BOX_KINDS:
                    settings.size_x, settings.size_y = params["rx"] * 2.0, params["ry"] * 2.0
                elif self.kind in (LINE, ARROW, ARC):
                    settings.size_x = params["rx"] * 2.0
            finally:
                _UPDATING["active"] = False
        _LAST.clear()
        _LAST.update(
            object=self._obj_name, layer=self._layer_name, drawing=int(self._drawing.as_pointer()),
            id=self._shape_id, kind=self.kind, params=dict(params), frame=self._frame, style=self._style,
        )
        try:
            if context.scene.tool_settings.use_gpencil_draw_onback:
                count = len(self._drawing.strokes)
                order = [i for i in range(count) if i not in self._indices]
                order = list(self._indices) + order
                new_indices = [0] * count
                for position, old in enumerate(order):
                    new_indices[old] = position
                self._drawing.reorder_strokes(new_indices=new_indices)
        except FBP_DATA_ERRORS:
            pass
        return {"FINISHED"}

    def _cancel(self, context):
        context.area.header_text_set(None)
        if self._indices:
            try:
                self._drawing.remove_strokes(indices=self._indices)
            except FBP_DATA_ERRORS:
                pass
        context.area.tag_redraw()
        return {"CANCELLED"}

    def _move(self, event):
        mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        factor = _PRECISION if event.shift else 1.0
        self._cursor = (
            self._cursor[0] + (mouse[0] - self._last_mouse[0]) * factor,
            self._cursor[1] + (mouse[1] - self._last_mouse[1]) * factor,
        )
        self._last_mouse = mouse
        point = screen_to_plane(self._region, self._rv3d, self._plane, self._cursor)
        if point is not None:
            self._current = point
            if self.kind == SMOOTH:
                self._path.append(point)
        if math.hypot(self._cursor[0] - self._start_screen[0], self._cursor[1] - self._start_screen[1]) > _CLICK_PX:
            self._moved = True

    def modal(self, context, event):
        kind = self.kind
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            self._move(event)
            self._update(event)
            return {"RUNNING_MODAL"}
        if event.type in {"LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_CTRL", "RIGHT_CTRL", "LEFT_ALT", "RIGHT_ALT", "OSKEY"}:
            self._update(event)
            return {"RUNNING_MODAL"}
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"} and event.value == "PRESS":
            self._wheel(event.type == "WHEELUPMOUSE")
            self._update(event)
            return {"RUNNING_MODAL"}
        if event.type == "ESC" and event.value == "PRESS":
            return self._cancel(context)
        if kind == POLYLINE:
            if event.type == "LEFTMOUSE" and event.value == "DOUBLE_CLICK":
                return self._finish(context)
            if event.type == "LEFTMOUSE" and event.value == "PRESS":
                point = self._shape_params.get("vertices", [self._current])[-1]
                if len(self._vertices) >= 3 and math.hypot(point[0] - self._vertices[0][0], point[1] - self._vertices[0][1]) < self._close_distance():
                    self._params["cyclic"] = True
                    self._update(event)
                    return self._finish(context)
                self._vertices.append(point)
                self._update(event)
                return {"RUNNING_MODAL"}
            if event.type == "BACK_SPACE" and event.value == "PRESS" and len(self._vertices) > 1:
                self._vertices.pop()
                self._update(event)
                return {"RUNNING_MODAL"}
            if event.type in {"RET", "NUMPAD_ENTER", "SPACE", "RIGHTMOUSE"} and event.value == "PRESS":
                # The rubber band to the cursor is not a point.
                self._shape_params["vertices"] = list(self._vertices)
                self._params["vertices"] = list(self._vertices)
                self._current = self._vertices[-1]
                self._update(event)
                return self._finish(context)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            if not self._moved and kind != SMOOTH and self._settings is not None:
                self._place_at_click(event)
            return self._finish(context)
        if event.type == "RIGHTMOUSE" and event.value == "PRESS":
            return self._cancel(context)
        return {"RUNNING_MODAL"}

    def _close_distance(self):
        a = screen_to_plane(self._region, self._rv3d, self._plane, self._last_mouse)
        b = screen_to_plane(self._region, self._rv3d, self._plane, (self._last_mouse[0] + 12.0, self._last_mouse[1]))
        if a is None or b is None:
            return 0.0
        return math.hypot(b[0] - a[0], b[1] - a[1])

    def _place_at_click(self, event):
        """A click without dragging: a shape of the Tool Header's size."""
        settings = self._settings
        if self.kind in BOX_KINDS:
            self._current = (self._start[0] + settings.size_x, self._start[1] - settings.size_y)
        else:
            self._current = (self._start[0] + max(settings.size_x, 1.0e-3), self._start[1])
        self._update(event)


# -- tools ---------------------------------------------------------------------


def _draw_brush_settings(context, layout):
    """Brush, its colors, Size, Strength and Stroke Mode, as the Draw tool
    shows them in the Tool Header."""
    paint = context.tool_settings.gpencil_paint
    brush = paint.brush
    if brush is None:
        return
    try:
        from bl_ui.properties_paint_common import (
            BrushAssetShelf,
            brush_basic__draw_color_selector,
            brush_basic_grease_pencil_paint_settings,
        )

        BrushAssetShelf.draw_popup_selector(layout.row(align=True), context, brush)
        brush_basic__draw_color_selector(context, layout, brush, brush.gpencil_settings)
        if brush.gpencil_brush_type == "DRAW":
            # Size and Strength apart, with their pressure buttons, then
            # the Stroke Mode (Stroke, Fill, Both).
            brush_basic_grease_pencil_paint_settings(layout, context, brush, None, compact=True)
            return
    except (ImportError, AttributeError, TypeError, *FBP_DATA_ERRORS):
        pass
    size = "unprojected_size" if str(getattr(brush, "use_locked_size", "VIEW")) == "SCENE" else "size"
    layout.row(align=True).prop(brush, size, text="Size", slider=True)
    layout.row(align=True).prop(brush, "strength", text="Strength", slider=True)
    gp_settings = getattr(brush, "gpencil_settings", None)
    if gp_settings is not None and hasattr(gp_settings, "stroke_type"):
        draw_stroke_mode(layout, gp_settings)


def draw_stroke_mode(layout, gp_settings):
    row = layout.row(align=True)
    row.prop_enum(gp_settings, "stroke_type", "STROKE", text="", icon="GP_DRAW_STROKE")
    row.prop_enum(gp_settings, "stroke_type", "FILL", text="", icon="GP_DRAW_FILL")
    row.prop_enum(gp_settings, "stroke_type", "BOTH", text="", icon="GP_DRAW_BOTH")


# The Draw tool's popovers, in its order.
BRUSH_POPOVERS = (
    "VIEW3D_PT_tools_grease_pencil_v3_brush_advanced",
    "VIEW3D_PT_tools_grease_pencil_v3_brush_stroke",
    "VIEW3D_PT_tools_grease_pencil_paint_appearance",
)


def draw_brush_popovers(context, layout):
    """Advanced, Stroke and Cursor, as with the Draw tool."""
    brush = context.tool_settings.gpencil_paint.brush
    if brush is None:
        return
    for name in BRUSH_POPOVERS:
        panel = getattr(bpy.types, name, None)
        if panel is None:
            continue
        try:
            if hasattr(panel, "poll") and not panel.poll(context):
                continue
            layout.popover(name)
        except (AttributeError, RuntimeError, TypeError, *FBP_DATA_ERRORS):
            continue


def draw_tool_settings(context, layout, kind):
    """Tool Header: brush, colors, Size, Strength, Stroke Mode, the Draw
    tool's Advanced, Stroke and Cursor popovers, then the shape's own
    settings."""
    _draw_brush_settings(context, layout)
    draw_brush_popovers(context, layout)
    settings = tool_settings(context)
    if settings is None:
        return
    layout.separator()
    row = layout.row(align=True)
    if kind in BOX_KINDS:
        row.prop(settings, "size_x", text="X")
        row.prop(settings, "size_y", text="Y")
    elif kind in (LINE, ARROW, ARC):
        row.prop(settings, "size_x", text="Length")
    row = layout.row(align=True)
    if kind == POLYGON:
        row.prop(settings, "sides")
    elif kind == STAR:
        row.prop(settings, "star_points")
        row.prop(settings, "inner_radius", text="Inner", slider=True)
    elif kind == ELLIPSE:
        row.prop(settings, "ellipse_points")
    elif kind == ARC:
        row.prop(settings, "arc_angle", text="")
        row.prop(settings, "arc_points")
    elif kind == ARROW:
        row.prop(settings, "head_size")
    if kind in (LINE, ARROW):
        row.prop(settings, "bend", slider=True)
    elif kind == SMOOTH:
        row.prop(settings, "smoothness", slider=True)
    if kind in CORNER_KINDS:
        row = layout.row(align=True)
        sub = row.row(align=True)
        sub.ui_units_x = 4.5
        sub.prop(settings, "corner_type", text="")
        row.prop(settings, "roundness", slider=True)
        if settings.corner_type == "ROUND":
            row.prop(settings, "corner_points", text="")


# -- pen -------------------------------------------------------------------------
#
# Blender's own Pen (the Edit Mode tool) also works in Draw Mode. The Pen tool
# runs it, then gives the strokes it starts the brush's style: material,
# radius, strength, color and the Stroke Mode. The points it adds later copy
# the point they grow from.

_PEN = {}
_PEN_OPTIONS = ("extrude_point", "move_segment", "select_point", "move_point", "insert_point", "delete_point", "cycle_handle_type")
_SELECTION_ATTRIBUTES = (".selection", ".selection_handle_left", ".selection_handle_right")


def _pen_drawing(context):
    obj = context.active_object
    if obj is None or obj.type != "GREASEPENCIL":
        return None
    layer = obj.data.layers.active
    frame = layer.current_frame() if layer is not None else None
    return frame.drawing if frame is not None else None


def _pen_deselect(drawing):
    attributes = drawing.attributes
    for name in _SELECTION_ATTRIBUTES:
        attribute = attributes.get(name)
        if attribute is None:
            continue
        for item in attribute.data:
            item.value = False


def _pen_selected_stroke(drawing):
    """The stroke whose points or handles are selected, if only one is
    (-1: none is)."""
    found = [drawing.attributes.get(name) for name in _SELECTION_ATTRIBUTES]
    found = [attribute for attribute in found if attribute is not None]
    if not found:
        return None
    selected = set()
    for attribute in found:
        if attribute.domain == "CURVE":
            selected.update(i for i in range(len(drawing.strokes)) if attribute.data[i].value)
            continue
        for i in range(len(drawing.strokes)):
            first, last = _curve_point_range(drawing, i)
            if any(attribute.data[k].value for k in range(first, last)):
                selected.add(i)
    if not selected:
        return -1
    return next(iter(selected)) if len(selected) == 1 else None


def _pen_style_stroke(drawing, index, style):
    stroke = drawing.strokes[index]
    stroke.material_index = style["material"]
    _ensure_attribute(drawing, "opacity", "FLOAT", "POINT")
    if style.get("color") is not None:
        _ensure_attribute(drawing, "vertex_color", "FLOAT_COLOR", "POINT")
    if style.get("fill") is not None:
        _ensure_attribute(drawing, "fill_color", "FLOAT_COLOR", "CURVE")
    attributes = drawing.attributes
    first, last = _curve_point_range(drawing, index)
    for i in range(first, last):
        attributes["opacity"].data[i].value = style["opacity"]
        if style.get("color") is not None:
            attributes["vertex_color"].data[i].color = style["color"]
    if style.get("fill") is not None:
        attributes["fill_color"].data[index].color = style["fill"]
    _apply_stroke_mode(drawing, index, style, True)
    drawing.tag_positions_changed()


class FBP_OT_GPPen(Operator):
    bl_idname = "fbp.gp_pen"
    bl_label = "Pen"
    bl_description = "Blender's Pen in Draw Mode, with the brush's style"
    bl_options = {"INTERNAL"}

    extrude_point: BoolProperty(name="Extrude Point", default=False, options={"SKIP_SAVE"})
    extrude_handle: EnumProperty(
        name="Extrude Handle", items=(("AUTO", "Auto", ""), ("VECTOR", "Vector", "")), default="VECTOR",
        options={"SKIP_SAVE"},
    )
    move_segment: BoolProperty(name="Move Segment", default=False, options={"SKIP_SAVE"})
    select_point: BoolProperty(name="Select Point", default=False, options={"SKIP_SAVE"})
    move_point: BoolProperty(name="Move Point", default=False, options={"SKIP_SAVE"})
    insert_point: BoolProperty(name="Insert Point", default=False, options={"SKIP_SAVE"})
    delete_point: BoolProperty(name="Delete Point", default=False, options={"SKIP_SAVE"})
    cycle_handle_type: BoolProperty(name="Cycle Handle Type", default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (
            context.mode == "PAINT_GREASE_PENCIL" and obj is not None and obj.type == "GREASEPENCIL"
            and context.region_data is not None
        )

    def invoke(self, context, event):
        obj = context.active_object
        layer = obj.data.layers.active
        if layer is None or layer.lock or layer.hide:
            self.report({"WARNING"}, "The active layer is locked or hidden")
            return {"CANCELLED"}
        drawing = _pen_drawing(context)
        if drawing is not None:
            # A new click goes on the line the Pen drew last; any other
            # selection (left by another tool) would be extruded instead.
            try:
                selected = _pen_selected_stroke(drawing)
                last = _PEN.get("last")
                still = (
                    last is not None and selected == last[1] and last[0] == int(drawing.as_pointer())
                    and selected < len(drawing.strokes) and len(drawing.strokes[selected].points) == last[2]
                )
                if selected != -1 and not still:
                    _pen_deselect(drawing)
                self._before = len(drawing.strokes)
            except FBP_DATA_ERRORS:
                self._before = None
        else:
            self._before = 0
        origin = drawing_plane(context, context.region, context.region_data, obj)[0]
        self._style = stroke_style(context, obj, origin, context.region, context.region_data)
        options = {name: getattr(self, name) for name in _PEN_OPTIONS}
        try:
            result = bpy.ops.grease_pencil.pen(
                "INVOKE_DEFAULT", extrude_handle=self.extrude_handle, size=self._style["radius"] * 2.0, **options,
            )
        except RuntimeError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
        if "RUNNING_MODAL" not in result:
            self._finish(context)
            return {"FINISHED"}
        self._done = False
        self._styled = None
        self._timer = context.window_manager.event_timer_add(0.05, window=context.window)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        # The Pen gets every event; it ends when the button is let go.
        if event.type == "TIMER":
            if self._done:
                context.window_manager.event_timer_remove(self._timer)
                self._finish(context)
                return {"FINISHED"}
            return {"PASS_THROUGH"}
        if event.value == "RELEASE" and event.type in {"LEFTMOUSE", "RIGHTMOUSE"} or event.type in {"ESC", "RIGHTMOUSE"}:
            if not self._done and event.value == "RELEASE":
                # Style the new line now: this handler sees the release before
                # the Pen, which finishes on it and records its Undo step.
                # Styled later, the line would take a second step and the
                # first Ctrl+Z would show it with Blender's default style.
                self._styled = self._style_new(context)
            self._done = True
        return {"PASS_THROUGH"}

    def _style_new(self, context):
        """Style the strokes the Pen added; returns how many strokes there are."""
        drawing = _pen_drawing(context)
        if drawing is None or self._before is None:
            return None
        try:
            count = len(drawing.strokes)
            for index in range(self._before, count):
                _pen_style_stroke(drawing, index, self._style)
        except FBP_DATA_ERRORS as exc:
            fbp_warn_once("gp_shape_tools.pen_style", "Could not style the Pen stroke", exc)
            return None
        return count

    def _finish(self, context):
        drawing = _pen_drawing(context)
        if drawing is None:
            return
        try:
            styled = False
            if self._before is not None:
                for index in range(self._before, len(drawing.strokes)):
                    _pen_style_stroke(drawing, index, self._style)
                    styled = True
            selected = _pen_selected_stroke(drawing)
            if selected is not None and selected >= 0:
                _PEN["last"] = (int(drawing.as_pointer()), selected, len(drawing.strokes[selected].points))
            else:
                _PEN.pop("last", None)
        except FBP_DATA_ERRORS as exc:
            fbp_warn_once("gp_shape_tools.pen_style", "Could not style the Pen stroke", exc)
            return
        # Strokes styled before the Pen's own Undo step need no step of their
        # own; one is pushed only for strokes styled after it (the Pen ended
        # at once, or added a line after the release).
        already = getattr(self, "_styled", None)
        if styled and (already is None or len(drawing.strokes) > already):
            try:
                bpy.ops.ed.undo_push(message="Pen")
            except RuntimeError:
                pass
        for area in context.screen.areas if context.screen else ():
            if area.type == "VIEW_3D":
                area.tag_redraw()


class FBP_OT_GPPenEnd(Operator):
    bl_idname = "fbp.gp_pen_end"
    bl_label = "End Pen Line"
    bl_description = "End the Pen's line: the next click starts a new one"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return context.mode == "PAINT_GREASE_PENCIL"

    def execute(self, context):
        _PEN.pop("last", None)
        drawing = _pen_drawing(context)
        if drawing is not None:
            try:
                _pen_deselect(drawing)
            except FBP_DATA_ERRORS:
                pass
        return {"FINISHED"}


# While the Pen draws, its line's first and last points show, with their
# handles (Draw mode shows no points of its own).
_PEN_OVERLAY = {"handle": None}
_PEN_POINT_COLOR = (1.0, 1.0, 1.0, 1.0)
_PEN_HANDLE_COLOR = (0.85, 0.55, 0.1, 1.0)
_PEN_BORDER_COLOR = (0.1, 0.1, 0.1, 1.0)


def _pen_overlay_points(context):
    """Screen positions of the Pen line's ends: [(point, left handle,
    right handle)], or []."""
    if context.mode != "PAINT_GREASE_PENCIL":
        return []
    try:
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    except FBP_DATA_ERRORS:
        return []
    if tool is None or tool.idname != FBP_TOOL_GPPen.bl_idname:
        return []
    obj = context.active_object
    drawing = _pen_drawing(context)
    region, rv3d = context.region, context.region_data
    if drawing is None or region is None or rv3d is None:
        return []
    index = _pen_selected_stroke(drawing)
    last = _PEN.get("last")
    if index is None or index < 0:
        if last is None or last[0] != int(drawing.as_pointer()) or last[1] >= len(drawing.strokes):
            return []
        index = last[1]
    to_world = _layer_to_world(obj, obj.data.layers.active)
    attributes = drawing.attributes
    left_handles, right_handles = attributes.get("handle_left"), attributes.get("handle_right")
    first, end = _curve_point_range(drawing, index)
    if end <= first:
        return []
    bezier = int(drawing.strokes[index].curve_type) == 2 and left_handles is not None and right_handles is not None

    def screen(layer_point):
        result = view3d_utils.location_3d_to_region_2d(region, rv3d, to_world @ Vector(layer_point))
        return Vector(result) if result is not None else None

    result = []
    for i in sorted({first, end - 1}):
        point = screen(attributes["position"].data[i].vector)
        if point is None:
            continue
        left = screen(left_handles.data[i].vector) if bezier else None
        right = screen(right_handles.data[i].vector) if bezier else None
        result.append((point, left, right))
    return result


def _draw_pen_overlay():
    context = bpy.context
    try:
        ends = _pen_overlay_points(context)
    except (KeyError, IndexError, *FBP_DATA_ERRORS):
        return
    if not ends:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")
    lines, handles, squares = [], [], []
    for point, left, right in ends:
        for handle in (left, right):
            if handle is not None and (handle - point).length > 0.5:
                lines += [point, handle]
                handles.append(handle)
        squares.append(point)

    def draw(kind, coords, color, size):
        if not coords:
            return
        gpu.state.point_size_set(size)
        batch = batch_for_shader(shader, kind, {"pos": [tuple(c) for c in coords]})
        shader.bind()
        shader.uniform_float("color", color)
        batch.draw(shader)

    gpu.state.line_width_set(1.5)
    draw("LINES", lines, _PEN_HANDLE_COLOR, 1.0)
    draw("POINTS", handles, _PEN_BORDER_COLOR, 8.0)
    draw("POINTS", handles, _PEN_HANDLE_COLOR, 6.0)
    draw("POINTS", squares, _PEN_BORDER_COLOR, 10.0)
    draw("POINTS", squares, _PEN_POINT_COLOR, 7.0)
    gpu.state.line_width_set(1.0)
    gpu.state.point_size_set(1.0)
    gpu.state.blend_set("NONE")


def _pen_draw_settings(context, layout, _tool):
    _draw_brush_settings(context, layout)
    draw_brush_popovers(context, layout)


def _pen_keymap():
    pen = FBP_OT_GPPen.bl_idname
    extrude = [("extrude_point", True), ("move_segment", True), ("select_point", True), ("move_point", True)]
    new_line = [("extrude_point", True), ("move_segment", False), ("select_point", False), ("move_point", False)]
    return (
        (pen, {"type": "LEFTMOUSE", "value": "PRESS"}, {"properties": extrude + [("extrude_handle", "VECTOR")]}),
        (pen, {"type": "LEFTMOUSE", "value": "PRESS", "shift": True}, {"properties": extrude + [("extrude_handle", "AUTO")]}),
        (pen, {"type": "LEFTMOUSE", "value": "PRESS", "alt": True}, {"properties": new_line + [("extrude_handle", "VECTOR")]}),
        (pen, {"type": "LEFTMOUSE", "value": "PRESS", "shift": True, "alt": True}, {"properties": new_line + [("extrude_handle", "AUTO")]}),
        (pen, {"type": "LEFTMOUSE", "value": "PRESS", "ctrl": True}, {"properties": [("insert_point", True), ("delete_point", True)]}),
        (pen, {"type": "LEFTMOUSE", "value": "DOUBLE_CLICK"}, {"properties": [("cycle_handle_type", True)]}),
        (FBP_OT_GPPenEnd.bl_idname, {"type": "RET", "value": "PRESS"}, None),
        (FBP_OT_GPPenEnd.bl_idname, {"type": "ESC", "value": "PRESS"}, None),
    )


class FBP_TOOL_GPPen(WorkSpaceTool):
    bl_space_type = "VIEW_3D"
    bl_context_mode = "PAINT_GREASE_PENCIL"
    bl_idname = "fbp.gp_pen"
    bl_label = "Pen"
    bl_description = (
        "Draw a curve point by point: click adds a point, drag pulls its handles (Shift: smooth handles). "
        "Click a point to move it, Ctrl+click inserts or deletes a point, double-click changes its handles. "
        "Enter or Esc ends the line"
    )
    bl_icon = "ops.curve.pen"
    bl_widget = None
    bl_cursor = "CROSSHAIR"
    bl_keymap = _pen_keymap()
    draw_settings = staticmethod(_pen_draw_settings)


_TOOL_INFO = (
    (LINE, "line", "Line", "Draw a straight line. Ctrl snaps its angle"),
    (ARC, "arc", "Arc", "Draw an arc from start to end. Alt flips it, Ctrl snaps its angle"),
    (ARROW, "arrow", "Arrow", "Draw an arrow. Ctrl snaps its angle"),
    (RECT, "rectangle", "Rectangle", "Draw a rectangle. Ctrl makes a square, Alt draws from the center"),
    (ELLIPSE, "ellipse", "Ellipse", "Draw an ellipse. Ctrl makes a circle, Alt draws from the center"),
    (POLYGON, "polygon", "Polygon", "Draw a polygon; the mouse wheel sets its sides"),
    (STAR, "star", "Star", "Draw a star; the mouse wheel sets its points"),
    (POLYLINE, "polyline", "Polyline", "Click each point; double-click or Enter to finish, click the first point to close"),
    (SMOOTH, "smooth", "Smooth Line", "Draw freely; the line becomes a smooth curve with few points"),
)


TOOL_IDS = {kind: "fbp.gp_shape_" + icon for kind, icon, _label, _description in _TOOL_INFO}


def _make_tool(kind, icon, label, description):
    def draw_settings(context, layout, _tool):
        draw_tool_settings(context, layout, kind)

    attributes = {
        "bl_space_type": "VIEW_3D",
        "bl_context_mode": "PAINT_GREASE_PENCIL",
        "bl_idname": "fbp.gp_shape_" + icon,
        "bl_label": label,
        "bl_description": description,
        "bl_icon": os.path.join(ICON_DIR, "ops.fbp.shape_" + icon),
        "bl_widget": None,
        "bl_cursor": "CROSSHAIR",
        "bl_keymap": (
            (FBP_OT_GPShapeDraw.bl_idname, {"type": "LEFTMOUSE", "value": "PRESS"}, {"properties": [("kind", kind)]}),
            (FBP_OT_GPShapeDraw.bl_idname, {"type": "LEFTMOUSE", "value": "PRESS", "shift": True}, {"properties": [("kind", kind)]}),
            (FBP_OT_GPShapeDraw.bl_idname, {"type": "LEFTMOUSE", "value": "PRESS", "ctrl": True}, {"properties": [("kind", kind)]}),
            (FBP_OT_GPShapeDraw.bl_idname, {"type": "LEFTMOUSE", "value": "PRESS", "alt": True}, {"properties": [("kind", kind)]}),
        ),
        "draw_settings": staticmethod(draw_settings),
    }
    return type("FBP_TOOL_GPShape" + icon.title(), (WorkSpaceTool,), attributes)


TOOLS = tuple(_make_tool(*info) for info in _TOOL_INFO)
# Toolbar groups, as in the design: lines, closed shapes, free lines; the
# Pen on its own.
_TOOLBAR = TOOLS + (FBP_TOOL_GPPen,)
_GROUPS = ((0, 1, 2), (3, 4, 5, 6), (7, 8), (9,))
_REGISTERED_TOOLS = []


def _register_tools():
    previous = "builtin.curve"
    for group in _GROUPS:
        first = True
        for index in group:
            tool = _TOOLBAR[index]
            try:
                if first:
                    bpy.utils.register_tool(tool, after={previous}, separator=False, group=len(group) > 1)
                    group_head = tool.bl_idname
                else:
                    bpy.utils.register_tool(tool, after={group_head})
                _REGISTERED_TOOLS.append(tool)
            except (ValueError, RuntimeError, *FBP_DATA_ERRORS) as exc:
                fbp_warn_once("gp_shape_tools.tool." + tool.bl_idname, "Could not add a shape tool", exc)
            first = False
        previous = group_head


def _unregister_tools():
    while _REGISTERED_TOOLS:
        tool = _REGISTERED_TOOLS.pop()
        try:
            bpy.utils.unregister_tool(tool)
        except (ValueError, RuntimeError, *FBP_DATA_ERRORS):
            pass


classes = (FBP_GPShapeToolSettings, FBP_OT_GPShapeDraw, FBP_OT_GPPen, FBP_OT_GPPenEnd)


def register():
    register_classes(classes)
    bpy.types.Scene.fbp_gp_shape_tool = PointerProperty(type=FBP_GPShapeToolSettings)
    if not bpy.app.background:
        _register_tools()
        _PEN_OVERLAY["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_pen_overlay, (), "WINDOW", "POST_PIXEL")


def unregister():
    if _PEN_OVERLAY["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_PEN_OVERLAY["handle"], "WINDOW")
        except (ValueError, RuntimeError):
            pass
        _PEN_OVERLAY["handle"] = None
    _unregister_tools()
    _LAST.clear()
    _PEN.clear()
    try:
        del bpy.types.Scene.fbp_gp_shape_tool
    except AttributeError:
        pass
    unregister_classes(classes)
