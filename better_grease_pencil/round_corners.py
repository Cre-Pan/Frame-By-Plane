"""Grease Pencil Round Corners: Ctrl+B in Edit Mode rounds the selected points.

Like Bevel for meshes: move the mouse away from the selection to round the
selected points of the strokes more, the mouse wheel sets the points of a
Round corner and C switches between Squircle and Round. The Adjust Last
Operation panel then changes Corner Type, Width and Corner Points.

The corner shapes are the ones Quick Shape uses for rectangles, polygons
and polylines. Every point attribute (radius, opacity, colors...) of the new
points is interpolated from the stroke, Bezier strokes keep their curves
(their segments are split exactly where a corner starts) and the ends of
open strokes are never rounded.
"""

from __future__ import annotations

from math import radians

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty
from bpy.types import Operator
from bpy_extras import view3d_utils
from mathutils import Vector
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once
from ._shared.keymaps import unregister_keymap_items
from ._shared.registration import register_classes, unregister_classes

from .quick_shape import (
    CORNER_TYPE_ITEMS,
    MAX_CORNER_POINTS,
    _HANDLE_ALIGN,
    _HANDLE_FREE,
    _attribute_value,
    _circle_blend,
    _corner_curve,
    _curve_point_range,
    _mix,
    selected_curves,
)

_ADDON_KEYMAPS = []
_HANDLE_NAMES = ("position", "handle_left", "handle_right", "handle_type_left", "handle_type_right")
# A corner reaches at most this share of a side whose other end is not
# rounded, and half of a side rounded at both ends.
_SIDE_LIMIT = 0.98
# Points turning less than this (degrees) already look smooth: rounding them
# would only multiply the points, 26 times over at every repeat.
_SMOOTH_TURN = 8.0
# Width change per pixel of mouse movement, as a share of the precision.
_PRECISION = 0.1


# -- reading and writing strokes ---------------------------------------------


def _bezier(p0, p1, p2, p3, t):
    s = 1.0 - t
    return p0 * (s * s * s) + p1 * (3.0 * s * s * t) + p2 * (3.0 * s * t * t) + p3 * (t * t * t)


def _split(p0, p1, p2, p3, t):
    """De Casteljau: the two halves of a cubic at ``t``."""
    a, b, c = p0.lerp(p1, t), p1.lerp(p2, t), p2.lerp(p3, t)
    d, e = a.lerp(b, t), b.lerp(c, t)
    f = d.lerp(e, t)
    return (p0, a, d, f), (f, e, c, p3)


def _sub_curve(controls, t0, t1):
    """Control points of the part of a cubic between ``t0`` and ``t1``."""
    if t0 > 0.0:
        controls = _split(*controls, t0)[1]
        t1 = (t1 - t0) / (1.0 - t0) if t0 < 1.0 else 1.0
    if t1 < 1.0:
        controls = _split(*controls, max(t1, 0.0))[0]
    return controls


def _param_at_distance(controls, distance, from_end):
    """Parameter of the point of a cubic at ``distance`` from one of its ends."""
    end = controls[3] if from_end else controls[0]
    low, high = 0.0, 1.0
    for _step in range(40):
        middle = (low + high) / 2.0
        t = 1.0 - middle if from_end else middle
        if (_bezier(*controls, t) - end).length < distance:
            low = middle
        else:
            high = middle
    middle = (low + high) / 2.0
    return 1.0 - middle if from_end else middle



def read_stroke(drawing, index):
    """Every point of a stroke with all its attributes, and the stroke's state."""
    attributes = drawing.attributes
    first, last = _curve_point_range(drawing, index)
    names = [a.name for a in attributes if a.domain == "POINT" and a.name not in _HANDLE_NAMES]
    bezier = int(drawing.strokes[index].curve_type) == 2 and attributes.get("handle_left") is not None
    points = []
    for i in range(first, last):
        position = Vector(attributes["position"].data[i].vector)
        point = {"position": position, "values": {}}
        if bezier:
            point["left"] = Vector(attributes["handle_left"].data[i].vector)
            point["right"] = Vector(attributes["handle_right"].data[i].vector)
            point["types"] = (
                attributes["handle_type_left"].data[i].value if attributes.get("handle_type_left") else _HANDLE_FREE,
                attributes["handle_type_right"].data[i].value if attributes.get("handle_type_right") else _HANDLE_FREE,
            )
        for name in names:
            field, value = _attribute_value(attributes[name].data[i])
            if field is not None:
                point["values"][name] = (field, value)
        points.append(point)
    return {"points": points, "bezier": bezier, "cyclic": bool(drawing.strokes[index].cyclic)}


