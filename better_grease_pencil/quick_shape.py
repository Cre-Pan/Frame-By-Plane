"""Quick Shape for the Grease Pencil Draw brush.

Draw a line, an arc, an ellipse or a rectangle and keep the pen still at its
end: the stroke turns into a clean shape. While the button is still held the
shape follows the cursor (lines and arcs from their start, closed shapes
around their center); the mouse wheel sets its number of points, the
precision key (Alt, or Shift) slows it down and Ctrl snaps it. Releasing the
button gives a stroke with only the shape's own points, which the Adjust
Last Operation panel can still change (points, curve type).

Blender's own ``grease_pencil.brush_stroke`` keeps drawing the stroke. This
operator starts it, then sits in front of it in the window's modal handlers:
it watches the events and passes them through while the stroke is free, and
once Quick Shape starts it keeps the events for itself and spreads the
stroke's points along the shape as a preview. On release the brush finishes
the hand-drawn stroke (its Undo step gives it back), then
``bgp.gp_quick_shape_apply`` replaces it with the shape's own points.
"""

from __future__ import annotations

import json
import math
import time

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy.types import Operator
from bpy_extras import view3d_utils
from mathutils import Vector
from ._shared.errors import DATA_ERRORS, DATA_IO_ERRORS
from ._shared.log import warn_once
from ._shared.prefs import get_addon_preferences
from . import header_icons
from ._shared.keymaps import unregister_keymap_items
from ._shared.registration import register_classes, unregister_classes



from ._shared.shape_recognition import (  # noqa: F401  (re-exported)
    DETECTION_WINDOW_SECONDS,
    HOLD_TOLERANCE_PX,
    MIN_LENGTH_PX,
    STRAIGHT_DEVIATION_RATIO,
    STRAIGHT_DEVIATION_MIN_PX,
    STRAIGHT_PATH_RATIO,
    TIMER_STEP_SECONDS,
    is_straight_path,
    snap_screen_angle,
    CLOSE_GAP_RATIO,
    CLOSE_GAP_MIN_PX,
    MIN_SHAPE_PX,
    CLOSED_FIT_RATIO,
    ARC_FIT_RATIO,
    ELLIPSE_ARC_FIT_RATIO,
    ARC_MAX_SWEEP,
    LINE,
    ARC,
    ELLIPSE,
    RECT,
    POLYLINE,
    POLYGON,
    _HANDLE_FREE,
    _HANDLE_VECTOR,
    _HANDLE_ALIGN,
    _dist,
    _rotate,
    _path_length,
    _signed_area,
    _bbox_diagonal,
    is_closed_path,
    _local_frame,
    FIT_SAMPLES,
    resample_path,
    _median_of,
    _conic_ellipse,
    _ellipse_error,
    fit_ellipse,
    fit_rect,
    _point_at_length,
    _bulge_circle,
    _arc_error,
    _ellipse_param,
    _arc_moves_forward,
    fit_circle_arc,
    fit_ellipse_arc,
    fit_arc,
    _line_error,
    POLY_MIN_TURN,
    POLY_FIT_RATIO,
    POLY_MAX_RATIO,
    POLY_MIN_SEGMENT_RATIO,
    POLY_MAX_CORNERS,
    _rdp,
    _turn,
    _fit_line,
    _intersect,
    _project,
    _segment_distance,
    fit_polyline,
    ARC_CHOICE_RATIO,
    ARC_CHOICE_MIN_PX,
    ARC_FIRST_RATIO,
    LOOSE_STRAIGHT_RATIO,
    recognize_shapes,
    _recognize_open,
    PIN_CORNER_RATIO,
    _nearest_on_outline,
    _rect_corners,
    pin_start,
    recognize_shape,
    shape_anchor,
    _ellipse_at,
    _arc_point,
    _circle_arc_through,
    transform_shape,
    DEFAULT_POINTS,
    _MIN_POINTS,
    MAX_POINTS,
    DEFAULT_CURVE_TYPE,
    SHAPE_LABELS,
    _segment_count,
    default_points,
    points_step,
    clamp_points,
    _polyline_knots,
    _ellipse_distance,
    _fit_end_handle,
    CORNER_TYPE_ITEMS,
    SQUIRCLE_EXPONENT,
    SQUIRCLE_POINTS,
    MAX_CORNER_POINTS,
    CORNER_KINDS,
    _unit,
    _round_arc,
    _circle_blend,
    _corner_curve,
    END_SIDE_LIMIT,
    corner_reach,
    corner_knots,
    shape_knots,
    _bezier,
    sample_knots,
    _median,
)

_MOVE_EVENTS = frozenset({"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"})
_SHIFT_KEYS = frozenset({"LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_ALT", "RIGHT_ALT"})
_CTRL_KEYS = frozenset({"LEFT_CTRL", "RIGHT_CTRL", "OSKEY"})
_BRUSH_STROKE_ID = "GREASE_PENCIL_OT_brush_stroke"

_ADDON_KEYMAPS = []


def quick_shape_precision_key(context=None):
    """Modifier that slows the shape down: 'ALT' or 'SHIFT'."""
    preferences = get_addon_preferences(context)
    key = str(getattr(preferences, "gp_quick_shape_precision_key", "SHIFT") or "SHIFT")
    return key if key in {"ALT", "SHIFT"} else "SHIFT"


def quick_shape_settings(context=None):
    """Validated Quick Shape preferences: (enabled, hold, snap, precision)."""
    preferences = get_addon_preferences(context)
    enabled = bool(getattr(preferences, "gp_quick_shape_enabled", True))
    try:
        hold = float(getattr(preferences, "gp_quick_shape_hold_time", 0.4))
    except (TypeError, ValueError):
        hold = 0.4
    try:
        snap = float(str(getattr(preferences, "gp_quick_shape_snap_angle", "15") or "15"))
    except (TypeError, ValueError):
        snap = 15.0
    try:
        precision = float(getattr(preferences, "gp_quick_shape_precision", 0.25))
    except (TypeError, ValueError):
        precision = 0.25
    return (
        enabled,
        min(max(hold, 0.1), 3.0),
        min(max(snap, 1.0), 90.0),
        min(max(precision, 0.02), 1.0),
    )


def _layer_to_world(obj, layer):
    """Matrix from the layer's point space to world space."""
    local = layer.matrix_local.copy()
    parent = getattr(layer, "parent", None)
    if parent is None:
        return obj.matrix_world @ local
    parent_matrix = parent.matrix_world.copy()
    bone_name = str(getattr(layer, "parent_bone", "") or "")
    if bone_name and getattr(parent, "type", "") == "ARMATURE":
        pose_bone = parent.pose.bones.get(bone_name) if parent.pose else None
        if pose_bone is not None:
            parent_matrix = parent_matrix @ pose_bone.matrix
    return parent_matrix @ layer.matrix_parent_inverse @ local


