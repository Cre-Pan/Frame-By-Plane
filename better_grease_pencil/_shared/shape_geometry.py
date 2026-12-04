# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Outlines of the parametric shapes (line, arc, arrow, rectangle, ellipse,
polygon, star, polyline, smooth), in 2D in the shape's own frame.

Pure math, no bpy: the shape tools of Better Grease Pencil and Better Image
Editor both draw from it.
"""

from __future__ import annotations

import math

from . import shape_recognition as quick
from .shape_recognition import (  # noqa: F401
    CORNER_TYPE_ITEMS,
    MAX_CORNER_POINTS,
    _HANDLE_ALIGN,
    _HANDLE_FREE,
    corner_knots,
    shape_knots,
)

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