def write_stroke(drawing, index, stroke):
    """Give stroke ``index`` exactly the points of ``stroke`` (from read_stroke)."""
    points = stroke["points"]
    first, last = _curve_point_range(drawing, index)
    if last - first != len(points):
        drawing.resize_strokes(sizes=[len(points)], indices=[index])
        first, _last = _curve_point_range(drawing, index)
    attributes = drawing.attributes
    for offset, point in enumerate(points):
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
        if stroke["bezier"]:
            attributes["handle_left"].data[i].vector = point["left"]
            attributes["handle_right"].data[i].vector = point["right"]
            if attributes.get("handle_type_left") is not None:
                attributes["handle_type_left"].data[i].value = point["types"][0]
                attributes["handle_type_right"].data[i].value = point["types"][1]
    drawing.tag_positions_changed()


def selected_points(drawing, index, stroke):
    """Indices of the stroke's selected points (all of them when the stroke
    is selected as a whole, or when nothing tracks the selection)."""
    attributes = drawing.attributes
    selection = attributes.get(".selection")
    count = len(stroke["points"])
    if selection is None:
        return set(range(count))
    if selection.domain == "CURVE":
        return set(range(count)) if selection.data[index].value else set()
    return {i for i, point in enumerate(stroke["points"]) if point["values"].get(".selection", ("value", False))[1]}


# -- rounding ----------------------------------------------------------------


def _segment(points, i, bezier):
    """Cubic control points of the segment from point ``i`` to the next."""
    a, b = points[i], points[(i + 1) % len(points)]
    if bezier:
        return (a["position"], a["right"], b["left"], b["position"])
    p0, p3 = a["position"], b["position"]
    return (p0, p0.lerp(p3, 1.0 / 3.0), p0.lerp(p3, 2.0 / 3.0), p3)


def _corner_points_3d(a, v, b, corner_type, corner_points, curve_type, circle=0.0):
    """Points inside the corner from ``a`` to ``b`` at ``v``, in 3D:
    [(point, tangent, handle length)]; None when the corner is straight."""
    x = a - v
    if x.length < 1.0e-9:
        return None
    x.normalize()
    side = b - v
    y = side - x * side.dot(x)
    if y.length < 1.0e-6 * max(side.length, 1.0e-9):
        return None
    y.normalize()

    def flat(p):
        d = p - v
        return (d.dot(x), d.dot(y))

    curve = _corner_curve(flat(a), (0.0, 0.0), flat(b), corner_type, corner_points, curve_type, circle)
    return [
        (v + x * p[0] + y * p[1], x * t[0] + y * t[1], length)
        for p, t, length in curve
    ]


def _turns(before, after):
    """Whether the path really turns where cubic ``before`` meets ``after``."""
    incoming = before[3] - (before[2] if (before[3] - before[2]).length > 1.0e-7 else before[0])
    outgoing = (after[1] if (after[1] - after[0]).length > 1.0e-7 else after[3]) - after[0]
    if incoming.length < 1.0e-9 or outgoing.length < 1.0e-9:
        return False
    return incoming.angle(outgoing) >= radians(_SMOOTH_TURN)