def _active_target(context):
    obj = getattr(context, "active_object", None)
    if obj is None or getattr(obj, "type", "") != "GREASEPENCIL":
        return None, None, None
    layer = obj.data.layers.active
    if layer is None:
        return obj, None, None
    frame = layer.current_frame()
    drawing = frame.drawing if frame is not None else None
    return obj, layer, drawing


def _curve_point_range(drawing, curve_index):
    offsets = drawing.curve_offsets
    return int(offsets[curve_index].value), int(offsets[curve_index + 1].value)


def curve_offsets(drawing):
    """Every stroke's first point index, plus the point count: one bulk read
    instead of an RNA access per stroke."""
    offsets = [0] * (len(drawing.strokes) + 1)
    drawing.curve_offsets.foreach_get("value", offsets)
    return offsets


def selected_curves(drawing, names=(".selection",)):
    """Indices of the strokes with a selected point (or selected as a whole)
    in any of the attributes ``names``; None when none of them exists.

    Reads each attribute in one bulk call: looping over ``attribute.data``
    costs one RNA access per point, tens of milliseconds on a busy drawing."""
    found = [drawing.attributes.get(name) for name in names]
    found = [attribute for attribute in found if attribute is not None]
    if not found:
        return None
    count = len(drawing.strokes)
    offsets = None
    selected = set()
    for attribute in found:
        values = [False] * len(attribute.data)
        attribute.data.foreach_get("value", values)
        if attribute.domain == "CURVE":
            selected.update(i for i in range(min(count, len(values))) if values[i])
            continue
        if offsets is None:
            offsets = curve_offsets(drawing)
        selected.update(i for i in range(count) if i not in selected and any(values[offsets[i]:offsets[i + 1]]))
    return selected


# -- screen to drawing mapping ---------------------------------------------


def make_mapping(region, rv3d, plane_origin, plane_normal, to_layer):
    """Everything needed to place screen points on the drawing plane.

    Stored as plain lists so the Adjust Last Operation panel can rebuild the
    shape after the view has gone.
    """
    return {
        "persinv": [list(row) for row in rv3d.perspective_matrix.inverted_safe()],
        "size": [float(region.width), float(region.height)],
        "origin": list(plane_origin),
        "normal": list(plane_normal),
        "to_layer": [list(row) for row in to_layer],
    }


def map_point(mapping, screen):
    """Layer-space point of the drawing plane under a screen point, or None."""
    from mathutils import Matrix, Vector as V

    persinv = Matrix(mapping["persinv"])
    width, height = mapping["size"]
    x = 2.0 * screen[0] / width - 1.0
    y = 2.0 * screen[1] / height - 1.0
    near = persinv @ V((x, y, -1.0, 1.0))
    far = persinv @ V((x, y, 1.0, 1.0))
    if abs(near.w) < 1.0e-12 or abs(far.w) < 1.0e-12:
        return None
    near = near.xyz / near.w
    far = far.xyz / far.w
    direction = far - near
    normal = V(mapping["normal"])
    denominator = direction.dot(normal)
    if abs(denominator) < 1.0e-12:
        return None
    t = (V(mapping["origin"]) - near).dot(normal) / denominator
    return Matrix(mapping["to_layer"]) @ (near + direction * t)


# -- stroke rewriting --------------------------------------------------------

_SKIP_COPY = frozenset({
    "position", "curve_type", "cyclic", "handle_left", "handle_right",
    "handle_type_left", "handle_type_right", "radius", "opacity",
})


def _attribute_value(item):
    for field in ("value", "vector", "color"):
        if hasattr(item, field):
            value = getattr(item, field)
            return field, (tuple(value) if hasattr(value, "__len__") else value)
    return None, None


def write_shape_stroke(drawing, index, knots, cyclic, handle_types, curve_type, radius=None, opacity=None):
    """Replace stroke ``index`` by a new stroke with exactly ``knots``.

    ``knots`` are (left, point, right) in layer space, ``handle_types`` a
    (left, right) handle type per knot, or True for aligned handles
    everywhere and False for free ones. The new stroke keeps
    the material, colors and other settings of the old one and its place in
    the drawing order. Returns the index of the new stroke.
    """
    attributes = drawing.attributes
    first, last = _curve_point_range(drawing, index)
    copied = []
    for attribute in attributes:
        name = attribute.name
        if name in _SKIP_COPY or name.startswith(".") or attribute.domain not in {"POINT", "CURVE"}:
            continue
        source = index if attribute.domain == "CURVE" else first
        field, value = _attribute_value(attribute.data[source])
        if field is not None:
            copied.append((name, attribute.domain, field, value))
    if radius is None:
        radius = _median([attributes["radius"].data[i].value for i in range(first, last)], None)
    if opacity is None and attributes.get("opacity") is not None:
        opacity = _median([attributes["opacity"].data[i].value for i in range(first, last)], None)

    count = len(drawing.strokes)
    drawing.remove_strokes(indices=[index])
    drawing.add_strokes([len(knots)])
    new_index = count - 1
    if curve_type != "POLY":
        drawing.set_types(type=curve_type, indices=[new_index])
    stroke = drawing.strokes[new_index]
    stroke.cyclic = bool(cyclic)
    attributes = drawing.attributes
    first, _last = _curve_point_range(drawing, new_index)
    for name, domain, field, value in copied:
        attribute = attributes.get(name)
        if attribute is None:
            continue
        targets = [new_index] if domain == "CURVE" else range(first, first + len(knots))
        for target in targets:
            try:
                setattr(attribute.data[target], field, value)
            except DATA_ERRORS:
                break
    positions = attributes["position"].data
    for offset, (_left, point, _right) in enumerate(knots):
        positions[first + offset].vector = point
    if curve_type == "BEZIER":
        for name, kind in (
            ("handle_left", "FLOAT_VECTOR"), ("handle_right", "FLOAT_VECTOR"),
            ("handle_type_left", "INT8"), ("handle_type_right", "INT8"),
        ):
            if attributes.get(name) is None:
                attributes.new(name, kind, "POINT")
        if isinstance(handle_types, bool):
            handle_type = _HANDLE_ALIGN if handle_types else _HANDLE_FREE
            handle_types = [(handle_type, handle_type)] * len(knots)
        lefts = attributes["handle_left"].data
        rights = attributes["handle_right"].data
        left_types = attributes["handle_type_left"].data
        right_types = attributes["handle_type_right"].data
        for offset, ((left, _point, right), (left_type, right_type)) in enumerate(zip(knots, handle_types)):
            lefts[first + offset].vector = left
            rights[first + offset].vector = right
            left_types[first + offset].value = left_type
            right_types[first + offset].value = right_type
    for point in stroke.points:
        if radius is not None:
            point.radius = radius
        if opacity is not None:
            point.opacity = opacity
    if index != new_index:
        order = list(range(count))
        order.insert(index, order.pop())
        drawing.reorder_strokes(new_indices=order)
        new_index = index
    drawing.tag_positions_changed()
    return new_index


