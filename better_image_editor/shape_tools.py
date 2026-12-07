"""Shape tools for the Image Editor in Paint mode.

Line, Arrow, Arc, Rectangle, Ellipse, Polygon and Star are drawn by
dragging, as in Grease Pencil Draw mode: Shift for precision, Ctrl to snap
(angles, squares and circles), Alt to draw from the center (Arc: flips it),
the mouse wheel for sides and points. Quick Shape draws free hand: keep the
cursor still for a moment while the button is held and the line becomes the
line, arc, ellipse, rectangle or polygon it looks like (the wheel then picks
another reading), released without a pause it stays free hand.

Shapes are painted into the image's pixels with anti-aliasing, outline in
the brush color and optional fill, and one Ctrl+Z takes each back. The
geometry comes from the Grease Pencil shape tools and Quick Shape, so both
editors draw the same shapes.
"""

from __future__ import annotations

import math
import os
import time

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty
from bpy.types import Operator, PropertyGroup, WorkSpaceTool

from ._shared import shape_recognition as quick
from ._shared import shape_geometry as gp_shapes
from . import editing
from . import raster
from ._shared.shape_recognition import CORNER_TYPE_ITEMS, MAX_CORNER_POINTS
from .preferences import quick_shape_settings
from ._shared.registration import register_classes, unregister_classes
from ._shared.errors import DATA_ERRORS
from ._shared.log import warn_once

LINE, ARROW, ARC = "LINE", "ARROW", "ARC"
RECT, ELLIPSE, POLYGON, STAR = "RECT", "ELLIPSE", "POLYGON", "STAR"
QUICK = "QUICK"
KINDS = (LINE, ARROW, ARC, RECT, ELLIPSE, POLYGON, STAR, QUICK)
KIND_ITEMS = tuple((kind, kind.title(), "") for kind in KINDS)
LINE_KINDS = frozenset({LINE, ARROW, ARC})
BOX_KINDS = frozenset({RECT, ELLIPSE, POLYGON, STAR})
CORNER_KINDS = frozenset({RECT, POLYGON, STAR})

ICON_DIR = os.path.join(os.path.dirname(__file__), "icons", "tools")
_CLICK_PX = 4.0
_PRECISION = 0.25
# Region pixels between two outline points when a curve is flattened.
_FLATTEN_STEP_PX = 2.0
_MAX_SEGMENT_STEPS = 256
_MOVE_EVENTS = frozenset({"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"})


# -- settings ------------------------------------------------------------------------


class BIE_ImageShapeToolSettings(PropertyGroup):
    stroke: BoolProperty(
        name="Outline", description="Paint the outline of the shape with the brush color", default=True,
    )
    line_width: FloatProperty(
        name="Width", description="Width of the outline, in image pixels",
        default=6.0, min=0.1, soft_max=200.0, max=4000.0, subtype="PIXEL", precision=1,
    )
    fill: BoolProperty(
        name="Fill", description="Fill closed shapes with the fill color", default=False,
    )
    fill_color: FloatVectorProperty(
        name="Fill Color", description="Color that fills closed shapes",
        size=3, subtype="COLOR", min=0.0, soft_max=1.0, default=(1.0, 1.0, 1.0),
    )
    opacity: FloatProperty(
        name="Opacity", description="Opacity of the shape", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
    )
    erase: BoolProperty(
        name="Erase", description="The shape erases the image (makes it transparent) instead of painting it",
        default=False,
    )
    sides: IntProperty(name="Sides", description="Sides of the polygon", default=5, min=3, max=64)
    star_points: IntProperty(name="Points", description="Points of the star", default=5, min=3, max=64)
    inner_radius: FloatProperty(
        name="Inner Radius", description="Inner radius of the star, as a share of the outer radius",
        default=0.5, min=0.05, max=1.0, subtype="FACTOR",
    )
    arc_angle: FloatProperty(
        name="Angle", description="How much of a circle the arc covers",
        default=math.radians(90.0), min=math.radians(5.0), max=math.radians(350.0), subtype="ANGLE",
    )
    head_size: FloatProperty(
        name="Head", description="Length of the arrow head, in image pixels",
        default=40.0, min=1.0, soft_max=500.0, subtype="PIXEL",
    )
    bend: FloatProperty(
        name="Bend", description="How much the line or the arrow bends: the height of its middle, as a share of half its length",
        default=0.0, min=-4.0, max=4.0, soft_min=-1.0, soft_max=1.0,
    )
    corner_type: EnumProperty(
        name="Corner Type", description="How the corners are rounded", items=CORNER_TYPE_ITEMS, default="SQUIRCLE",
    )
    roundness: FloatProperty(
        name="Roundness", description="How much the corners are rounded: 0 keeps them sharp, 1 rounds them until they touch",
        default=0.0, min=0.0, max=1.0, subtype="FACTOR",
    )
    corner_points: IntProperty(
        name="Corner Points", description="Points inside each round corner. With 0 the corner is cut with a straight line",
        default=4, min=0, max=MAX_CORNER_POINTS,
    )