def round_stroke(stroke, corners, width, corner_type, corner_points):
    """``stroke`` (from read_stroke) with the points ``corners`` rounded.

    ``width`` is how far along each side a corner reaches, limited by the
    sides' length. Returns the new stroke, or None when nothing changes.
    """
    points = stroke["points"]
    count = len(points)
    cyclic = stroke["cyclic"]
    bezier = stroke["bezier"]
    curve_type = "BEZIER" if bezier else "POLY"
    if count < 3 or width <= 0.0:
        return None
    corners = {i for i in corners if cyclic or 0 < i < count - 1}
    segments = [_segment(points, i, bezier) for i in range(count if cyclic else count - 1)]
    corners = {i for i in corners if _turns(segments[(i - 1) % count], segments[i])}
    lengths = [(s[3] - s[0]).length for s in segments]
    # How far each corner reaches: the same along both its sides.
    reach = {}
    # How close each corner is to the most it can reach: Squircle corners
    # turn into circular arcs as they get there.
    fullness = {}
    for i in corners:
        before, after = (i - 1) % count, i % count
        if before >= len(segments) or after >= len(segments):
            continue
        limits = []
        for k, other in ((before, (i - 1) % count), (after, (i + 1) % count)):
            limits.append(lengths[k] * (0.5 if other in corners else _SIDE_LIMIT))
        limit = min(limits)
        distance = min(width, limit)
        if distance > 1.0e-7:
            reach[i] = distance
            fullness[i] = distance / max(limit, 1.0e-12)
    if not reach:
        return None
    # Parameters where each segment starts and ends once corners are cut.
    starts = [0.0] * len(segments)
    ends = [1.0] * len(segments)
    for i, distance in reach.items():
        k_after, k_before = i % count, (i - 1) % count
        starts[k_after] = _param_at_distance(segments[k_after], distance, from_end=False)
        ends[k_before] = _param_at_distance(segments[k_before], distance, from_end=True)
    pieces = [_sub_curve(segments[k], starts[k], ends[k]) for k in range(len(segments))]

    def values_between(i, j, t):
        a, b = points[i]["values"], points[j]["values"]
        return {name: (field, _mix(value, b.get(name, (field, value))[1], t)) for name, (field, value) in a.items()}

    def selected(values):
        values = dict(values)
        for name in list(values):
            if name.startswith(".selection"):
                field, _value = values[name]
                values[name] = (field, True)
        return values

    result = []
    for i in range(count):
        point = points[i]
        k_after, k_before = i, (i - 1) % count
        has_after = k_after < len(segments)
        has_before = cyclic or i > 0
        if i not in reach:
            new = dict(point)
            if bezier:
                new["left"] = pieces[k_before][2] if has_before else point["left"]
                new["right"] = pieces[k_after][1] if has_after else point["right"]
                types = list(point["types"])
                if has_before and (starts[k_before] > 0.0 or ends[k_before] < 1.0):
                    types[0] = _HANDLE_FREE
                if has_after and (starts[k_after] > 0.0 or ends[k_after] < 1.0):
                    types[1] = _HANDLE_FREE
                new["types"] = tuple(types)
            result.append(new)
            continue
        a = pieces[k_before][3]
        b = pieces[k_after][0]
        v = point["position"]
        inner = _corner_points_3d(a, v, b, corner_type, corner_points, curve_type, _circle_blend(fullness[i]))
        if inner is None:
            result.append(dict(point))
            continue
        previous, following = (i - 1) % count, (i + 1) % count
        t_before = reach[i] / max(lengths[k_before], 1.0e-9)
        t_after = reach[i] / max(lengths[k_after], 1.0e-9)
        start = {"position": a, "values": selected(values_between(i, previous, t_before))}
        finish = {"position": b, "values": selected(values_between(i, following, t_after))}
        middle = [{"position": p, "values": selected(point["values"])} for p, _t, _h in inner]
        if bezier:
            if inner:
                first_handle = inner[0][2] if corner_type == "ROUND" else (inner[0][0] - a).length / 3.0
                last_handle = inner[-1][2] if corner_type == "ROUND" else (inner[-1][0] - b).length / 3.0
                start["right"] = a + (v - a).normalized() * first_handle
                finish["left"] = b + (v - b).normalized() * last_handle
            else:
                start["right"] = a.lerp(b, 1.0 / 3.0)
                finish["left"] = b.lerp(a, 1.0 / 3.0)
            start["left"] = pieces[k_before][2]
            finish["right"] = pieces[k_after][1]
            start["types"] = finish["types"] = (_HANDLE_FREE, _HANDLE_FREE)
            for new, (p, tangent, handle) in zip(middle, inner):
                new["left"] = p - tangent * handle
                new["right"] = p + tangent * handle
                new["types"] = (_HANDLE_ALIGN, _HANDLE_ALIGN)
        result.extend([start] + middle + [finish])
    # Two corners meeting in the middle of a side share their point.
    merged = []
    for point in result:
        if merged and (merged[-1]["position"] - point["position"]).length < 1.0e-7:
            last = merged[-1]
            if bezier:
                last["right"] = point["right"]
                last["types"] = (last["types"][0], point["types"][1])
            continue
        merged.append(point)
    if cyclic and len(merged) > 1 and (merged[0]["position"] - merged[-1]["position"]).length < 1.0e-7:
        last = merged.pop()
        if bezier:
            merged[0]["left"] = last["left"]
            merged[0]["types"] = (last["types"][0], merged[0]["types"][1])
    return {"points": merged, "bezier": bezier, "cyclic": cyclic}