def sample_polyline(points, cyclic, count):
    """``count`` points along straight segments, every corner included
    (when there are enough points): the preview of a Poly shape."""
    ends = list(points) + ([points[0]] if cyclic else [])
    segments = list(zip(ends, ends[1:]))
    if not segments:
        return [points[0]] * count
    corners = len(points)
    if count < corners:
        return sample_knots(_polyline_knots(list(points), cyclic), cyclic, count)
    lengths = [max(_dist(a, b), 1.0e-6) for a, b in segments]
    total = sum(lengths)
    # Each segment gets its start corner plus a share of the extra points.
    extra = count - corners
    shares = [int(extra * length / total) for length in lengths]
    leftover = extra - sum(shares)
    order = sorted(range(len(lengths)), key=lambda i: -(extra * lengths[i] / total - shares[i]))
    for i in order[:leftover]:
        shares[i] += 1
    result = []
    for (a, b), share in zip(segments, shares):
        steps = share + 1
        for k in range(steps):
            t = k / steps
            result.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    if not cyclic:
        result.append(ends[-1])
    return result[:count]


# -- joining a Quick Shape to the stroke it starts or ends at -----------------

# Screen distance between the ends of a shape and of another stroke under
# which Automerge joins them.
MERGE_DISTANCE_PX = 25.0
_POINT_SKIP = frozenset({"position", "handle_left", "handle_right", "handle_type_left", "handle_type_right"})


def _screen_of(mapping, layer_point):
    """Screen position of a layer-space point, from a stored mapping."""
    from mathutils import Matrix, Vector as V

    world = Matrix(mapping["to_layer"]).inverted_safe() @ V(layer_point)
    clip = Matrix(mapping["persinv"]).inverted_safe() @ V((world.x, world.y, world.z, 1.0))
    if abs(clip.w) < 1.0e-12:
        return None
    width, height = mapping["size"]
    return ((clip.x / clip.w + 1.0) * width / 2.0, (clip.y / clip.w + 1.0) * height / 2.0)


def _read_points(drawing, index):
    """Every point of a stroke: position, handles, handle types and the
    other point attributes."""
    from mathutils import Vector as V

    attributes = drawing.attributes
    first, last = _curve_point_range(drawing, index)
    others = [
        a for a in attributes
        if a.domain == "POINT" and a.name not in _POINT_SKIP and not a.name.startswith(".")
    ]
    has_handles = attributes.get("handle_left") is not None and attributes.get("handle_right") is not None
    left_types = attributes.get("handle_type_left")
    right_types = attributes.get("handle_type_right")
    points = []
    for i in range(first, last):
        position = V(attributes["position"].data[i].vector)
        point = {
            "position": position,
            "left": V(attributes["handle_left"].data[i].vector) if has_handles else position.copy(),
            "right": V(attributes["handle_right"].data[i].vector) if has_handles else position.copy(),
            "types": (
                left_types.data[i].value if left_types is not None else _HANDLE_FREE,
                right_types.data[i].value if right_types is not None else _HANDLE_FREE,
            ),
            "values": {},
        }
        for attribute in others:
            field, value = _attribute_value(attribute.data[i])
            if field is not None:
                point["values"][attribute.name] = (field, value)
        points.append(point)
    return points


def _reversed_points(points):
    result = []
    for point in reversed(points):
        flipped = dict(point)
        flipped["left"], flipped["right"] = point["right"], point["left"]
        flipped["types"] = (point["types"][1], point["types"][0])
        result.append(flipped)
    return result


def _as_curve_type(points, source_type, target_type):
    """Points of a stroke of ``source_type`` made ready for ``target_type``:
    Bezier strokes turned Poly keep their shape with extra points along each
    curved segment; Poly strokes turned Bezier get straight handles."""
    if target_type == "BEZIER" and source_type != "BEZIER":
        count = len(points)
        for i, point in enumerate(points):
            p = point["position"]
            previous = points[i - 1]["position"] if i > 0 else p
            following = points[i + 1]["position"] if i + 1 < count else p
            point["left"] = p + (previous - p) / 3.0
            point["right"] = p + (following - p) / 3.0
            point["types"] = (_HANDLE_VECTOR, _HANDLE_VECTOR)
        return points
    if target_type != "BEZIER" and source_type == "BEZIER":
        result = []
        for a, b in zip(points, points[1:]):
            result.append(a)
            straight = (a["right"] - a["position"]).length < 1.0e-9 and (b["left"] - b["position"]).length < 1.0e-9
            if straight:
                continue
            for k in range(1, 8):
                t = k / 8.0
                s = 1.0 - t
                position = (
                    a["position"] * (s * s * s) + a["right"] * (3.0 * s * s * t)
                    + b["left"] * (3.0 * s * t * t) + b["position"] * (t * t * t)
                )
                extra = dict(a)
                extra["position"] = position
                extra["values"] = {
                    name: (field, _mix(value, b["values"].get(name, (field, value))[1], t))
                    for name, (field, value) in a["values"].items()
                }
                result.append(extra)
        result.append(points[-1])
        return result
    return points


def _mix(a, b, t):
    try:
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
            return a + (b - a) * t if isinstance(a, float) else a
        if isinstance(a, tuple) and isinstance(b, tuple) and len(a) == len(b):
            return tuple(x + (y - x) * t if isinstance(x, float) else x for x, y in zip(a, b))
    except TypeError:
        pass
    return a


def _curve_type_name(drawing, index):
    value = int(drawing.attributes["curve_type"].data[index].value) if drawing.attributes.get("curve_type") else 1
    return {0: "CATMULL_ROM", 1: "POLY", 2: "BEZIER", 3: "NURBS"}.get(value, "POLY")