def tool_settings(context):
    return getattr(context.scene, "bie_image_shape_tool", None)


def settings_params(settings, kind):
    """Parameters of ``gp_shape_tools.shape_strokes_2d`` from the settings
    (sizes in image pixels)."""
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
        params["points"] = 24
    elif kind == ARC:
        params["angle"] = settings.arc_angle
        params["points"] = 8
    elif kind == ARROW:
        params["head"] = settings.head_size
    if kind in (LINE, ARROW):
        params["bend"] = settings.bend
    return params


# -- geometry ----------------------------------------------------------------------


def _straight(a, b):
    """Whether the Bezier segment from knot ``a`` to knot ``b`` is a straight line."""
    p0, p1, p2, p3 = a[1], a[2], b[0], b[1]
    dx, dy = p3[0] - p0[0], p3[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 1.0e-9:
        return math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 1.0e-6 and math.hypot(p2[0] - p0[0], p2[1] - p0[1]) < 1.0e-6
    for p in (p1, p2):
        if abs((p[0] - p0[0]) * dy - (p[1] - p0[1]) * dx) / length > 1.0e-3 * max(length, 1.0):
            return False
    return True


def flatten_knots(knots, cyclic, step=_FLATTEN_STEP_PX):
    """Points along Bezier knots ((left, point, right) handles): straight
    segments keep only their ends, curves get a point every ``step``."""
    if not knots:
        return []
    segments = [(knots[i], knots[i + 1]) for i in range(len(knots) - 1)]
    if cyclic and len(knots) > 1:
        segments.append((knots[-1], knots[0]))
    points = [tuple(knots[0][1])]
    for a, b in segments:
        if _straight(a, b):
            points.append(tuple(b[1]))
            continue
        hull = (
            math.hypot(a[2][0] - a[1][0], a[2][1] - a[1][1])
            + math.hypot(b[0][0] - a[2][0], b[0][1] - a[2][1])
            + math.hypot(b[1][0] - b[0][0], b[1][1] - b[0][1])
        )
        steps = max(2, min(_MAX_SEGMENT_STEPS, int(math.ceil(hull / max(step, 0.1)))))
        for i in range(1, steps + 1):
            points.append(quick._bezier(a[1], a[2], b[0], b[1], i / steps))
    if cyclic and len(points) > 2 and math.hypot(points[-1][0] - points[0][0], points[-1][1] - points[0][1]) < 1.0e-6:
        points.pop()
    return points


def _transform_knots(knots, center, u):
    v = (-u[1], u[0])

    def at(p):
        return (center[0] + u[0] * p[0] + v[0] * p[1], center[1] + u[1] * p[0] + v[1] * p[1])

    return [(at(left), at(point), at(right)) for left, point, right in knots]


def shape_outlines(kind, params, center, u, step=_FLATTEN_STEP_PX):
    """[(points, closed)] of a shape in image pixels: its center and x axis
    ``u`` (unit), sizes in ``params`` (rx, ry: half sizes)."""
    result = []
    for knots, cyclic, _types in gp_shapes.shape_strokes_2d(kind, params):
        placed = _transform_knots(knots, center, u)
        points = flatten_knots(placed, cyclic, step)
        if len(points) >= 2:
            result.append((points, bool(cyclic)))
    return result


def quick_outlines(shape, mapping, step=_FLATTEN_STEP_PX):
    """[(points, closed)] in image pixels of a Quick Shape (region pixels)."""
    knots, cyclic, _types = quick.shape_knots(shape)
    points = flatten_knots(knots, cyclic, step * max(mapping.scale, 1.0e-6))
    pixels = [mapping.to_pixel(x, y) for x, y in points]
    return [(pixels, bool(cyclic))] if len(pixels) >= 2 else []


def paint_outlines(image, pixels, outlines, settings, stroke_color, fill_color):
    """Paint ``outlines`` ([(points, closed)] in image pixels) into ``pixels``.
    Returns the box changed, or None."""
    width, height = image.size
    line_width = float(settings.line_width) if settings.stroke else 0.0
    paths = [points for points, _closed in outlines]
    box = raster.bounds(paths, line_width / 2.0 + 2.0, width, height)
    if box is None:
        return None
    closed_paths = [points for points, closed in outlines if closed and len(points) >= 3]
    if not settings.stroke and not (settings.fill and closed_paths):
        return None
    mode = "ERASE" if settings.erase else "MIX"
    premultiplied = editing.premultiplied(image)
    if settings.fill and closed_paths:
        coverage = raster.fill_coverage(closed_paths, box)
        raster.blend(pixels, box, coverage, fill_color, settings.opacity, mode, premultiplied)
    if settings.stroke:
        coverage = raster.stroke_coverage(paths, [closed for _points, closed in outlines], line_width, box)
        raster.blend(pixels, box, coverage, stroke_color, settings.opacity, mode, premultiplied)
    return box


# -- operator -------------------------------------------------------------------------

_PREVIEW = {}
# What the last shape painted was (Quick Shape: the shape it became, or
# "FREE" for a free hand line). Read by the tests.
LAST_RESULT = {}


def _draw_preview(context):
    operator = _PREVIEW.get("operator")
    if operator is None:
        return
    try:
        operator.draw_preview(context)
    except ReferenceError:
        _PREVIEW.clear()


class BIE_OT_ImageShapeDraw(Operator):
    """Paint a shape into the image: drag to draw it"""

    bl_idname = "bie.image_shape_draw"
    bl_label = "Paint Shape"
    bl_options = {"BLOCKING"}

    kind: EnumProperty(name="Shape", items=KIND_ITEMS, default=RECT, options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return editing.paint_image(context) is not None and context.region is not None and context.region.type == "WINDOW"

    def invoke(self, context, event):
        image = editing.paint_image(context)
        settings = tool_settings(context)
        if image is None or settings is None:
            return {"CANCELLED"}
        if not settings.stroke and not settings.fill:
            self.report({"WARNING"}, "Turn on Outline or Fill to paint the shape")
            return {"CANCELLED"}
        self._image_name = image.name
        self._mapping = editing.ViewMapping(context.region, image)
        mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        self._start_region = mouse
        self._cursor = mouse
        self._last_mouse = mouse
        self._start = self._mapping.to_pixel(*mouse)
        self._current = self._start
        self._moved = False
        self._outlines = []
        self._snap = quick_shape_settings(context)[2]
        # Quick Shape: the free hand path (region pixels) and the shape it became.
        self._path = [mouse]
        self._still_since = time.monotonic()
        self._still_at = mouse
        self._started = time.monotonic()
        self._shape = None
        self._shapes = []
        self._shape_index = 0
        self._timer = None
        if self.kind == QUICK:
            self._hold = quick_shape_settings(context)[1]
            self._timer = context.window_manager.event_timer_add(quick.TIMER_STEP_SECONDS, window=context.window)
        self._ctrl = bool(event.ctrl or event.oskey)
        self._alt = bool(event.alt)
        _PREVIEW["operator"] = self
        editing.add_overlay(_draw_preview)
        context.window_manager.modal_handler_add(self)
        self._header(context)
        self._update()
        return {"RUNNING_MODAL"}

    # -- shape from the gesture

    def _params(self):
        settings = tool_settings(bpy.context)
        return settings_params(settings, self.kind) if settings is not None else {}

    def _update(self):
        start, end = self._start, self._current
        kind = self.kind
        step = _FLATTEN_STEP_PX / max(self._mapping.scale, 1.0e-6)
        if kind == QUICK:
            if self._shape is not None:
                self._outlines = quick_outlines(self._current_shape(), self._mapping)
            else:
                pixels = [self._mapping.to_pixel(x, y) for x, y in self._path]
                closed = len(self._path) >= 8 and quick.is_closed_path(self._path)
                self._outlines = [(pixels, closed)] if len(pixels) >= 2 else []
            return
        params = self._params()
        if kind in LINE_KINDS:
            if self._ctrl:
                end = quick.snap_screen_angle(start, end, self._snap)
            dx, dy = end[0] - start[0], end[1] - start[1]
            length = math.hypot(dx, dy)
            if length < 1.0e-9:
                self._outlines = []
                return
            u = (dx / length, dy / length)
            if kind == ARC and self._alt:
                u = (-u[0], -u[1])
            params["rx"] = params["ry"] = length / 2.0
            center = ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
            self._outlines = shape_outlines(kind, params, center, u, step)
            return
        dx, dy = end[0] - start[0], end[1] - start[1]
        if self._ctrl:
            size = max(abs(dx), abs(dy))
            dx, dy = math.copysign(size, dx or 1.0), math.copysign(size, dy or 1.0)
        if self._alt:
            center = start
            params["rx"], params["ry"] = abs(dx), abs(dy)
        else:
            center = (start[0] + dx / 2.0, start[1] + dy / 2.0)
            params["rx"], params["ry"] = abs(dx) / 2.0, abs(dy) / 2.0
        if params["rx"] < 1.0e-6 or params["ry"] < 1.0e-6:
            self._outlines = []
            return
        self._outlines = shape_outlines(kind, params, center, (1.0, 0.0), step)

    def _current_shape(self):
        shape = self._shapes[self._shape_index]
        anchor = quick.shape_anchor(shape)
        reference = (self._reference[0] - anchor[0], self._reference[1] - anchor[1])
        current = (self._cursor[0] - anchor[0], self._cursor[1] - anchor[1])
        reference_length = math.hypot(*reference)
        if reference_length < 2.0 or math.hypot(*current) < 1.0:
            angle, scale = 0.0, 1.0
        else:
            angle = math.atan2(current[1], current[0]) - math.atan2(reference[1], reference[0])
            scale = math.hypot(*current) / reference_length
        return quick.transform_shape(shape, angle, scale, self._snap if self._ctrl else 0.0)

    def _recognize(self):
        path = []
        for point in self._path:
            if not path or math.hypot(point[0] - path[-1][0], point[1] - path[-1][1]) >= 1.0:
                path.append(point)
        shapes = quick.recognize_shapes(path) if len(path) >= 2 else []
        if not shapes:
            return False
        self._shapes = shapes
        self._shape_index = 0
        self._shape = shapes[0]
        self._reference = self._cursor
        return True

    # -- events

    def _header(self, context):
        tip = bpy.app.translations.pgettext_iface
        if self.kind == QUICK:
            if self._shape is None:
                text = tip("Keep the cursor still to make a shape, release to keep the free hand line, Esc: cancel")
            else:
                text = tip("Wheel: other shape, Ctrl: snap, Shift: precise, Esc: cancel")
        else:
            text = tip("Wheel: sides/points, Shift: precise, Ctrl: snap, Alt: from center, Esc: cancel")
        context.area.header_text_set(text)

    def _move(self, event):
        mouse = (float(event.mouse_region_x), float(event.mouse_region_y))
        factor = _PRECISION if event.shift else 1.0
        self._cursor = (
            self._cursor[0] + (mouse[0] - self._last_mouse[0]) * factor,
            self._cursor[1] + (mouse[1] - self._last_mouse[1]) * factor,
        )
        self._last_mouse = mouse
        self._current = self._mapping.to_pixel(*self._cursor)
        if math.hypot(self._cursor[0] - self._start_region[0], self._cursor[1] - self._start_region[1]) > _CLICK_PX:
            self._moved = True
        if self.kind == QUICK and self._shape is None:
            self._path.append(self._cursor)
            if math.hypot(self._cursor[0] - self._still_at[0], self._cursor[1] - self._still_at[1]) > quick.HOLD_TOLERANCE_PX:
                self._still_at = self._cursor
                self._still_since = time.monotonic()

    def _wheel(self, up):
        step = 1 if up else -1
        if self.kind == QUICK:
            if self._shapes:
                self._shape_index = (self._shape_index + step) % len(self._shapes)
            return
        settings = tool_settings(bpy.context)
        if settings is None:
            return
        if self.kind == POLYGON:
            settings.sides = max(3, settings.sides + step)
        elif self.kind == STAR:
            settings.star_points = max(3, settings.star_points + step)
        elif self.kind in (RECT,) and settings.corner_type == "ROUND":
            settings.corner_points = max(0, min(MAX_CORNER_POINTS, settings.corner_points + step))

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except (*DATA_ERRORS, ValueError, TypeError) as exc:
            warn_once("image_shape_tools.modal", "The shape tool stopped", exc)
            return self._end(context, {"CANCELLED"})

    def _modal(self, context, event):
        if editing.paint_image(context) is None or bpy.data.images.get(self._image_name) is None:
            return self._end(context, {"CANCELLED"})
        self._ctrl = bool(event.ctrl or event.oskey)
        self._alt = bool(event.alt)
        kind = event.type
        if kind in _MOVE_EVENTS:
            self._move(event)
        elif kind == "TIMER":
            if (
                self.kind == QUICK and self._shape is None and self._moved
                and time.monotonic() - self._started <= quick.DETECTION_WINDOW_SECONDS
                and time.monotonic() - self._still_since >= self._hold
            ):
                if self._recognize():
                    self._header(context)
                    self._update()
                    context.area.tag_redraw()
                else:
                    # Not a shape: stays free hand until the cursor moves on.
                    self._still_since = time.monotonic() + 3600.0
            return {"PASS_THROUGH"}
        elif kind in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"} and event.value == "PRESS":
            self._wheel(kind == "WHEELUPMOUSE")
        elif kind in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            return self._end(context, {"CANCELLED"})
        elif kind == "LEFTMOUSE" and event.value == "RELEASE":
            self._update()
            if not self._moved:
                return self._end(context, {"CANCELLED"})
            return self._end(context, self._commit(context))
        elif kind in {"LEFT_SHIFT", "RIGHT_SHIFT", "LEFT_CTRL", "RIGHT_CTRL", "LEFT_ALT", "RIGHT_ALT", "OSKEY"}:
            pass
        else:
            return {"RUNNING_MODAL"}
        self._update()
        context.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def _commit(self, context):
        image = editing.paint_image(context)
        settings = tool_settings(context)
        if image is None or settings is None or not self._outlines:
            return {"CANCELLED"}
        width, height = image.size
        paths = [points for points, _closed in self._outlines]
        has_fill = settings.fill and any(closed and len(points) >= 3 for points, closed in self._outlines)
        if raster.bounds(paths, settings.line_width, width, height) is None or not (settings.stroke or has_fill):
            return {"CANCELLED"}
        edit = editing.PixelEdit(context, image)
        if not edit.begin():
            return {"CANCELLED"}
        stroke_color = editing.color_for_image(image, editing.brush_color(context))
        fill_color = editing.color_for_image(image, settings.fill_color)
        box = paint_outlines(image, edit.pixels, self._outlines, settings, stroke_color, fill_color)
        if box is None:
            return {"CANCELLED"}
        edit.commit()
        LAST_RESULT.clear()
        LAST_RESULT.update(kind=self.kind, shape=(self._current_shape()["kind"] if self._shape is not None else "FREE") if self.kind == QUICK else self.kind)
        return {"FINISHED"}

    def _end(self, context, result):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        if _PREVIEW.get("operator") is self:
            _PREVIEW.clear()
        editing.remove_overlay(_draw_preview)
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()
        return result

    def draw_preview(self, context):
        if not self._outlines:
            return
        settings = tool_settings(context)
        mapping = self._mapping
        regions = [([mapping.to_region(x, y) for x, y in points], closed) for points, closed in self._outlines]
        opacity = float(settings.opacity) if settings is not None else 1.0
        if settings is not None and settings.erase:
            line, fill = (1.0, 0.25, 0.25, 0.9), (1.0, 0.25, 0.25, 0.25)
        else:
            line = tuple(editing.raster.linear_to_srgb(c) for c in editing.brush_color(context)) + (opacity,)
            fill_rgb = settings.fill_color if settings is not None else (1.0, 1.0, 1.0)
            fill = tuple(editing.raster.linear_to_srgb(c) for c in fill_rgb) + (opacity * 0.85,)
        if settings is not None and settings.fill:
            editing.draw_fill([points for points, closed in regions if closed], fill)
        if settings is None or settings.stroke or self.kind == QUICK:
            width = float(settings.line_width) * mapping.scale if settings is not None and settings.stroke else 1.0
            for points, closed in regions:
                editing.draw_lines(points, line, max(1.0, min(width, 400.0)), closed)


# -- toolbar ---------------------------------------------------------------------------


def draw_tool_settings(context, layout, kind):
    """Tool Header: colors, outline width, fill, opacity, erase, then the
    shape's own settings."""
    settings = tool_settings(context)
    if settings is None:
        return
    owner = editing.color_owner(context)
    row = layout.row(align=True)
    row.prop(settings, "stroke", text="", icon="MOD_OUTLINE")
    if owner is not None:
        sub = row.row(align=True)
        sub.active = settings.stroke
        sub.prop(owner, "color", text="")
    sub = row.row(align=True)
    sub.active = settings.stroke
    sub.prop(settings, "line_width")
    row = layout.row(align=True)
    row.prop(settings, "fill", text="", icon="SNAP_FACE")
    sub = row.row(align=True)
    sub.active = settings.fill
    sub.prop(settings, "fill_color", text="")
    layout.prop(settings, "opacity", slider=True)
    layout.prop(settings, "erase", toggle=True)
    row = layout.row(align=True)
    if kind == POLYGON:
        row.prop(settings, "sides")
    elif kind == STAR:
        row.prop(settings, "star_points")
        row.prop(settings, "inner_radius", text="Inner", slider=True)
    elif kind == ARC:
        row.prop(settings, "arc_angle", text="")
    elif kind == ARROW:
        row.prop(settings, "head_size")
    if kind in (LINE, ARROW):
        row.prop(settings, "bend", slider=True)
    if kind in CORNER_KINDS:
        row = layout.row(align=True)
        sub = row.row(align=True)
        sub.ui_units_x = 4.5
        sub.prop(settings, "corner_type", text="")
        row.prop(settings, "roundness", slider=True)
        if settings.corner_type == "ROUND":
            row.prop(settings, "corner_points", text="")


_TOOL_INFO = (
    (LINE, "line", "Line", "Paint a straight line. Ctrl snaps its angle"),
    (ARROW, "arrow", "Arrow", "Paint an arrow. Ctrl snaps its angle"),
    (ARC, "arc", "Arc", "Paint an arc from start to end. Alt flips it, Ctrl snaps its angle"),
    (RECT, "rectangle", "Rectangle", "Paint a rectangle. Ctrl makes a square, Alt paints from the center"),
    (ELLIPSE, "ellipse", "Ellipse", "Paint an ellipse. Ctrl makes a circle, Alt paints from the center"),
    (POLYGON, "polygon", "Polygon", "Paint a polygon; the mouse wheel sets its sides"),
    (STAR, "star", "Star", "Paint a star; the mouse wheel sets its points"),
    (QUICK, "smooth", "Quick Shape", "Draw free hand; keep the cursor still a moment and the line becomes a clean shape"),
)

TOOL_IDS = {kind: "bie.image_shape_" + kind.lower() for kind, _icon, _label, _description in _TOOL_INFO}


def _make_tool(kind, icon, label, description):
    def draw_settings(context, layout, _tool):
        draw_tool_settings(context, layout, kind)

    keymap = tuple(
        (BIE_OT_ImageShapeDraw.bl_idname, dict({"type": "LEFTMOUSE", "value": "PRESS"}, **modifier), {"properties": [("kind", kind)]})
        for modifier in ({}, {"shift": True}, {"ctrl": True}, {"alt": True}, {"ctrl": True, "alt": True}, {"shift": True, "ctrl": True})
    )
    attributes = {
        "bl_space_type": "IMAGE_EDITOR",
        "bl_context_mode": "PAINT",
        "bl_idname": TOOL_IDS[kind],
        "bl_label": label,
        "bl_description": description,
        "bl_icon": os.path.join(ICON_DIR, "ops.bie.shape_" + icon),
        "bl_widget": None,
        "bl_cursor": "CROSSHAIR",
        "bl_keymap": keymap,
        "draw_settings": staticmethod(draw_settings),
    }
    return type("BIE_TOOL_ImageShape" + kind.title(), (WorkSpaceTool,), attributes)


TOOLS = tuple(_make_tool(*info) for info in _TOOL_INFO)
# Toolbar groups: lines, closed shapes, Quick Shape.
_GROUPS = ((0, 1, 2), (3, 4, 5, 6), (7,))
_REGISTERED_TOOLS = []
TOOLBAR_ANCHOR = "bie.image_select_box"


def _register_tools(after):
    previous = after
    for number, group in enumerate(_GROUPS):
        group_head = previous
        for position, index in enumerate(group):
            tool = TOOLS[index]
            try:
                if position == 0:
                    bpy.utils.register_tool(tool, after={previous}, separator=number == 0, group=True)
                    group_head = tool.bl_idname
                else:
                    bpy.utils.register_tool(tool, after={group_head})
                _REGISTERED_TOOLS.append(tool)
            except (ValueError, RuntimeError, *DATA_ERRORS) as exc:
                warn_once("image_shape_tools.tool." + tool.bl_idname, "Could not add an Image Editor shape tool", exc)
        previous = group_head
    return previous


def _unregister_tools():
    while _REGISTERED_TOOLS:
        tool = _REGISTERED_TOOLS.pop()
        try:
            bpy.utils.unregister_tool(tool)
        except (ValueError, RuntimeError, *DATA_ERRORS):
            pass


classes = (BIE_ImageShapeToolSettings, BIE_OT_ImageShapeDraw)


def register():
    register_classes(classes)
    bpy.types.Scene.bie_image_shape_tool = PointerProperty(type=BIE_ImageShapeToolSettings)
    if not bpy.app.background:
        # After the selection tools when they are in the toolbar.
        _register_tools(TOOLBAR_ANCHOR)


def unregister():
    _unregister_tools()
    _PREVIEW.clear()
    try:
        del bpy.types.Scene.bie_image_shape_tool
    except AttributeError:
        pass
    unregister_classes(classes)