# -- operator ----------------------------------------------------------------


def _editable_drawings(context):
    obj = context.active_object
    if obj is None or obj.type != "GREASEPENCIL":
        return []
    result = []
    for layer in obj.data.layers:
        if layer.lock or layer.hide:
            continue
        frame = layer.current_frame()
        if frame is None or frame.drawing is None:
            continue
        result.append((layer, frame.drawing))
    return result


class BGP_OT_GPRoundCorners(Operator):
    """Round the selected points of the strokes, like Bevel does for mesh vertices"""

    bl_idname = "bgp.round_corners"
    bl_label = "Round Corners"
    bl_options = {"REGISTER", "UNDO", "BLOCKING"}

    width: FloatProperty(
        name="Width",
        description="How far along each side the rounded corner reaches",
        default=0.0,
        min=0.0,
        soft_max=10.0,
        subtype="DISTANCE",
        unit="LENGTH",
    )
    corner_type: EnumProperty(
        name="Corner Type",
        description="How the corners are rounded",
        items=CORNER_TYPE_ITEMS,
        default="SQUIRCLE",
    )
    corner_points: IntProperty(
        name="Corner Points",
        description="Points inside each round corner. With 0 the corner is cut with a straight line, like a bevel",
        default=4,
        min=0,
        max=MAX_CORNER_POINTS,
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == "GREASEPENCIL" and str(context.mode) == "EDIT_GREASE_PENCIL"

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(self, "corner_type")
        layout.prop(self, "width")
        if self.corner_type == "ROUND":
            layout.prop(self, "corner_points")

    # Original strokes: [(drawing, index, stroke, corners)]
    def _collect(self, context):
        targets = []
        for _layer, drawing in _editable_drawings(context):
            # Only the strokes with a selected point are read in full: reading
            # every point of every stroke takes seconds on a busy drawing.
            candidates = selected_curves(drawing)
            if candidates is None:
                candidates = range(len(drawing.strokes))
            for index in sorted(candidates):
                stroke = read_stroke(drawing, index)
                corners = selected_points(drawing, index, stroke)
                if corners and len(stroke["points"]) >= 3:
                    targets.append((drawing, index, stroke, corners))
        return targets

    def _apply(self, targets, restore=False):
        """Round ``targets``; ``restore`` undoes an earlier width of the same drag."""
        changed = 0
        for drawing, index, stroke, corners in targets:
            rounded = round_stroke(stroke, corners, self.width, self.corner_type, self.corner_points)
            if rounded is not None:
                write_stroke(drawing, index, rounded)
                changed += 1
            elif restore:
                write_stroke(drawing, index, stroke)
        return changed

    def execute(self, context):
        try:
            targets = self._collect(context)
            if not targets:
                self.report({"WARNING"}, "Select points of a stroke to round")
                return {"CANCELLED"}
            self._apply(targets)
        except DATA_ERRORS as exc:
            warn_once("round_corners.execute", "Round Corners could not change the strokes", exc)
            return {"CANCELLED"}
        return {"FINISHED"}

    def invoke(self, context, event):
        if context.area is None or context.area.type != "VIEW_3D" or context.region_data is None:
            return self.execute(context)
        try:
            self._targets = self._collect(context)
        except DATA_ERRORS as exc:
            warn_once("round_corners.invoke", "Round Corners could not read the strokes", exc)
            return {"CANCELLED"}
        if not self._targets:
            self.report({"WARNING"}, "Select points of a stroke to round")
            return {"CANCELLED"}
        obj = context.active_object
        region, rv3d = context.region, context.region_data
        world = [
            obj.matrix_world @ stroke["points"][i]["position"]
            for _drawing, _index, stroke, corners in self._targets for i in corners
        ]
        center = sum(world, Vector()) / len(world)
        pivot = view3d_utils.location_3d_to_region_2d(region, rv3d, center)
        self._pivot = Vector(pivot) if pivot is not None else Vector((region.width / 2.0, region.height / 2.0))
        # Layer units per pixel at the selection's depth.
        a = view3d_utils.region_2d_to_location_3d(region, rv3d, self._pivot, center)
        b = view3d_utils.region_2d_to_location_3d(region, rv3d, self._pivot + Vector((1.0, 0.0)), center)
        scale = max(obj.matrix_world.to_scale()) or 1.0
        self._unit = max((b - a).length / scale, 1.0e-9)
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._last_distance = (mouse - self._pivot).length
        self.width = 0.0
        self._area = context.area
        self._update(context)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _update(self, context):
        try:
            self._apply(self._targets, restore=True)
        except DATA_ERRORS as exc:
            warn_once("round_corners.modal", "Round Corners could not change the strokes", exc)
        tip = bpy.app.translations.pgettext_iface
        text = "{}: {} · {} {:.3f}".format(tip("Round Corners"), tip(self.corner_type.title()), tip("Width"), self.width)
        if self.corner_type == "ROUND":
            text += " · {} {}".format(self.corner_points, tip("Points"))
        text += " · " + tip("Wheel: points, C: corner type, Shift: precise")
        self._area.header_text_set(text)
        self._area.tag_redraw()

    def _restore(self):
        for drawing, index, stroke, _corners in self._targets:
            try:
                write_stroke(drawing, index, stroke)
            except DATA_ERRORS:
                pass

    def modal(self, context, event):
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            mouse = Vector((event.mouse_region_x, event.mouse_region_y))
            distance = (mouse - self._pivot).length
            step = (distance - self._last_distance) * self._unit
            self._last_distance = distance
            self.width = max(0.0, self.width + step * (_PRECISION if event.shift else 1.0))
            self._update(context)
            return {"RUNNING_MODAL"}
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE", "NUMPAD_PLUS", "NUMPAD_MINUS"} and event.value == "PRESS":
            up = event.type in {"WHEELUPMOUSE", "NUMPAD_PLUS"}
            if self.corner_type != "ROUND":
                self.corner_type = "ROUND"
            else:
                self.corner_points = max(0, min(MAX_CORNER_POINTS, self.corner_points + (1 if up else -1)))
            self._update(context)
            return {"RUNNING_MODAL"}
        if event.type == "C" and event.value == "PRESS":
            self.corner_type = "ROUND" if self.corner_type == "SQUIRCLE" else "SQUIRCLE"
            self._update(context)
            return {"RUNNING_MODAL"}
        if event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE"} and event.value == "PRESS":
            self._area.header_text_set(None)
            return {"FINISHED"}
        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            self._restore()
            self._area.header_text_set(None)
            self._area.tag_redraw()
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}