def merge_shape_stroke(drawing, shape_index, mapping, curve_type):
    """Join the Quick Shape stroke to the stroke whose end it starts (or
    ends) at, as Automerge does with hand-drawn strokes.

    The joined stroke takes the curve type of the shape, the latest Quick
    Shape: a Bezier arc followed by a Poly line becomes all Poly, a Poly
    line followed by a Bezier arc all Bezier. Returns the joined stroke's
    index, or None when no stroke end is close enough.
    """
    strokes = drawing.strokes
    shape_stroke = strokes[shape_index]
    if shape_stroke.cyclic:
        return None
    shape_points = _read_points(drawing, shape_index)
    if len(shape_points) < 2:
        return None
    shape_ends = [_screen_of(mapping, shape_points[0]["position"]), _screen_of(mapping, shape_points[-1]["position"])]
    best = None
    for index in range(len(strokes)):
        if index == shape_index or strokes[index].cyclic:
            continue
        first, last = _curve_point_range(drawing, index)
        if last - first < 1:
            continue
        positions = drawing.attributes["position"].data
        other_ends = [_screen_of(mapping, positions[first].vector), _screen_of(mapping, positions[last - 1].vector)]
        for shape_end, shape_screen in enumerate(shape_ends):
            for other_end, other_screen in enumerate(other_ends):
                if shape_screen is None or other_screen is None:
                    continue
                distance = _dist(shape_screen, other_screen)
                # The shape's start is preferred: it is where the pen came from.
                key = (distance + (0.0 if shape_end == 0 else 0.5), index)
                if distance <= MERGE_DISTANCE_PX and (best is None or key < best[0]):
                    best = (key, index, shape_end, other_end)
    if best is None:
        return None
    _key, other_index, shape_end, other_end = best
    other_points = _as_curve_type(_read_points(drawing, other_index), _curve_type_name(drawing, other_index), curve_type)
    # Order: the other stroke, then the shape, joined at their touching ends.
    if shape_end == 0:
        head = other_points if other_end == 1 else _reversed_points(other_points)
        tail = shape_points
    else:
        head = shape_points
        tail = other_points if other_end == 0 else _reversed_points(other_points)
    # The touching ends become one point, exactly on the other stroke's end:
    # the shape moves its end onto it.
    if shape_end == 0:
        joint = head[-1]
        moved = dict(tail[0])
        delta = joint["position"] - moved["position"]
        moved["position"] = joint["position"].copy()
        moved["left"] = joint["left"].copy() if curve_type == "BEZIER" else moved["left"] + delta
        moved["right"] = moved["right"] + delta
        merged = head[:-1] + [moved] + tail[1:]
    else:
        joint = tail[0]
        moved = dict(head[-1])
        delta = joint["position"] - moved["position"]
        moved["position"] = joint["position"].copy()
        moved["left"] = moved["left"] + delta
        moved["right"] = joint["right"].copy() if curve_type == "BEZIER" else moved["right"] + delta
        merged = head[:-1] + [moved] + tail[1:]

    attributes = drawing.attributes
    curve_values = []
    for attribute in attributes:
        if attribute.domain == "CURVE" and attribute.name not in {"curve_type", "cyclic"} and not attribute.name.startswith("."):
            field, value = _attribute_value(attribute.data[shape_index])
            if field is not None:
                curve_values.append((attribute.name, field, value))
    target = min(shape_index, other_index)
    count = len(strokes)
    drawing.remove_strokes(indices=sorted({shape_index, other_index}))
    drawing.add_strokes([len(merged)])
    new_index = count - 2
    if curve_type != "POLY":
        drawing.set_types(type=curve_type, indices=[new_index])
    drawing.strokes[new_index].cyclic = False
    attributes = drawing.attributes
    for name, field, value in curve_values:
        attribute = attributes.get(name)
        if attribute is not None:
            try:
                setattr(attribute.data[new_index], field, value)
            except DATA_ERRORS:
                pass
    first, _last = _curve_point_range(drawing, new_index)
    if curve_type == "BEZIER":
        for name, kind in (
            ("handle_left", "FLOAT_VECTOR"), ("handle_right", "FLOAT_VECTOR"),
            ("handle_type_left", "INT8"), ("handle_type_right", "INT8"),
        ):
            if attributes.get(name) is None:
                attributes.new(name, kind, "POINT")
    for offset, point in enumerate(merged):
        i = first + offset
        attributes["position"].data[i].vector = point["position"]
        for name, (field, value) in point["values"].items():
            attribute = attributes.get(name)
            if attribute is None:
                continue
            try:
                setattr(attribute.data[i], field, value)
            except DATA_ERRORS:
                pass
        if curve_type == "BEZIER":
            attributes["handle_left"].data[i].vector = point["left"]
            attributes["handle_right"].data[i].vector = point["right"]
            attributes["handle_type_left"].data[i].value = point["types"][0]
            attributes["handle_type_right"].data[i].value = point["types"][1]
    if target != new_index:
        order = list(range(count - 1))
        order.insert(target, order.pop())
        drawing.reorder_strokes(new_indices=order)
        new_index = target
    drawing.tag_positions_changed()
    return new_index


def _find_drawing(data):
    obj = bpy.data.objects.get(data["object"])
    if obj is None or getattr(obj, "type", "") != "GREASEPENCIL":
        return None
    layer = obj.data.layers.get(data["layer"])
    if layer is None:
        return None
    frame = layer.get_frame_at(int(data["frame"]))
    return frame.drawing if frame is not None else None


def _shape_from_data(data):
    shape = dict(data["shape"])
    for key in ("start", "end", "center", "corner", "pivot"):
        if key in shape:
            shape[key] = tuple(shape[key])
    if "vertices" in shape:
        shape["vertices"] = [tuple(v) for v in shape["vertices"]]
    return shape


def _shapes_from_data(data):
    """All the shapes the stroke could be, most likely first."""
    shapes = [_shape_from_data({"shape": shape}) for shape in data.get("shapes") or ()]
    return shapes or [_shape_from_data(data)]


KIND_ITEMS = (
    (LINE, "Line", "Straight line"),
    (ARC, "Arc", "Circular arc"),
    (ELLIPSE, "Ellipse", "Ellipse or circle"),
    (RECT, "Rectangle", "Rectangle or square"),
    (POLYLINE, "Polyline", "Straight segments with a point at each change of direction"),
    (POLYGON, "Polygon", "Closed shape of straight sides"),
)

CURVE_TYPE_ITEMS = (
    ("POLY", "Poly", "Straight segments between the points"),
    ("BEZIER", "Bézier", "Bézier points with handles"),
    ("CATMULL_ROM", "Catmull Rom", "Smooth curve through the points"),
    ("NURBS", "NURBS", "Smooth curve guided by the points"),
)