def draw_menu(self, _context):
    self.layout.operator(BGP_OT_GPRoundCorners.bl_idname, icon="MOD_BEVEL")


classes = (BGP_OT_GPRoundCorners,)
_MENUS = ("VIEW3D_MT_edit_greasepencil_point", "VIEW3D_MT_greasepencil_edit_context_menu")


def _register_keymaps():
    _unregister_keymaps()
    window_manager = getattr(bpy.context, "window_manager", None)
    keyconfig = getattr(getattr(window_manager, "keyconfigs", None), "addon", None)
    if keyconfig is None:
        return
    try:
        keymap = keyconfig.keymaps.new(name="Grease Pencil Edit Mode", space_type="EMPTY", region_type="WINDOW")
        item = keymap.keymap_items.new(BGP_OT_GPRoundCorners.bl_idname, "B", "PRESS", ctrl=True)
        _ADDON_KEYMAPS.append((keymap, item))
    except DATA_ERRORS as exc:
        _unregister_keymaps()
        warn_once("round_corners.keymap", "Could not register the Round Corners shortcut", exc)


def _unregister_keymaps():
    unregister_keymap_items(_ADDON_KEYMAPS)


def register():
    register_classes(classes)
    _register_keymaps()
    for name in _MENUS:
        menu = getattr(bpy.types, name, None)
        if menu is not None:
            menu.append(draw_menu)


def unregister():
    for name in _MENUS:
        menu = getattr(bpy.types, name, None)
        if menu is not None:
            try:
                menu.remove(draw_menu)
            except (AttributeError, RuntimeError, ValueError):
                pass
    _unregister_keymaps()
    unregister_classes(classes)