class BGP_OT_GPQuickShapeApply(Operator):
    """Turn the stroke just drawn into a clean Quick Shape"""

    bl_idname = "bgp.gp_quick_shape_apply"
    bl_label = "Quick Shape"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    points: IntProperty(
        name="Points",
        description="Number of points of the shape. Rectangles keep the same number on each side",
        default=2,
        min=2,
        max=MAX_POINTS,
    )
    curve_type: EnumProperty(
        name="Curve Type",
        description="Curve type of the shape's stroke",
        items=CURVE_TYPE_ITEMS,
        default="POLY",
    )
    kind: EnumProperty(
        name="Shape",
        description="Shape the stroke becomes, when it could be more than one",
        items=KIND_ITEMS,
        default=LINE,
    )
    corner_type: EnumProperty(
        name="Corner Type",
        description="How the corners of rectangles, polygons and polylines are rounded",
        items=CORNER_TYPE_ITEMS,
        default="SQUIRCLE",
    )
    corner_radius: FloatProperty(
        name="Rounding",
        description="How much the corners are rounded: how far along each side the corner reaches, up to where two corners touch (a square becomes a circle)",
        default=0.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
    )
    corner_points: IntProperty(
        name="Corner Points",
        description="Points inside each round corner. With 0 the corner is cut with a straight line, like a bevel",
        default=4,
        min=0,
        max=MAX_CORNER_POINTS,
    )
    # Shape the points and curve type were last set for: switching shape
    # starts from the new shape's own defaults.
    last_kind: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    data: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        try:
            kinds = [shape["kind"] for shape in _shapes_from_data(json.loads(self.data))]
        except (ValueError, KeyError, TypeError):
            kinds = []
        kinds = [kind for kind in kinds if kind in SHAPE_LABELS]
        if len(kinds) > 1:
            split = layout.split(factor=0.4)
            label = split.row()
            label.alignment = "RIGHT"
            label.label(text="Shape")
            row = split.row(align=True)
            row.use_property_split = False
            for kind in kinds:
                row.prop_enum(self, "kind", kind)
        elif kinds:
            layout.label(text=SHAPE_LABELS[kinds[0]], icon="GREASEPENCIL")
        layout.prop(self, "points")
        layout.prop(self, "curve_type")
        if self.kind in CORNER_KINDS and (not kinds or self.kind in kinds):
            layout.prop(self, "corner_type")
            layout.prop(self, "corner_radius", slider=True)
            if self.corner_type == "ROUND":
                layout.prop(self, "corner_points")

    def execute(self, _context):
        try:
            data = json.loads(self.data)
            shapes = {shape["kind"]: shape for shape in _shapes_from_data(data)}
            kind = self.kind if self.kind in shapes else _shapes_from_data(data)[0]["kind"]
            if self.kind != kind:
                self.kind = kind
            if self.last_kind != kind:
                if self.last_kind:
                    self.points = default_points(shapes[kind])
                    self.curve_type = DEFAULT_CURVE_TYPE[kind]
                self.last_kind = kind
            shape = shapes[kind]
            drawing = _find_drawing(data)
            index = int(data["index"])
            if drawing is None or len(drawing.strokes) != int(data["count"]) or index >= len(drawing.strokes):
                return {"CANCELLED"}
            points = clamp_points(shape["kind"], self.points, shape)
            if points != self.points:
                self.points = points
            rounding = None
            if kind in CORNER_KINDS:
                rounding = (self.corner_type, self.corner_radius, self.corner_points, self.curve_type)
            knots, cyclic, handle_types = shape_knots(shape, points, rounding)
            mapping = data["mapping"]
            located = []
            for triple in knots:
                located.append(tuple(map_point(mapping, p) for p in triple))
                if any(p is None for p in located[-1]):
                    return {"CANCELLED"}
            index = write_shape_stroke(
                drawing, index, located, cyclic, handle_types, self.curve_type,
                data.get("radius"), data.get("opacity"),
            )
            if data.get("automerge") and not cyclic:
                merge_shape_stroke(drawing, index, mapping, self.curve_type)
        except (ValueError, KeyError, TypeError, *DATA_IO_ERRORS) as exc:
            warn_once("quick_shape.apply", "Quick Shape could not rebuild the stroke", exc)
            return {"CANCELLED"}
        return {"FINISHED"}


def _brush_running(window):
    try:
        return any(
            str(getattr(op, "bl_idname", "") or "") == _BRUSH_STROKE_ID
            for op in window.modal_operators
        )
    except DATA_ERRORS:
        return False


def _placement_normal(context, rv3d, world_points):
    """Normal of the plane the stroke was drawn on, in world space."""
    view_normal = (rv3d.view_rotation @ Vector((0.0, 0.0, 1.0))).normalized()
    candidates = []
    try:
        lock = str(context.scene.tool_settings.gpencil_sculpt.lock_axis)
    except DATA_ERRORS:
        lock = "VIEW"
    preferred = {
        "AXIS_X": Vector((1.0, 0.0, 0.0)),
        "AXIS_Y": Vector((0.0, 1.0, 0.0)),
        "AXIS_Z": Vector((0.0, 0.0, 1.0)),
    }.get(lock)
    if lock == "CURSOR":
        try:
            preferred = (context.scene.cursor.matrix.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
        except DATA_ERRORS:
            preferred = None
    if preferred is not None:
        candidates.append(preferred)
    candidates.append(view_normal)
    obj = context.active_object
    rotation = obj.matrix_world.to_3x3().normalized()
    for axis in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
        candidates.append(Vector(axis))
        candidates.append((rotation @ Vector(axis)).normalized())

    origin = world_points[0]
    extent = max(((point - origin).length for point in world_points), default=0.0)
    tolerance = max(extent * 0.02, 1.0e-6)

    def residual(normal):
        return max(abs((point - origin).dot(normal)) for point in world_points)

    # The plane must also face the view, or the shape cannot be placed
    # under the cursor.
    usable = [n for n in candidates if abs(n.dot(view_normal)) > 0.05]
    for normal in usable:
        if residual(normal) <= tolerance:
            return normal
    if usable:
        best = min(usable, key=residual)
        if residual(best) <= extent * 0.15:
            return best
    return view_normal


class _StrokeWatcher:
    """Watches a stroke the native brush is drawing, from an app timer.

    The brush is started by Blender's own shortcut with the real input
    event (so the pen pressure of the first point is right); the watcher
    only reads the stroke. When its end rests, it starts the Quick Shape
    follow operator, which then takes the cursor over until release.
    """

    def __init__(self, context):
        _enabled, self.hold, self.snap, self.precision = quick_shape_settings(context)
        self.precision_key = quick_shape_precision_key(context)
        self.window = context.window
        self.area = context.area
        self.region = context.region
        self.rv3d = context.region_data
        self.started = time.monotonic()
        self.rest_point = None
        self.rest_since = self.started
        self.point_count = -1
        self.seen_brush = False
        self.missing_since = None
        self.active = True
        _obj, _layer, drawing = _active_target(context)
        try:
            self.baseline = (
                int(drawing.as_pointer()) if drawing is not None else 0,
                len(drawing.strokes) if drawing is not None else 0,
            )
        except DATA_ERRORS:
            self.baseline = (0, 0)

    def stop(self):
        self.active = False
        global _WATCHER
        if _WATCHER is self:
            _WATCHER = None
        return None

    def stroke(self, context):
        """(object, layer, drawing, curve index, first, last) of the stroke being drawn."""
        obj, layer, drawing = _active_target(context)
        if drawing is None:
            return None
        count = len(drawing.strokes)
        pointer = int(drawing.as_pointer())
        if count == 0 or (pointer == self.baseline[0] and count != self.baseline[1] + 1):
            return None
        try:
            on_back = bool(context.scene.tool_settings.use_gpencil_draw_onback)
        except DATA_ERRORS:
            on_back = False
        index = 0 if on_back else count - 1
        first, last = _curve_point_range(drawing, index)
        return obj, layer, drawing, index, first, last

    def tick(self):
        if not self.active:
            return self.stop()
        try:
            return self._tick()
        except DATA_IO_ERRORS as exc:
            warn_once("quick_shape.watch", "Quick Shape stopped", exc)
            return self.stop()

    def _tick(self):
        running = _brush_running(self.window)
        now = time.monotonic()
        if not running:
            # The brush may not have started yet on the first ticks, and the
            # window can briefly list no modal operator while it redraws:
            # stop only once the brush has been gone for a moment.
            if self.missing_since is None:
                self.missing_since = now
            if now - self.missing_since > (0.15 if self.seen_brush else 0.5):
                if self.seen_brush:
                    _repair_after_automerge(self.window)
                return self.stop()
            return TIMER_STEP_SECONDS
        self.missing_since = None
        self.seen_brush = True
        if now - self.started > DETECTION_WINDOW_SECONDS:
            # Past the detection window the stroke stays free hand.
            return self.stop()
        with bpy.context.temp_override(window=self.window, area=self.area, region=self.region):
            context = bpy.context
            found = self.stroke(context)
            if found is None:
                return TIMER_STEP_SECONDS
            obj, layer, drawing, _index, first, last = found
            if last - first < 2:
                return TIMER_STEP_SECONDS
            positions = drawing.attributes["position"].data
            end = view3d_utils.location_3d_to_region_2d(
                self.region, self.rv3d, _layer_to_world(obj, layer) @ Vector(positions[last - 1].vector)
            )
            if end is None:
                return TIMER_STEP_SECONDS
            end = (float(end.x), float(end.y))
            if self.rest_point is None or _dist(end, self.rest_point) > HOLD_TOLERANCE_PX:
                self.rest_point = end
                self.rest_since = now
            elif now - self.rest_since >= self.hold:
                self.rest_since = now
                try:
                    result = bpy.ops.bgp.gp_quick_shape_follow("INVOKE_DEFAULT")
                except RuntimeError:
                    result = {"CANCELLED"}
                if "RUNNING_MODAL" in result:
                    # The follow operator owns the stroke until release.
                    return self.stop()
                # No shape: wait for the stroke to go on and rest again.
        return TIMER_STEP_SECONDS


_WATCHER = None


class BGP_OT_GPQuickShapeStroke(Operator):
    """Draw with the brush; rest the pen at the end of a line, arc, ellipse, rectangle or polyline to turn it into a clean shape (wheel: points, Shift or Alt: precise, Ctrl: snap)"""

    bl_idname = "bgp.gp_quick_shape_stroke"
    bl_label = "Draw with Quick Shape"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        if str(getattr(context, "mode", "") or "") != "PAINT_GREASE_PENCIL":
            return False
        area = getattr(context, "area", None)
        region = getattr(context, "region", None)
        if area is None or area.type != "VIEW_3D" or region is None or region.type != "WINDOW":
            return False
        if not quick_shape_settings(context)[0]:
            return False
        try:
            brush = context.tool_settings.gpencil_paint.brush
            return brush is not None and brush.gpencil_brush_type == "DRAW"
        except DATA_ERRORS:
            return False

    def invoke(self, context, _event):
        # Start watching, then let the click go on to Blender's own brush
        # shortcut (plain or Shift), which starts the stroke with the real
        # input event.
        global _WATCHER
        if _WATCHER is not None:
            _WATCHER.stop()
        watcher = _StrokeWatcher(context)
        _WATCHER = watcher
        bpy.app.timers.register(watcher.tick, first_interval=TIMER_STEP_SECONDS)
        return {"PASS_THROUGH"}


class BGP_OT_GPQuickShapeFollow(Operator):
    """Quick Shape: the shape follows the cursor until release"""

    bl_idname = "bgp.gp_quick_shape_follow"
    bl_label = "Quick Shape"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        watcher = _WATCHER
        if watcher is None or not watcher.active:
            return {"CANCELLED"}
        self._watcher = watcher
        self._precision, self._snap = watcher.precision, watcher.snap
        self._precision_key = watcher.precision_key
        self._window, self._area, self._region, self._rv3d = (
            watcher.window, watcher.area, watcher.region, watcher.rv3d,
        )
        self._header = False
        self._automerge = None
        self._alternatives = []
        if not self._begin_shape(context, event):
            return {"CANCELLED"}
        # Automerge would join the shape's stroke to the stroke it starts or
        # ends at when the brush finishes, and the shape could not be
        # applied: it stays off until the shape is done.
        self._automerge = _suspend_automerge(context.scene)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _finish(self, _context):
        if getattr(self, "_automerge", None):
            # After the brush has finished (timers run after the events).
            scene_name = self._automerge
            bpy.app.timers.register(lambda: _resume_automerge(scene_name), first_interval=0.0)
            self._automerge = None
        if self._header:
            try:
                self._area.header_text_set(None)
            except DATA_ERRORS:
                pass
            self._header = False

    # -- events ------------------------------------------------------------

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except DATA_IO_ERRORS as exc:
            warn_once("quick_shape.modal", "Quick Shape stopped", exc)
            self._finish(context)
            return {"FINISHED", "PASS_THROUGH"}

    def _modal(self, context, event):
        # The shape follows the cursor until release. Apart from the release
        # the brush gets no more events, so it neither extends the stroke
        # nor reacts to Shift.
        if event.type in {"LEFTMOUSE", "PEN"} and event.value == "RELEASE":
            self._update_shape(event, final=True)
            self._finish(context)
            return {"FINISHED", "PASS_THROUGH"}
        if not _brush_running(self._window):
            self._finish(context)
            return {"FINISHED", "PASS_THROUGH"}
        if event.type in _MOVE_EVENTS:
            mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
            slow = event.alt if self._precision_key == "ALT" else event.shift
            factor = self._precision if slow else 1.0
            self._target = (
                self._target[0] + (mouse[0] - self._last_mouse[0]) * factor,
                self._target[1] + (mouse[1] - self._last_mouse[1]) * factor,
            )
            self._last_mouse = mouse
            self._update_shape(event)
        elif event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"} and event.value == "PRESS":
            kind = self._shape["kind"]
            step = points_step(kind, self._shape) * (1 if event.type == "WHEELUPMOUSE" else -1)
            self._points = clamp_points(kind, self._points + step, self._shape)
            self._update_shape(event)
        elif event.type in _SHIFT_KEYS or event.type in _CTRL_KEYS:
            self._update_shape(event)
        elif event.type in {"ESC", "RIGHTMOUSE"}:
            # Let the brush cancel the stroke as usual.
            self._finish(context)
            return {"FINISHED", "PASS_THROUGH"}
        return {"RUNNING_MODAL"}

    # -- geometry ----------------------------------------------------------

    def _begin_shape(self, context, event):
        found = self._watcher.stroke(context)
        if found is None:
            return False
        obj, layer, drawing, curve_index, first, last = found
        if last - first < 2:
            return False
        positions = drawing.attributes["position"].data
        to_world = _layer_to_world(obj, layer)
        self._original = [Vector(positions[i].vector) for i in range(first, last)]
        world_points = [to_world @ point for point in self._original]
        path = []
        for point in world_points:
            screen = view3d_utils.location_3d_to_region_2d(self._region, self._rv3d, point)
            if screen is None:
                return False
            screen = (float(screen.x), float(screen.y))
            if not path or _dist(screen, path[-1]) >= 1.0:
                path.append(screen)
        if len(path) < 2:
            return False
        shapes = recognize_shapes(path)
        if not shapes:
            return False

        shape = shapes[0]
        self._shape = shape
        self._alternatives = shapes[1:]
        self._points = default_points(shape)
        self._drawing_pointer = int(drawing.as_pointer())
        self._target_info = {
            "object": obj.name,
            "layer": layer.name,
            "frame": int(layer.current_frame().frame_number),
            "index": curve_index,
            "count": len(drawing.strokes),
        }
        self._obj_name = obj.name
        self._curve_index = curve_index
        self._point_count = last - first
        self._mapping = make_mapping(
            self._region, self._rv3d, world_points[0],
            _placement_normal(context, self._rv3d, world_points), to_world.inverted_safe(),
        )
        self._anchor = shape_anchor(shape)
        # The end of the stroke then moves with the cursor (by the same
        # amount, even when the stabilizer keeps it behind the cursor); the
        # shape turns and scales around its anchor to follow it.
        self._target = path[-1]
        self._last_mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self._reference = (path[-1][0] - self._anchor[0], path[-1][1] - self._anchor[1])
        try:
            radius = drawing.attributes["radius"].data
            self._radius = _median([radius[i].value for i in range(first, last)], None)
        except (KeyError, *DATA_ERRORS):
            self._radius = None
        try:
            opacity = drawing.attributes["opacity"].data
            self._opacity = _median([opacity[i].value for i in range(first, last)], None)
        except (KeyError, *DATA_ERRORS):
            self._opacity = None
        self._update_shape(event)
        return True

    def _current_shape(self, event, shape=None):
        reference = self._reference
        current = (self._target[0] - self._anchor[0], self._target[1] - self._anchor[1])
        reference_length = math.hypot(*reference)
        if reference_length < 2.0 or math.hypot(*current) < 1.0:
            angle, scale = 0.0, 1.0
        else:
            angle = math.atan2(current[1], current[0]) - math.atan2(reference[1], reference[0])
            scale = math.hypot(*current) / reference_length
        snap = self._snap if (event.ctrl or event.oskey) else 0.0
        return transform_shape(self._shape if shape is None else shape, angle, scale, snap)

    def _live_drawing(self):
        obj = bpy.data.objects.get(self._obj_name)
        if obj is None:
            return None
        layer = obj.data.layers.active
        frame = layer.current_frame() if layer is not None else None
        drawing = frame.drawing if frame is not None else None
        if drawing is None or int(drawing.as_pointer()) != self._drawing_pointer:
            return None
        if self._curve_index >= len(drawing.strokes):
            return None
        first, last = _curve_point_range(drawing, self._curve_index)
        if last - first != self._point_count:
            return None
        return drawing

    def _show_header(self):
        kind = self._shape["kind"]
        tip = bpy.app.translations.pgettext_iface
        text = "{}: {} · {} {} · {}".format(
            tip("Quick Shape"), tip(SHAPE_LABELS[kind]), self._points, tip("Points"),
            tip("Wheel: points, Alt: precise, Ctrl: snap" if self._precision_key == "ALT" else "Wheel: points, Shift: precise, Ctrl: snap"),
        )
        try:
            self._area.header_text_set(text)
            self._header = True
        except DATA_ERRORS:
            pass

    def _update_shape(self, event, final=False):
        drawing = self._live_drawing()
        if drawing is None:
            return
        shape = self._current_shape(event)
        if final:
            # The brush finishes the stroke as it was drawn, so its Undo step
            # holds the hand-drawn stroke (Ctrl+Z after a Quick Shape gives it
            # back); the Quick Shape operator then replaces it.
            first, _last = _curve_point_range(drawing, self._curve_index)
            positions = drawing.attributes["position"].data
            for offset, point in enumerate(self._original):
                positions[first + offset].vector = point
            drawing.tag_positions_changed()
            data = dict(self._target_info)
            shapes = [shape] + [self._current_shape(event, other) for other in self._alternatives]
            data.update(
                shape=shape, shapes=shapes, mapping=self._mapping,
                radius=self._radius, opacity=self._opacity, automerge=bool(self._automerge),
            )
            _schedule_apply(
                self._window, self._area, self._region, data, self._points,
                DEFAULT_CURVE_TYPE[shape["kind"]], shape["kind"], self._automerge,
            )
            self._automerge = None
            return
        knots, cyclic, _handle_types = shape_knots(shape, self._points)
        # While the pen is down the stroke keeps its points, spread along the
        # outline: the brush still owns them and changing their number under
        # it is not safe. A closed outline stops just short of its start.
        first, _last = _curve_point_range(drawing, self._curve_index)
        positions = drawing.attributes["position"].data
        count = self._point_count
        if DEFAULT_CURVE_TYPE[shape["kind"]] == "POLY":
            # Poly shapes show their corners, so the wheel's point count
            # can be seen while drawing.
            samples = sample_polyline([k[1] for k in knots], cyclic, count)
        else:
            samples = sample_knots(knots, cyclic, count + 1 if cyclic else count)[:count]
        for offset, point in enumerate(samples):
            location = map_point(self._mapping, point)
            if location is not None:
                positions[first + offset].vector = location
        drawing.tag_positions_changed()
        if self._area is not None:
            self._area.tag_redraw()
        self._show_header()


def repair_merged_handles(drawing):
    """Give handles to Bezier points that have none.

    With Automerge, a new stroke drawn from the end of a Bezier stroke (an
    arc or an ellipse made by Quick Shape) is joined to it: the joined
    stroke stays Bezier, but the new points keep the default handle
    position, the drawing's origin, and the stroke shoots there from every
    point. Such points get vector handles a third of the way to their
    neighbours, which keeps the drawn path exactly. Returns how many points
    were repaired.
    """
    attributes = drawing.attributes
    if attributes.get("handle_left") is None or attributes.get("handle_right") is None:
        return 0
    try:
        import numpy as np
    except ImportError:
        return 0
    strokes = drawing.strokes
    count = len(strokes)
    types = attributes.get("curve_type")
    if count == 0 or types is None:
        return 0
    curve_types = np.zeros(count, dtype=np.int8)
    types.data.foreach_get("value", curve_types)
    bezier = np.flatnonzero(curve_types == 2)
    if len(bezier) == 0:
        return 0
    total = len(attributes["position"].data)
    positions = np.zeros(total * 3, dtype=np.float32)
    lefts = np.zeros(total * 3, dtype=np.float32)
    rights = np.zeros(total * 3, dtype=np.float32)
    attributes["position"].data.foreach_get("vector", positions)
    attributes["handle_left"].data.foreach_get("vector", lefts)
    attributes["handle_right"].data.foreach_get("vector", rights)
    positions, lefts, rights = (a.reshape(-1, 3) for a in (positions, lefts, rights))
    offsets = [int(o.value) for o in drawing.curve_offsets]
    left_types = attributes.get("handle_type_left")
    right_types = attributes.get("handle_type_right")
    repaired = 0
    for curve in bezier:
        first, last = offsets[curve], offsets[curve + 1]
        cyclic = bool(strokes[int(curve)].cyclic)
        for i in range(first, last):
            p = positions[i]
            if lefts[i].any() or rights[i].any() or not p.any():
                continue
            if i > first:
                previous = positions[i - 1]
            else:
                previous = positions[last - 1] if cyclic else 2.0 * p - positions[min(i + 1, last - 1)]
            if i < last - 1:
                following = positions[i + 1]
            else:
                following = positions[first] if cyclic else 2.0 * p - positions[max(i - 1, first)]
            attributes["handle_left"].data[i].vector = tuple(p + (previous - p) / 3.0)
            attributes["handle_right"].data[i].vector = tuple(p + (following - p) / 3.0)
            if left_types is not None:
                left_types.data[i].value = _HANDLE_VECTOR
            if right_types is not None:
                right_types.data[i].value = _HANDLE_VECTOR
            repaired += 1
    if repaired:
        drawing.tag_positions_changed()
    return repaired


def _repair_after_automerge(window, drawing=None):
    try:
        if not bpy.context.scene.tool_settings.use_gpencil_automerge_strokes:
            return
        if drawing is None:
            with bpy.context.temp_override(window=window):
                _obj, _layer, drawing = _active_target(bpy.context)
        if drawing is not None and repair_merged_handles(drawing):
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    except (KeyError, *DATA_IO_ERRORS) as exc:
        warn_once("quick_shape.automerge", "Quick Shape could not repair an automerged stroke", exc)


def _suspend_automerge(scene):
    """Turn Automerge off; returns the scene's name if it was on."""
    try:
        settings = scene.tool_settings
        if settings.use_gpencil_automerge_strokes:
            settings.use_gpencil_automerge_strokes = False
            return scene.name
    except DATA_ERRORS:
        pass
    return None


def _resume_automerge(scene_name):
    scene = bpy.data.scenes.get(scene_name) if scene_name else None
    if scene is not None:
        try:
            scene.tool_settings.use_gpencil_automerge_strokes = True
        except DATA_ERRORS:
            pass
    return None


def _schedule_apply(window, area, region, data, points, curve_type, kind, automerge=None):
    """Run the Quick Shape operator once the brush has finished the stroke.

    The brush finishes the hand-drawn stroke on release and pushes its own
    Undo step; the operator then replaces the stroke by the shape's own
    points, with its own Undo step and the Adjust Last Operation panel.
    """
    payload = json.dumps(data)

    def apply():
        _repair_after_automerge(window, _find_drawing(data))
        try:
            override = {"window": window}
            if area is not None and any(a == area for a in window.screen.areas):
                override.update(area=area, region=region)
            with bpy.context.temp_override(**override):
                # ``True``: register the call like a user action, so it gets
                # its own Undo step and the Adjust Last Operation panel.
                bpy.ops.bgp.gp_quick_shape_apply(
                    "EXEC_DEFAULT", True, points=points, curve_type=curve_type,
                    kind=kind, last_kind=kind, data=payload,
                )
        except DATA_IO_ERRORS as exc:
            warn_once("quick_shape.final", "Quick Shape could not simplify the stroke", exc)
        finally:
            _resume_automerge(automerge)
        return None

    bpy.app.timers.register(apply, first_interval=0.0)


classes = (BGP_OT_GPQuickShapeApply, BGP_OT_GPQuickShapeStroke, BGP_OT_GPQuickShapeFollow)


def _register_keymaps():
    _unregister_keymaps()
    window_manager = getattr(bpy.context, "window_manager", None)
    keyconfig = getattr(getattr(window_manager, "keyconfigs", None), "addon", None)
    if keyconfig is None:
        return False
    try:
        keymap = keyconfig.keymaps.new(name="Grease Pencil Brush Stroke", space_type="EMPTY", region_type="WINDOW")
        item = keymap.keymap_items.new(BGP_OT_GPQuickShapeStroke.bl_idname, "LEFTMOUSE", "PRESS", head=True)
        _ADDON_KEYMAPS.append((keymap, item))
        # Shift+click draws with the stroke stabilizer; Quick Shape works there too.
        item = keymap.keymap_items.new(BGP_OT_GPQuickShapeStroke.bl_idname, "LEFTMOUSE", "PRESS", shift=True, head=True)
        _ADDON_KEYMAPS.append((keymap, item))
        return True
    except DATA_ERRORS as exc:
        _unregister_keymaps()
        warn_once("quick_shape.keymap", "Could not register the Grease Pencil Quick Shape shortcut", exc)
        return False


def _unregister_keymaps():
    unregister_keymap_items(_ADDON_KEYMAPS)


# Header toggle: on the right of the Tool Header in Grease Pencil Draw mode
# (see header_icons: drawn first in the header when the Viewport is too
# narrow, so it never disappears), it switches the Quick Shape preference on
# and off.
HEADER_ICON = "GEOMETRY_SET"


def draw_quick_shape_toggle(layout, context):
    if str(getattr(context, "mode", "") or "") != "PAINT_GREASE_PENCIL":
        return False
    preferences = get_addon_preferences(context)
    if preferences is None or not hasattr(preferences, "gp_quick_shape_enabled"):
        return False
    layout.prop(preferences, "gp_quick_shape_enabled", text="", icon=HEADER_ICON)
    return True


def _register_header():
    _unregister_header()
    header_icons.add("quick_shape", draw_quick_shape_toggle, order=0)


def _unregister_header():
    header_icons.remove("quick_shape")
    # Earlier versions drew it with Header.prepend/append, in the tool header
    # or the main header.
    for name in ("VIEW3D_HT_tool_header", "VIEW3D_HT_header"):
        header = getattr(bpy.types, name, None)
        if header is None:
            continue
        for func in tuple(getattr(header.draw, "_draw_funcs", ()) or ()):
            if getattr(func, "__name__", "") == "draw_quick_shape_header":
                try:
                    header.remove(func)
                except (AttributeError, RuntimeError, ValueError):
                    pass


def register():
    register_classes(classes)
    _register_keymaps()
    _register_header()


def unregister():
    if _WATCHER is not None:
        _WATCHER.stop()
    _unregister_header()
    _unregister_keymaps()
    unregister_classes(classes)
