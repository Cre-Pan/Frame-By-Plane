# Generated copy of shared/ (tools/sync_shared.py). Do not edit.
"""Shape recognition and shape outlines, in 2D (screen pixels or a shape's own frame).

Pure math, no bpy: Quick Shape in Better Grease Pencil and the shape tools of
Better Image Editor both use it. A drawn path (a list of (x, y)) is matched to
a line, an arc, an ellipse, a rectangle, a polygon or a polyline, and a shape
gives back its knots (points with Bezier handles).
"""

from __future__ import annotations

import math

# Quick Shape can start only in the first seconds of a stroke; later the
# stroke stays free hand however long the pen rests.
DETECTION_WINDOW_SECONDS = 10.0
# Pixels the cursor may drift while it counts as still.
HOLD_TOLERANCE_PX = 6.0
# Shortest stroke, in pixels, that can become a line.
MIN_LENGTH_PX = 20.0
# Largest distance of the drawn path from the start-to-end chord, as a share
# of the chord length, with a floor in pixels for short strokes.
STRAIGHT_DEVIATION_RATIO = 0.1
STRAIGHT_DEVIATION_MIN_PX = 8.0
# The drawn path may be at most this much longer than the chord (rules out
# strokes that go back and forth on the same line).
STRAIGHT_PATH_RATIO = 1.25
TIMER_STEP_SECONDS = 0.02


def is_straight_path(points, tolerance_ratio=STRAIGHT_DEVIATION_RATIO):
    """Whether a screen path (sequence of (x, y)) is close to a straight line."""
    if len(points) < 2:
        return False
    sx, sy = points[0]
    ex, ey = points[-1]
    dx, dy = ex - sx, ey - sy
    chord = math.hypot(dx, dy)
    if chord < MIN_LENGTH_PX:
        return False
    limit = max(STRAIGHT_DEVIATION_MIN_PX, chord * tolerance_ratio)
    path_length = 0.0
    previous = points[0]
    for x, y in points:
        # Distance from the chord line; the chord is long enough to divide.
        if abs((x - sx) * dy - (y - sy) * dx) / chord > limit:
            return False
        path_length += math.hypot(x - previous[0], y - previous[1])
        previous = (x, y)
    # Points past either end of the chord make the stroke a hook, not a line.
    for x, y in points:
        along = ((x - sx) * dx + (y - sy) * dy) / chord
        if along < -limit or along > chord + limit:
            return False
    return path_length <= chord * STRAIGHT_PATH_RATIO + STRAIGHT_DEVIATION_MIN_PX


def snap_screen_angle(start, end, step_degrees):
    """End point with the start-to-end angle rounded to ``step_degrees``."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 1.0e-6 or step_degrees <= 0.0:
        return end
    step = math.radians(step_degrees)
    angle = round(math.atan2(dy, dx) / step) * step
    return (start[0] + math.cos(angle) * length, start[1] + math.sin(angle) * length)


# -- shape recognition (screen space, pixels) -----------------------------

# A stroke whose end comes back within this share of its size (or this many
# pixels) of its start is a closed shape.
CLOSE_GAP_RATIO = 0.25
CLOSE_GAP_MIN_PX = 25.0
# Smallest closed shape or arc, in pixels.
MIN_SHAPE_PX = 24.0
# Mean distance of the drawn path from the recognized outline, as a share of
# the shape's size, above which the stroke stays free hand.
CLOSED_FIT_RATIO = 0.09
ARC_FIT_RATIO = 0.05
ELLIPSE_ARC_FIT_RATIO = 0.06
ARC_MAX_SWEEP = math.radians(300.0)

LINE, ARC, ELLIPSE, RECT = "LINE", "ARC", "ELLIPSE", "RECT"
POLYLINE, POLYGON = "POLYLINE", "POLYGON"
# Handle types stored in ``handle_type_left/right`` (Blender's HD_FREE, HD_ALIGN).
_HANDLE_FREE = 0
_HANDLE_VECTOR = 2
_HANDLE_ALIGN = 3


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _rotate(vector, angle):
    c, s = math.cos(angle), math.sin(angle)
    return (vector[0] * c - vector[1] * s, vector[0] * s + vector[1] * c)


def _path_length(points):
    return sum(_dist(points[i], points[i + 1]) for i in range(len(points) - 1))


def _signed_area(points):
    return 0.5 * sum(
        points[i][0] * points[(i + 1) % len(points)][1] - points[(i + 1) % len(points)][0] * points[i][1]
        for i in range(len(points))
    )


def _bbox_diagonal(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys))


def is_closed_path(points):
    if len(points) < 8:
        return False
    diagonal = _bbox_diagonal(points)
    if diagonal < MIN_SHAPE_PX:
        return False
    gap = _dist(points[0], points[-1])
    return gap <= max(CLOSE_GAP_MIN_PX, diagonal * CLOSE_GAP_RATIO) and _path_length(points) >= 1.8 * diagonal


def _local_frame(points, angle):
    """Center, half sizes and local coordinates of points in a rotated frame."""
    u = (math.cos(angle), math.sin(angle))
    v = (-u[1], u[0])
    a = [p[0] * u[0] + p[1] * u[1] for p in points]
    b = [p[0] * v[0] + p[1] * v[1] for p in points]
    ca, cb = (max(a) + min(a)) / 2.0, (max(b) + min(b)) / 2.0
    center = (ca * u[0] + cb * v[0], ca * u[1] + cb * v[1])
    local = [(x - ca, y - cb) for x, y in zip(a, b)]
    return center, (max(a) - min(a)) / 2.0, (max(b) - min(b)) / 2.0, local


# Points the drawn path is resampled to before fitting, evenly along its
# length, so slow (dense) parts of the stroke do not weigh more.
FIT_SAMPLES = 96


def resample_path(points, count=FIT_SAMPLES):
    """``count`` points evenly spaced along a path, keeping both ends."""
    if len(points) < 2:
        return list(points)
    steps = [_dist(points[i], points[i + 1]) for i in range(len(points) - 1)]
    total = sum(steps)
    if total <= 0.0:
        return [points[0]] * 2
    result = [points[0]]
    index, walked = 0, 0.0
    for i in range(1, count - 1):
        target = total * i / (count - 1)
        while index < len(steps) - 1 and walked + steps[index] < target:
            walked += steps[index]
            index += 1
        step = steps[index]
        t = 0.0 if step <= 0.0 else min(max((target - walked) / step, 0.0), 1.0)
        a, b = points[index], points[index + 1]
        result.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    result.append(points[-1])
    return result


def _median_of(values):
    values = sorted(values)
    count = len(values)
    if count == 0:
        return 0.0
    middle = count // 2
    return values[middle] if count % 2 else (values[middle - 1] + values[middle]) / 2.0


def _conic_ellipse(points):
    """Least squares ellipse (Fitzgibbon, Halir-Flusser): center, rx, ry, angle."""
    try:
        import numpy as np
    except ImportError:
        return None
    try:
        pts = np.asarray(points, dtype=float)
        mean = pts.mean(axis=0)
        scale = float(pts.std())
        if scale < 1.0e-9:
            return None
        q = (pts - mean) / scale
        x, y = q[:, 0], q[:, 1]
        d1 = np.column_stack((x * x, x * y, y * y))
        d2 = np.column_stack((x, y, np.ones_like(x)))
        s1, s2, s3 = d1.T @ d1, d1.T @ d2, d2.T @ d2
        t = -np.linalg.solve(s3, s2.T)
        m = s1 + s2 @ t
        m = np.array([m[2] / 2.0, -m[1], m[0] / 2.0])
        _values, vectors = np.linalg.eig(m)
        vectors = np.real(vectors)
        condition = 4.0 * vectors[0] * vectors[2] - vectors[1] ** 2
        found = np.where(condition > 0.0)[0]
        if len(found) == 0:
            return None
        a1 = vectors[:, found[0]]
        a, b, c = a1
        d, e, f = t @ a1
        den = b * b - 4.0 * a * c
        if den >= 0.0:
            return None
        x0 = (2.0 * c * d - b * e) / den
        y0 = (2.0 * a * e - b * d) / den
        value = a * x0 * x0 + b * x0 * y0 + c * y0 * y0 + d * x0 + e * y0 + f
        lams, axes = np.linalg.eigh(np.array([[a, b / 2.0], [b / 2.0, c]]))
        squares = -value / lams
        if np.any(squares <= 0.0):
            return None
        radii = np.sqrt(squares) * scale
        major = int(np.argmax(radii))
        angle = math.atan2(float(axes[1, major]), float(axes[0, major]))
        center = (float(x0 * scale + mean[0]), float(y0 * scale + mean[1]))
        return center, float(radii[major]), float(radii[1 - major]), angle
    except (ValueError, ArithmeticError, np.linalg.LinAlgError):
        return None


def _ellipse_error(points, center, rx, ry, angle):
    u = (math.cos(angle), math.sin(angle))
    v = (-u[1], u[0])
    total = 0.0
    for p in points:
        dx, dy = p[0] - center[0], p[1] - center[1]
        x, y = dx * u[0] + dy * u[1], dx * v[0] + dy * v[1]
        total += abs(math.hypot(x / rx, y / ry) - 1.0)
    return total / float(len(points)) * (rx + ry) / 2.0


def fit_ellipse(points):
    """Best ellipse for a closed path: (shape, mean distance)."""
    pts = resample_path(points)
    n = float(len(pts))
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts) / n
    syy = sum((p[1] - my) ** 2 for p in pts) / n
    sxy = sum((p[0] - mx) * (p[1] - my) for p in pts) / n
    pca_angle = 0.5 * math.atan2(2.0 * sxy, sxx - syy)
    center, ra, rb, _local = _local_frame(pts, pca_angle)
    fits = []
    if min(ra, rb) >= 1.0:
        fits.append((center, ra, rb, pca_angle))
    conic = _conic_ellipse(pts)
    diagonal = _bbox_diagonal(pts)
    if conic is not None and min(conic[1], conic[2]) >= 1.0 and max(conic[1], conic[2]) <= diagonal:
        fits.append(conic)
    if not fits:
        return None, float("inf")
    scored = [(_ellipse_error(pts, *fit), fit) for fit in fits]
    error, (center, rx, ry, angle) = min(scored, key=lambda item: item[0])
    # Where the stroke started, as the ellipse's own parameter: the shape
    # starts there instead of on its axis.
    u = (math.cos(angle), math.sin(angle))
    dx, dy = points[0][0] - center[0], points[0][1] - center[1]
    phase = math.atan2((dx * -u[1] + dy * u[0]) / ry, (dx * u[0] + dy * u[1]) / rx)
    shape = {
        "kind": ELLIPSE, "center": center, "rx": rx, "ry": ry, "angle": angle,
        "ccw": _signed_area(pts) >= 0.0, "phase": phase,
    }
    return shape, error


def fit_rect(points):
    """Best rectangle for a closed path: (shape, mean distance)."""
    pts = resample_path(points)
    sx = sy = 0.0
    for i in range(len(pts) - 1):
        dx, dy = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
        length = math.hypot(dx, dy)
        if length > 0.0:
            # Four times the angle: edges at 90 degrees vote for the same axis.
            a = 4.0 * math.atan2(dy, dx)
            sx += math.cos(a) * length
            sy += math.sin(a) * length
    angle = math.atan2(sy, sx) / 4.0
    center, hw, hh, local = _local_frame(pts, angle)
    if min(hw, hh) < 1.0:
        return None, float("inf")
    u = (math.cos(angle), math.sin(angle))
    v = (-u[1], u[0])
    # Each side where most of its points are (the median), not at the
    # farthest point: overshoots at the corners and where the stroke closes
    # do not push the sides out.
    for _round in range(2):
        sides = ([], [], [], [])
        for x, y in local:
            gaps = (abs(x - hw), abs(x + hw), abs(y - hh), abs(y + hh))
            side = gaps.index(min(gaps))
            sides[side].append(x if side < 2 else y)
        if any(len(side) < 2 for side in sides):
            break
        right, left, top, bottom = (_median_of(side) for side in sides)
        if right - left < 2.0 or top - bottom < 2.0:
            break
        ox, oy = (right + left) / 2.0, (top + bottom) / 2.0
        hw, hh = (right - left) / 2.0, (top - bottom) / 2.0
        center = (center[0] + u[0] * ox + v[0] * oy, center[1] + u[1] * ox + v[1] * oy)
        local = [(x - ox, y - oy) for x, y in local]
    error = 0.0
    for x, y in local:
        dx, dy = abs(x) - hw, abs(y) - hh
        if dx > 0.0 or dy > 0.0:
            error += math.hypot(max(dx, 0.0), max(dy, 0.0))
        else:
            error += -max(dx, dy)
    error /= float(len(local))
    # The corner nearest to where the stroke started comes first.
    dx, dy = points[0][0] - center[0], points[0][1] - center[1]
    corner = (
        1.0 if dx * u[0] + dy * u[1] >= 0.0 else -1.0,
        1.0 if dx * v[0] + dy * v[1] >= 0.0 else -1.0,
    )
    shape = {
        "kind": RECT, "center": center, "rx": hw, "ry": hh, "angle": angle,
        "ccw": _signed_area(pts) >= 0.0, "corner": corner,
    }
    return shape, error


def _point_at_length(points, target):
    walked = 0.0
    for i in range(len(points) - 1):
        step = _dist(points[i], points[i + 1])
        if walked + step >= target and step > 0.0:
            t = (target - walked) / step
            return (
                points[i][0] + (points[i + 1][0] - points[i][0]) * t,
                points[i][1] + (points[i + 1][1] - points[i][1]) * t,
            )
        walked += step
    return points[-1]


def _bulge_circle(start, end, bulge):
    """Center and radius of the circle through start and end whose arc
    between them bulges ``bulge`` pixels to the left of start->end."""
    half = _dist(start, end) / 2.0
    nx, ny = -(end[1] - start[1]) / (2.0 * half), (end[0] - start[0]) / (2.0 * half)
    signed_radius = (half * half + bulge * bulge) / (2.0 * bulge)
    offset = bulge - signed_radius
    middle = ((start[0] + end[0]) / 2.0, (start[1] + end[1]) / 2.0)
    return (middle[0] + nx * offset, middle[1] + ny * offset), abs(signed_radius)


def _arc_error(points, start, end, bulge):
    center, radius = _bulge_circle(start, end, bulge)
    return sum(abs(_dist(center, p) - radius) for p in points) / float(len(points))


def _ellipse_param(shape, point):
    """Parameter of ``point`` on an ellipse or elliptical arc."""
    u = (math.cos(shape["angle"]), math.sin(shape["angle"]))
    dx, dy = point[0] - shape["center"][0], point[1] - shape["center"][1]
    return math.atan2((dx * -u[1] + dy * u[0]) / shape["ry"], (dx * u[0] + dy * u[1]) / shape["rx"])


def _arc_moves_forward(shape, points):
    """Every point moves forward along the arc (no back and forth), and the
    path stays within the arc's ends."""
    sweep = abs(shape["sweep"])
    turn = 1.0 if shape["sweep"] >= 0.0 else -1.0
    t0 = shape["t0"]
    previous = 0.0
    for p in points[1:]:
        current = ((_ellipse_param(shape, p) - t0) * turn + 0.6) % (2.0 * math.pi) - 0.6
        if current > sweep + 0.4 or current + 0.4 < previous:
            return False
        previous = max(previous, current)
    return True


def fit_circle_arc(points):
    """Circular arc from the start to the end of an open path.

    Returns (shape, mean distance, bulge in pixels) or (None, inf, 0). The
    arc goes exactly through both ends; its bulge is the one that best
    follows the whole stroke, in either drawing direction.
    """
    failed = (None, float("inf"), 0.0)
    if len(points) < 5:
        return failed
    start, end = points[0], points[-1]
    chord = _dist(start, end)
    if chord < MIN_SHAPE_PX:
        return failed
    pts = resample_path(points, 64)
    nx, ny = -(end[1] - start[1]) / chord, (end[0] - start[0]) / chord
    # The bulge where half the stroke's length is, then refined.
    middle = _point_at_length(pts, _path_length(pts) / 2.0)
    guess = (middle[0] - start[0]) * nx + (middle[1] - start[1]) * ny
    if abs(guess) < 0.5:
        return failed
    sign = 1.0 if guess > 0.0 else -1.0
    low, high = abs(guess) * 0.4, max(abs(guess) * 2.5, abs(guess) + 2.0)
    samples = [low * (high / low) ** (i / 24.0) for i in range(25)]
    errors = [_arc_error(pts, start, end, sign * h) for h in samples]
    best = errors.index(min(errors))
    a, b = samples[max(best - 1, 0)], samples[min(best + 1, len(samples) - 1)]
    for _step in range(24):
        m1, m2 = a + (b - a) * 0.382, a + (b - a) * 0.618
        if _arc_error(pts, start, end, sign * m1) <= _arc_error(pts, start, end, sign * m2):
            b = m2
        else:
            a = m1
    bulge = sign * (a + b) / 2.0
    center, radius = _bulge_circle(start, end, bulge)
    error = _arc_error(pts, start, end, bulge)
    if error > ARC_FIT_RATIO * min(radius, chord):
        return failed
    # Sagitta and half chord give the swept angle directly: no wrapping.
    sweep = 4.0 * math.atan(abs(bulge) / (chord / 2.0))
    if sweep > ARC_MAX_SWEEP:
        return failed
    # Bulging to the right of start->end means turning left (counterclockwise).
    turn = 1.0 if bulge < 0.0 else -1.0
    a0 = math.atan2(start[1] - center[1], start[0] - center[0])
    shape = {
        "kind": ARC, "center": center, "rx": radius, "ry": radius, "angle": 0.0,
        "t0": a0, "sweep": sweep * turn,
    }
    if not _arc_moves_forward(shape, pts):
        return failed
    return shape, error, abs(bulge)


def fit_ellipse_arc(points):
    """Arc of an ellipse along an open path: (shape, mean distance) or (None, inf).

    For arcs a circle cannot follow: deep U shapes, flattened or stretched
    curves. The arc ends where the stroke's ends fall on the ellipse.
    """
    failed = (None, float("inf"))
    if len(points) < 8 or _dist(points[0], points[-1]) < MIN_SHAPE_PX:
        return failed
    pts = resample_path(points)
    conic = _conic_ellipse(pts)
    if conic is None:
        return failed
    center, rx, ry, angle = conic
    diagonal = _bbox_diagonal(pts)
    # Nearly straight strokes fit huge, thin ellipses: not an arc.
    if min(rx, ry) < MIN_SHAPE_PX / 2.0 or max(rx, ry) > 1.5 * diagonal or max(rx, ry) > 6.0 * min(rx, ry):
        return failed
    shape = {"kind": ARC, "center": center, "rx": rx, "ry": ry, "angle": angle, "t0": 0.0, "sweep": 0.0}
    params = [_ellipse_param(shape, p) for p in pts]
    unwrapped = [params[0]]
    for value in params[1:]:
        delta = (value - unwrapped[-1] + math.pi) % (2.0 * math.pi) - math.pi
        unwrapped.append(unwrapped[-1] + delta)
    sweep = unwrapped[-1] - unwrapped[0]
    if not math.radians(20.0) <= abs(sweep) <= ARC_MAX_SWEEP:
        return failed
    shape["t0"], shape["sweep"] = unwrapped[0], sweep
    if not _arc_moves_forward(shape, pts):
        return failed
    error = _ellipse_error(pts, center, rx, ry, angle)
    if error > ELLIPSE_ARC_FIT_RATIO * math.sqrt(rx * ry):
        return failed
    # The ellipse's own ends are near the stroke's ends: turn, scale and
    # move it so the arc starts and ends exactly where the stroke does.
    first, last = _arc_point(shape, 0.0), _arc_point(shape, 1.0)
    span = _dist(first, last)
    if span < 1.0e-6:
        return failed
    start, end = points[0], points[-1]
    scale = _dist(start, end) / span
    if not 0.75 <= scale <= 1.33:
        return failed
    turn = math.atan2(end[1] - start[1], end[0] - start[0]) - math.atan2(last[1] - first[1], last[0] - first[0])
    offset = _rotate((center[0] - first[0], center[1] - first[1]), turn)
    shape["center"] = (start[0] + offset[0] * scale, start[1] + offset[1] * scale)
    shape["rx"], shape["ry"] = rx * scale, ry * scale
    shape["angle"] = angle + turn
    return shape, error


def fit_arc(points):
    """Best arc (circular, or elliptical when a circle cannot follow).

    Returns (shape, mean distance, bulge in pixels) or (None, inf, 0).
    """
    circle, circle_error, bulge = fit_circle_arc(points)
    ellipse, ellipse_error = fit_ellipse_arc(points)
    if ellipse is not None and (
        circle is None
        or (ellipse_error < 0.6 * circle_error and max(ellipse["rx"], ellipse["ry"]) > 1.15 * min(ellipse["rx"], ellipse["ry"]))
    ):
        start, end = points[0], points[-1]
        chord = max(_dist(start, end), 1.0e-6)
        middle = _arc_point(ellipse, 0.5)
        bulge = abs((middle[0] - start[0]) * -(end[1] - start[1]) + (middle[1] - start[1]) * (end[0] - start[0])) / chord
        return ellipse, ellipse_error, bulge
    return circle, circle_error, bulge


def _line_error(points):
    start, end = points[0], points[-1]
    chord = _dist(start, end)
    if chord <= 0.0:
        return float("inf")
    dx, dy = (end[0] - start[0]) / chord, (end[1] - start[1]) / chord
    pts = resample_path(points, 64)
    return sum(abs((p[0] - start[0]) * dy - (p[1] - start[1]) * dx) for p in pts) / float(len(pts))


# -- polylines and polygons --------------------------------------------------

POLY_MIN_TURN = math.radians(35.0)
# Only clear polylines: every part of the stroke close to its segment
# (mean and worst distance, as a share of the stroke's size), segments of a
# fair length and not too many corners. Anything else stays free hand.
POLY_FIT_RATIO = 0.012
POLY_MAX_RATIO = 0.035
POLY_MIN_SEGMENT_RATIO = 0.08
POLY_MAX_CORNERS = 10


def _rdp(points, first, last, tolerance, keep):
    a, b = points[first], points[last]
    length = _dist(a, b)
    worst, index = 0.0, None
    for i in range(first + 1, last):
        p = points[i]
        if length > 0.0:
            d = abs((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])) / length
        else:
            d = _dist(p, a)
        if d > worst:
            worst, index = d, i
    if index is not None and worst > tolerance:
        _rdp(points, first, index, tolerance, keep)
        keep.append(index)
        _rdp(points, index, last, tolerance, keep)


def _turn(a, b, c):
    """Change of direction at b, in radians (0 = straight on)."""
    d1 = math.atan2(b[1] - a[1], b[0] - a[0])
    d2 = math.atan2(c[1] - b[1], c[0] - b[0])
    return abs((d2 - d1 + math.pi) % (2.0 * math.pi) - math.pi)


def _fit_line(points):
    """(point, unit direction) of the best line through points."""
    n = float(len(points))
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    syy = sum((p[1] - my) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    angle = 0.5 * math.atan2(2.0 * sxy, sxx - syy)
    return (mx, my), (math.cos(angle), math.sin(angle))


def _intersect(line_a, line_b):
    (p, d), (q, e) = line_a, line_b
    den = d[0] * e[1] - d[1] * e[0]
    if abs(den) < 0.15:  # nearly parallel
        return None
    t = ((q[0] - p[0]) * e[1] - (q[1] - p[1]) * e[0]) / den
    return (p[0] + d[0] * t, p[1] + d[1] * t)


def _project(line, point):
    (p, d) = line
    t = (point[0] - p[0]) * d[0] + (point[1] - p[1]) * d[1]
    return (p[0] + d[0] * t, p[1] + d[1] * t)


def _segment_distance(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 <= 0.0 else min(max(((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2, 0.0), 1.0)
    return math.hypot(p[0] - a[0] - dx * t, p[1] - a[1] - dy * t)



def fit_polyline(points, cyclic=False):
    """Straight segments with a point only where the direction changes.

    Returns (shape, mean distance) or (None, inf). Corners are where the
    lines fitted to neighbouring segments cross, so they are sharp even
    when the drawn corner is rounded.
    """
    failed = (None, float("inf"))
    pts = resample_path(points, 160)
    if len(pts) < 8:
        return failed
    diagonal = _bbox_diagonal(pts)
    if diagonal < MIN_SHAPE_PX:
        return failed
    tolerance = max(4.0, diagonal * 0.035)
    if cyclic:
        pts = pts[:-1] if _dist(pts[0], pts[-1]) < 1.0e-6 else pts
        far = max(range(len(pts)), key=lambda i: _dist(pts[0], pts[i]))
        keep = [0]
        _rdp(pts, 0, far, tolerance, keep)
        keep.append(far)
        _rdp(pts + [pts[0]], far, len(pts), tolerance, keep)
        corners = sorted(set(i % len(pts) for i in keep))
    else:
        keep = [0]
        _rdp(pts, 0, len(pts) - 1, tolerance, keep)
        keep.append(len(pts) - 1)
        corners = sorted(set(keep))
    # Drop corners where the direction hardly changes.
    while True:
        count = len(corners)
        candidates = range(count) if cyclic else range(1, count - 1)
        turns = [
            (_turn(pts[corners[i - 1]], pts[corners[i]], pts[corners[(i + 1) % count]]), i)
            for i in candidates
        ]
        if not turns:
            break
        smallest, index = min(turns)
        if smallest >= POLY_MIN_TURN or count <= (3 if cyclic else 2):
            break
        corners.pop(index)
    if not 3 <= len(corners) <= POLY_MAX_CORNERS:
        return failed
    count = len(corners)
    spans = [(corners[i], corners[i + 1]) for i in range(count - 1)]
    if cyclic:
        spans.append((corners[-1], corners[0] + len(pts)))
    ring = pts + pts if cyclic else pts
    lines = []
    for a, b in spans:
        segment = ring[a:b + 1]
        if _path_length(segment) < max(15.0, diagonal * POLY_MIN_SEGMENT_RATIO):
            return failed
        # The middle of each segment: drawn corners are often rounded.
        trim = len(segment) // 6
        lines.append(_fit_line(segment[trim:len(segment) - trim] if len(segment) - 2 * trim >= 2 else segment))
    vertices = []
    if cyclic:
        for i in range(count):
            corner = _intersect(lines[i - 1], lines[i])
            vertices.append(corner if corner is not None else pts[corners[i]])
    else:
        vertices.append(_project(lines[0], pts[0]))
        for i in range(1, count - 1):
            corner = _intersect(lines[i - 1], lines[i])
            vertices.append(corner if corner is not None else pts[corners[i]])
        vertices.append(_project(lines[-1], pts[-1]))
    # Sharp corners only: the stroke must reach each corner. A rounded
    # bend (a U, an arc) leaves the crossing of its lines far away.
    reach = max(6.0, diagonal * 0.04)
    for corner in (vertices if cyclic else vertices[1:-1]):
        if min(_dist(corner, p) for p in pts) > reach:
            return failed
    segments = list(zip(vertices, vertices[1:] + (vertices[:1] if cyclic else [])))
    distances = [min(_segment_distance(p, a, b) for a, b in segments) for p in pts]
    error = sum(distances) / float(len(distances))
    if error > max(1.5, POLY_FIT_RATIO * diagonal) or max(distances) > max(5.0, POLY_MAX_RATIO * diagonal):
        return failed
    shape = {"kind": POLYGON if cyclic else POLYLINE, "vertices": vertices}
    return shape, error


# A line that is this much curved (share of its length, and pixels) also
# offers the arc, and the other way round.
ARC_CHOICE_RATIO = 0.02
ARC_CHOICE_MIN_PX = 3.0
# An arc comes first only when it bulges at least this share of its chord:
# hand-drawn lines are often slightly bowed.
ARC_FIRST_RATIO = 0.08
# Lines that pass this looser test still offer the line next to an arc.
LOOSE_STRAIGHT_RATIO = 0.2


def recognize_shapes(points):
    """Shapes a screen path could be, most likely first (empty: free hand).

    When the stroke is between two shapes (line or arc, arc or polyline,
    ellipse or rectangle...), both are returned and the Quick Shape panel
    offers them.
    """
    if len(points) < 2:
        return []
    straight = is_straight_path(points)
    diagonal = max(_bbox_diagonal(points), 1.0)
    if not straight and is_closed_path(points):
        fits = []
        for shape, error in (fit_ellipse(points), fit_rect(points)):
            if shape is not None and error <= CLOSED_FIT_RATIO * (shape["rx"] + shape["ry"]):
                fits.append((error / diagonal, shape))
        polygon, polygon_error = fit_polyline(points, cyclic=True)
        if polygon is not None:
            # More freedom than a rectangle: it must fit clearly better.
            fits.append((2.0 * polygon_error / diagonal + 0.004, polygon))
        fits.sort(key=lambda item: item[0])
        return [pin_start(shape, points[0]) for _score, shape in fits]
    shapes = _recognize_open(points, straight)
    return [pin_start(shape, points[0]) for shape in shapes]


def _recognize_open(points, straight):
    line = {"kind": LINE, "start": points[0], "end": points[-1]}
    chord = _dist(points[0], points[-1])
    arc, arc_error, bulge = fit_arc(points)
    if arc is not None and bulge < max(ARC_CHOICE_MIN_PX, chord * ARC_CHOICE_RATIO):
        arc = None
    if straight:
        if arc is None:
            return [line]
        # Clearly bowed and the arc follows it much better: the arc first.
        if bulge >= chord * ARC_FIRST_RATIO and arc_error < 0.35 * _line_error(points):
            return [arc, line]
        return [line, arc]
    polyline, polyline_error = fit_polyline(points)
    loose = is_straight_path(points, LOOSE_STRAIGHT_RATIO)
    result = []
    if arc is not None:
        if loose and bulge < chord * ARC_FIRST_RATIO:
            result = [line, arc]
        else:
            result = [arc, line] if loose else [arc]
    if polyline is not None:
        # Polylines can follow curves too, with many corners: an arc that
        # fits wins unless the polyline is far closer.
        if arc is None or 3.0 * polyline_error < arc_error:
            result.insert(0, polyline)
        else:
            result.append(polyline)
    return result


# A closed shape starts on the corner nearest the stroke's start when the
# start is this close to it (share of the shorter side).
PIN_CORNER_RATIO = 0.25


def _nearest_on_outline(vertices, point):
    """Nearest point to ``point`` on a closed outline."""
    best, best_distance = vertices[0], float("inf")
    for a, b in zip(vertices, vertices[1:] + vertices[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = dx * dx + dy * dy
        t = 0.0 if length <= 0.0 else max(0.0, min(1.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length))
        q = (a[0] + dx * t, a[1] + dy * t)
        if _dist(q, point) < best_distance:
            best, best_distance = q, _dist(q, point)
    return best


def _rect_corners(shape):
    c, rx, ry = shape["center"], shape["rx"], shape["ry"]
    u = (math.cos(shape["angle"]), math.sin(shape["angle"]))
    return [
        (c[0] + u[0] * sx * rx - u[1] * sy * ry, c[1] + u[1] * sx * rx + u[0] * sy * ry)
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]


def pin_start(shape, start):
    """The shape moved so it starts exactly where the stroke started.

    That point is also its pivot: the shape turns and scales around it while
    the cursor moves. Lines, arcs, polylines and ellipses begin there; a
    rectangle or polygon begins on its corner there when the stroke started
    near a corner, otherwise its side is moved onto the start.
    """
    shape = dict(shape)
    start = (float(start[0]), float(start[1]))
    kind = shape["kind"]
    shift = (0.0, 0.0)
    if kind == LINE:
        shape["start"] = start
    elif kind == POLYLINE:
        shape["vertices"] = [start] + [tuple(v) for v in shape["vertices"][1:]]
    elif kind == ARC:
        first = _arc_point(shape, 0.0)
        shift = (start[0] - first[0], start[1] - first[1])
    elif kind == ELLIPSE:
        first = _ellipse_at(shape, float(shape.get("phase", 0.0)))
        shift = (start[0] - first[0], start[1] - first[1])
    elif kind in (RECT, POLYGON):
        if kind == RECT:
            corners = _rect_corners(shape)
        else:
            corners = [tuple(v) for v in shape["vertices"]]
            nearest = min(range(len(corners)), key=lambda i: _dist(corners[i], start))
            corners = corners[nearest:] + corners[:nearest]
            shape["vertices"] = corners
        sides = [_dist(a, b) for a, b in zip(corners, corners[1:] + corners[:1])]
        corner = min(corners, key=lambda v: _dist(v, start))
        if _dist(corner, start) <= PIN_CORNER_RATIO * min(sides):
            target = corner
        else:
            target = _nearest_on_outline(corners, start)
        shift = (start[0] - target[0], start[1] - target[1])
    if shift != (0.0, 0.0):
        if "center" in shape:
            shape["center"] = (shape["center"][0] + shift[0], shape["center"][1] + shift[1])
        if "vertices" in shape:
            shape["vertices"] = [(v[0] + shift[0], v[1] + shift[1]) for v in shape["vertices"]]
    shape["pivot"] = start
    return shape


def recognize_shape(points):
    """Most likely shape for a screen path, or None."""
    shapes = recognize_shapes(points)
    return shapes[0] if shapes else None


def shape_anchor(shape):
    """Point the shape turns and scales around while the cursor moves."""
    kind = shape["kind"]
    if "pivot" in shape:
        return tuple(shape["pivot"])
    if kind == LINE:
        return shape["start"]
    if kind == ARC:
        return _arc_point(shape, 0.0)
    if kind == POLYLINE:
        return shape["vertices"][0]
    if kind == POLYGON:
        vertices = shape["vertices"]
        return (sum(v[0] for v in vertices) / len(vertices), sum(v[1] for v in vertices) / len(vertices))
    return shape["center"]


def _ellipse_at(shape, t):
    c, rx, ry = shape["center"], shape["rx"], shape["ry"]
    u = (math.cos(shape["angle"]), math.sin(shape["angle"]))
    x, y = rx * math.cos(t), ry * math.sin(t)
    return (c[0] + u[0] * x - u[1] * y, c[1] + u[1] * x + u[0] * y)


def _arc_point(shape, fraction):
    return _ellipse_at(shape, shape["t0"] + shape["sweep"] * fraction)


def _circle_arc_through(start, middle, end):
    """Circular arc from start through middle to end, or None if straight."""
    d = 2.0 * (start[0] * (middle[1] - end[1]) + middle[0] * (end[1] - start[1]) + end[0] * (start[1] - middle[1]))
    if abs(d) < 1.0e-9:
        return None
    s2 = start[0] ** 2 + start[1] ** 2
    m2 = middle[0] ** 2 + middle[1] ** 2
    e2 = end[0] ** 2 + end[1] ** 2
    center = (
        (s2 * (middle[1] - end[1]) + m2 * (end[1] - start[1]) + e2 * (start[1] - middle[1])) / d,
        (s2 * (end[0] - middle[0]) + m2 * (start[0] - end[0]) + e2 * (middle[0] - start[0])) / d,
    )
    radius = _dist(center, start)
    cross = (middle[0] - start[0]) * (end[1] - middle[1]) - (middle[1] - start[1]) * (end[0] - middle[0])
    turn = 1.0 if cross > 0.0 else -1.0
    a0 = math.atan2(start[1] - center[1], start[0] - center[0])
    a1 = math.atan2(end[1] - center[1], end[0] - center[0])
    sweep = ((a1 - a0) * turn) % (2.0 * math.pi)
    return {
        "kind": ARC, "center": center, "rx": radius, "ry": radius, "angle": 0.0,
        "t0": a0, "sweep": sweep * turn,
    }


def transform_shape(shape, angle, scale, snap_degrees=0.0):
    """Shape turned by ``angle`` and scaled around its anchor.

    With ``snap_degrees`` (Ctrl) lines and arcs snap the start-to-end
    direction, polylines each segment, ellipses become circles and
    rectangles squares, and both snap their rotation.
    """
    anchor = shape_anchor(shape)

    def move(point):
        offset = _rotate((point[0] - anchor[0], point[1] - anchor[1]), angle)
        return (anchor[0] + offset[0] * scale, anchor[1] + offset[1] * scale)

    kind = shape["kind"]
    step = math.radians(snap_degrees) if snap_degrees > 0.0 else 0.0
    if kind == LINE:
        end = move(shape["end"])
        if step:
            end = snap_screen_angle(anchor, end, snap_degrees)
        return {"kind": LINE, "start": anchor, "end": end, "pivot": anchor}
    if kind in (POLYLINE, POLYGON):
        vertices = [move(v) for v in shape["vertices"]]
        if step and kind == POLYLINE:
            snapped = [vertices[0]]
            for a, b in zip(vertices, vertices[1:]):
                end = snap_screen_angle(a, b, snap_degrees)
                last = snapped[-1]
                snapped.append((last[0] + end[0] - a[0], last[1] + end[1] - a[1]))
            vertices = snapped
        elif step:
            a, b = vertices[0], vertices[1]
            edge = math.atan2(b[1] - a[1], b[0] - a[0])
            correction = round(edge / step) * step - edge
            vertices = [
                (anchor[0] + r[0], anchor[1] + r[1])
                for r in (_rotate((v[0] - anchor[0], v[1] - anchor[1]), correction) for v in vertices)
            ]
        return {"kind": kind, "vertices": vertices, "pivot": anchor}
    result = dict(shape)
    result["center"] = move(shape["center"])
    result["rx"] = shape["rx"] * scale
    result["ry"] = shape["ry"] * scale
    result["angle"] = shape["angle"] + angle
    if kind == ARC:
        if step and abs(result["rx"] - result["ry"]) > 1.0e-6:
            # Ctrl: an elliptical arc becomes the circular arc through its
            # start, middle and end.
            circle = _circle_arc_through(
                _arc_point(result, 0.0), _arc_point(result, 0.5), _arc_point(result, 1.0),
            )
            if circle is not None:
                result = dict(circle, pivot=anchor)
        if step:
            end = _arc_point(result, 1.0)
            chord = math.atan2(end[1] - anchor[1], end[0] - anchor[0])
            correction = round(chord / step) * step - chord
            offset = _rotate((result["center"][0] - anchor[0], result["center"][1] - anchor[1]), correction)
            result["center"] = (anchor[0] + offset[0], anchor[1] + offset[1])
            result["angle"] += correction
        return result
    if step:
        # Where the pivot sits on the shape (as a share of each radius)
        # stays the same, so the shape still starts at the pivot.
        u = (math.cos(result["angle"]), math.sin(result["angle"]))
        dx, dy = anchor[0] - result["center"][0], anchor[1] - result["center"][1]
        local = ((dx * u[0] + dy * u[1]) / result["rx"], (-dx * u[1] + dy * u[0]) / result["ry"])
        size = (result["rx"] + result["ry"]) / 2.0
        result["rx"] = result["ry"] = size
        result["angle"] = round(result["angle"] / step) * step
        u = (math.cos(result["angle"]), math.sin(result["angle"]))
        x, y = local[0] * size, local[1] * size
        result["center"] = (anchor[0] - u[0] * x + u[1] * y, anchor[1] - u[1] * x - u[0] * y)
    return result


DEFAULT_POINTS = {LINE: 2, ARC: 3, ELLIPSE: 24, RECT: 4}
_MIN_POINTS = {LINE: 2, ARC: 3, ELLIPSE: 3, RECT: 4}
MAX_POINTS = 256
DEFAULT_CURVE_TYPE = {
    LINE: "POLY", ARC: "BEZIER", ELLIPSE: "POLY", RECT: "POLY", POLYLINE: "POLY", POLYGON: "POLY",
}
SHAPE_LABELS = {
    LINE: "Line", ARC: "Arc", ELLIPSE: "Ellipse", RECT: "Rectangle", POLYLINE: "Polyline", POLYGON: "Polygon",
}


def _segment_count(shape):
    vertices = len(shape.get("vertices") or ())
    return vertices if shape["kind"] == POLYGON else max(vertices - 1, 1)


def default_points(shape):
    """Points of a shape before the wheel or the panel change them."""
    kind = shape["kind"]
    if kind in (POLYLINE, POLYGON):
        return len(shape["vertices"])
    return DEFAULT_POINTS[kind]


def points_step(kind, shape=None):
    """Mouse wheel step for the number of points (one per side or segment)."""
    if kind in (POLYLINE, POLYGON) and shape is not None:
        return _segment_count(shape)
    return 4 if kind == RECT else 1


def clamp_points(kind, count, shape=None):
    if kind in (POLYLINE, POLYGON) and shape is not None:
        segments = _segment_count(shape)
        closing = 0 if kind == POLYGON else 1
        per_segment = max(1, min(MAX_POINTS // segments, int(round((int(count) - closing) / float(segments)))))
        return segments * per_segment + closing
    count = max(_MIN_POINTS.get(kind, 2), min(MAX_POINTS, int(count)))
    if kind == RECT:
        count = max(4, int(round(count / 4.0)) * 4)
    return count


def _polyline_knots(points, cyclic):
    """Knots of straight segments: each handle a third of the way to its neighbour."""
    knots = []
    count = len(points)
    for i, p in enumerate(points):
        if cyclic:
            previous, following = points[i - 1], points[(i + 1) % count]
        else:
            previous = points[i - 1] if i > 0 else (2.0 * p[0] - points[1][0], 2.0 * p[1] - points[1][1])
            following = points[i + 1] if i + 1 < count else (2.0 * p[0] - points[i - 1][0], 2.0 * p[1] - points[i - 1][1])
        left = (p[0] + (previous[0] - p[0]) / 3.0, p[1] + (previous[1] - p[1]) / 3.0)
        right = (p[0] + (following[0] - p[0]) / 3.0, p[1] + (following[1] - p[1]) / 3.0)
        knots.append((left, p, right))
    return knots


def _ellipse_distance(shape, point):
    u = (math.cos(shape["angle"]), math.sin(shape["angle"]))
    dx, dy = point[0] - shape["center"][0], point[1] - shape["center"][1]
    x, y = dx * u[0] + dy * u[1], -dx * u[1] + dy * u[0]
    return abs(math.hypot(x / shape["rx"], y / shape["ry"]) - 1.0) * (shape["rx"] + shape["ry"]) / 2.0


def _fit_end_handle(shape, end, point, handle, from_end):
    """Handle of ``point`` facing an arc end that has no handle, with the
    length that keeps the Bezier segment closest to the arc."""
    direction = (handle[0] - point[0], handle[1] - point[1])
    length = math.hypot(*direction)
    if length <= 1.0e-9:
        return handle
    direction = (direction[0] / length, direction[1] / length)

    def worst(scale):
        h = (point[0] + direction[0] * length * scale, point[1] + direction[1] * length * scale)
        controls = (end, end, h, point) if from_end else (point, h, end, end)
        return max(_ellipse_distance(shape, _bezier(*controls, k / 16.0)) for k in range(1, 16))

    low, high = 0.3, 2.5
    for _step in range(30):
        m1, m2 = low + (high - low) * 0.382, low + (high - low) * 0.618
        if worst(m1) <= worst(m2):
            high = m2
        else:
            low = m1
    scale = (low + high) / 2.0
    return (point[0] + direction[0] * length * scale, point[1] + direction[1] * length * scale)


CORNER_TYPE_ITEMS = (
    ("SQUIRCLE", "Squircle", "Smooth corners that ease into the sides"),
    ("ROUND", "Round", "Circular corners; with 0 points the corner is cut straight (bevel)"),
)
# Superellipse exponent of a Squircle corner (2 would be round).
SQUIRCLE_EXPONENT = 4.0
# Points inside each Squircle corner, by curve type.
SQUIRCLE_POINTS = {"POLY": 7, "BEZIER": 3}
MAX_CORNER_POINTS = 32
CORNER_KINDS = frozenset({RECT, POLYGON, POLYLINE})


def _unit(vector):
    length = math.hypot(*vector)
    return (vector[0] / length, vector[1] / length) if length > 1.0e-9 else (0.0, 0.0)


def _round_arc(a, v, b, n):
    """``n`` points of the circular arc tangent to both sides at ``a`` and
    ``b`` (``a`` and ``b`` as far from the corner ``v``):
    [(point, tangent, handle length)], ends not included."""
    e1, e2 = _unit((a[0] - v[0], a[1] - v[1])), _unit((b[0] - v[0], b[1] - v[1]))
    bisector = _unit((e1[0] + e2[0], e1[1] + e2[1]))
    half = math.acos(max(-1.0, min(1.0, e1[0] * e2[0] + e1[1] * e2[1]))) / 2.0
    d = _dist(a, v)
    radius = d * math.tan(half)
    center = (v[0] + bisector[0] * d / math.cos(half), v[1] + bisector[1] * d / math.cos(half))
    a0 = math.atan2(a[1] - center[1], a[0] - center[0])
    a1 = math.atan2(b[1] - center[1], b[0] - center[0])
    sweep = (a1 - a0 + math.pi) % (2.0 * math.pi) - math.pi
    step = sweep / (n + 1)
    handle = 4.0 / 3.0 * abs(math.tan(step / 4.0)) * radius
    turn = 1.0 if sweep >= 0.0 else -1.0
    result = []
    for i in range(1, n + 1):
        t = a0 + step * i
        point = (center[0] + radius * math.cos(t), center[1] + radius * math.sin(t))
        result.append((point, (-math.sin(t) * turn, math.cos(t) * turn), handle))
    return result


def _circle_blend(amount):
    """How much a Squircle corner has turned into a circular arc: none up to
    half the reach, all of it at the full reach, so a square at full
    roundness is a circle and a long rectangle a pill."""
    t = max(0.0, min(1.0, (float(amount) - 0.5) / 0.5))
    return t * t * (3.0 - 2.0 * t)


def _corner_curve(a, v, b, corner_type, corner_points, curve_type, circle=0.0):
    """Points inside a rounded corner from ``a`` to ``b`` (corner ``v``):
    [(point, tangent, handle length)], ``a`` and ``b`` not included.

    ``circle`` (0 to 1) turns a Squircle corner into a circular arc.
    """
    if corner_type == "ROUND":
        n = max(0, min(MAX_CORNER_POINTS, int(corner_points)))
        if n == 0:
            return []
        return _round_arc(a, v, b, n)
    # Squircle: a quarter superellipse in the corner's own (skewed) frame.
    n = SQUIRCLE_POINTS.get(curve_type, SQUIRCLE_POINTS["POLY"])
    circle = max(0.0, min(1.0, float(circle)))
    if circle >= 0.999:
        return _round_arc(a, v, b, n)
    c = (a[0] + b[0] - v[0], a[1] + b[1] - v[1])
    e1, e2 = (a[0] - c[0], a[1] - c[1]), (b[0] - c[0], b[1] - c[1])
    power = 2.0 / SQUIRCLE_EXPONENT

    def at(theta):
        x, y = math.cos(theta) ** power, math.sin(theta) ** power
        return (c[0] + e1[0] * x + e2[0] * y, c[1] + e1[1] * x + e2[1] * y)

    thetas = [math.pi / 2.0 * i / (n + 1) for i in range(n + 2)]
    inner = [at(t) for t in thetas[1:-1]]
    if circle > 0.0:
        arc = _round_arc(a, v, b, n)
        inner = [
            (p[0] + (q[0] - p[0]) * circle, p[1] + (q[1] - p[1]) * circle)
            for p, (q, _t, _h) in zip(inner, arc)
        ]
    points = [a] + inner + [b]
    result = []
    for i in range(1, n + 1):
        tangent = _unit((points[i + 1][0] - points[i - 1][0], points[i + 1][1] - points[i - 1][1]))
        result.append((points[i], tangent, min(_dist(points[i], points[i - 1]), _dist(points[i], points[i + 1])) / 3.0))
    return result


# Share of a side an open line's first or last corner may take when the
# side ends at the line's end, which is not rounded.
END_SIDE_LIMIT = 0.98


def corner_reach(vertices, cyclic, corners=None):
    """Largest distance each corner may reach along both its sides: until it
    touches the corner at the other end of a side (half the side), or the
    end of an open line. {corner index: distance}; straight corners are
    left out."""
    count = len(vertices)
    candidates = range(count) if cyclic else range(1, count - 1)
    if corners is not None:
        candidates = [i for i in candidates if i in corners]
    bent = set()
    for i in candidates:
        p, v, n = vertices[i - 1], vertices[i], vertices[(i + 1) % count]
        e1, e2 = _unit((p[0] - v[0], p[1] - v[1])), _unit((n[0] - v[0], n[1] - v[1]))
        if e1 == (0.0, 0.0) or e2 == (0.0, 0.0) or abs(e1[0] * e2[1] - e1[1] * e2[0]) < 1.0e-4:
            continue
        bent.add(i)
    reach = {}
    for i in bent:
        limits = []
        for other in ((i - 1) % count, (i + 1) % count):
            side = _dist(vertices[i], vertices[other])
            limits.append(side * (0.5 if other in bent else END_SIDE_LIMIT))
        reach[i] = min(limits)
    return reach


def corner_knots(vertices, cyclic, per_segment, corner_type, amount, corner_points, curve_type="POLY"):
    """Knots of a polyline or polygon with rounded or cut corners.

    ``amount`` (0 to 1) is how far each corner reaches along its sides, as
    a share of the most it can reach (see ``corner_reach``): at 1 the
    corners touch, a regular polygon becomes a circle and a rectangle a
    pill (Squircle corners too). Sides keep ``per_segment`` points.
    Returns (knots, handle types).
    """
    vertices = [tuple(v) for v in vertices]
    count = len(vertices)
    amount = max(0.0, min(1.0, float(amount)))
    # Each point: (position, tangent or None, left handle length, right handle length)
    outline = []

    def add(point, tangent=None, left=None, right=None):
        if outline and _dist(outline[-1][0], point) < 1.0e-6:
            # Two corners meeting in the middle of a side.
            previous = outline.pop()
            tangent = tangent or previous[1]
            left = previous[2]
        outline.append((point, tangent, left, right))

    cuts = {}
    for i, limit in corner_reach(vertices, cyclic).items():
        p, v, n = vertices[i - 1], vertices[i], vertices[(i + 1) % count]
        d = amount * limit
        if d < 1.0e-6:
            continue
        e1, e2 = _unit((p[0] - v[0], p[1] - v[1])), _unit((n[0] - v[0], n[1] - v[1]))
        cuts[i] = ((v[0] + e1[0] * d, v[1] + e1[1] * d), (v[0] + e2[0] * d, v[1] + e2[1] * d))
    for i in range(count):
        v = vertices[i]
        if i in cuts:
            a, b = cuts[i]
            inside = (_unit((v[0] - a[0], v[1] - a[1])), _unit((b[0] - v[0], b[1] - v[1])))
            curve = _corner_curve(a, v, b, corner_type, corner_points, curve_type, _circle_blend(amount))
            if curve:
                first, last = curve[0], curve[-1]
                add(a, inside[0], None, _dist(a, first[0]) / 3.0 if corner_type != "ROUND" else first[2])
                for point, tangent, handle in curve:
                    add(point, tangent, handle, handle)
                add(b, inside[1], _dist(b, last[0]) / 3.0 if corner_type != "ROUND" else last[2], None)
            else:
                add(a)
                add(b)
        else:
            add(v)
        if i + 1 < count or cyclic:
            start = cuts[i][1] if i in cuts else v
            following = vertices[(i + 1) % count]
            end = cuts[(i + 1) % count][0] if (i + 1) % count in cuts else following
            for k in range(1, per_segment):
                t = k / per_segment
                add((start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t))
    if cyclic and len(outline) > 1 and _dist(outline[0][0], outline[-1][0]) < 1.0e-6:
        last = outline.pop()
        first = outline[0]
        outline[0] = (first[0], first[1] or last[1], last[2], first[3])
    knots, types = [], []
    total = len(outline)
    for i, (point, tangent, left, right) in enumerate(outline):
        if cyclic:
            previous, following = outline[i - 1][0], outline[(i + 1) % total][0]
        else:
            previous = outline[i - 1][0] if i > 0 else (2.0 * point[0] - outline[1][0][0], 2.0 * point[1] - outline[1][0][1])
            following = outline[i + 1][0] if i + 1 < total else (2.0 * point[0] - outline[i - 1][0][0], 2.0 * point[1] - outline[i - 1][0][1])
        if tangent is None:
            left_handle = (point[0] + (previous[0] - point[0]) / 3.0, point[1] + (previous[1] - point[1]) / 3.0)
            right_handle = (point[0] + (following[0] - point[0]) / 3.0, point[1] + (following[1] - point[1]) / 3.0)
            knots.append((left_handle, point, right_handle))
            types.append((_HANDLE_FREE, _HANDLE_FREE))
            continue
        left = _dist(point, previous) / 3.0 if left is None else left
        right = _dist(point, following) / 3.0 if right is None else right
        knots.append((
            (point[0] - tangent[0] * left, point[1] - tangent[1] * left),
            point,
            (point[0] + tangent[0] * right, point[1] + tangent[1] * right),
        ))
        types.append((_HANDLE_ALIGN, _HANDLE_ALIGN))
    return knots, types


def shape_knots(shape, count=None, rounding=None):
    """Control points of a shape.

    Returns ([(left handle, point, right handle)], cyclic, handle types):
    handle types are (left, right) per point. Ellipses and arcs have aligned
    handles, except the two ends of an arc, which have none; lines and
    rectangles have sharp corners. ``rounding`` (corner type, amount,
    corner points, curve type) rounds or cuts the corners of rectangles,
    polygons and polylines.
    """
    kind = shape["kind"]
    count = clamp_points(kind, default_points(shape) if count is None else count, shape)
    free = [(_HANDLE_FREE, _HANDLE_FREE)] * count
    if kind == LINE:
        s, e = shape["start"], shape["end"]
        points = [
            (s[0] + (e[0] - s[0]) * i / (count - 1), s[1] + (e[1] - s[1]) * i / (count - 1))
            for i in range(count)
        ]
        return _polyline_knots(points, False), False, free
    if kind in (POLYLINE, POLYGON):
        cyclic = kind == POLYGON
        vertices = [tuple(v) for v in shape["vertices"]]
        ends = vertices + vertices[:1] if cyclic else vertices
        per_segment = (count - (0 if cyclic else 1)) // _segment_count(shape)
        if rounding is not None and rounding[1] > 0.0:
            knots, types = corner_knots(vertices, cyclic, per_segment, *rounding)
            return knots, cyclic, types
        points = []
        for a, b in zip(ends, ends[1:]):
            for i in range(per_segment):
                t = i / per_segment
                points.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        if not cyclic:
            points.append(vertices[-1])
        return _polyline_knots(points, cyclic), cyclic, [(_HANDLE_FREE, _HANDLE_FREE)] * len(points)
    if kind == ARC:
        u = (math.cos(shape["angle"]), math.sin(shape["angle"]))
        step = shape["sweep"] / (count - 1)
        handle = 4.0 / 3.0 * math.tan(step / 4.0)
        knots = []
        for i in range(count):
            t = shape["t0"] + step * i
            p = _ellipse_at(shape, t)
            # Derivative of the ellipse at t, scaled for a Bezier segment.
            dx, dy = -shape["rx"] * math.sin(t) * handle, shape["ry"] * math.cos(t) * handle
            d = (u[0] * dx - u[1] * dy, u[1] * dx + u[0] * dy)
            knots.append(((p[0] - d[0], p[1] - d[1]), p, (p[0] + d[0], p[1] + d[1])))
        # The ends have no handles. The inner handle next to each end is
        # lengthened or shortened so the segment still follows the arc.
        for end, near, side in ((0, 1, 0), (count - 1, count - 2, 2)):
            p = knots[end][1]
            knots[end] = (p, p, p)
            left, point, right = knots[near]
            handle = left if side == 0 else right
            fitted = _fit_end_handle(shape, p, point, handle, from_end=(end == 0))
            knots[near] = (fitted, point, right) if side == 0 else (left, point, fitted)
        types = [(_HANDLE_ALIGN, _HANDLE_ALIGN)] * count
        types[0] = types[-1] = (_HANDLE_FREE, _HANDLE_FREE)
        return knots, False, types
    c, rx, ry = shape["center"], shape["rx"], shape["ry"]
    u = (math.cos(shape["angle"]), math.sin(shape["angle"]))
    v = (-u[1], u[0])
    turn = 1.0 if shape["ccw"] else -1.0

    def at(x, y):
        return (c[0] + u[0] * x + v[0] * y, c[1] + u[1] * x + v[1] * y)

    if kind == RECT:
        corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
        if not shape["ccw"]:
            corners.reverse()
        first = tuple(int(round(value)) for value in shape.get("corner", (-1, -1)))
        if first in corners:
            index = corners.index(first)
            corners = corners[index:] + corners[:index]
        corners = [at(sx * rx, sy * ry) for sx, sy in corners]
        per_side = count // 4
        if rounding is not None and rounding[1] > 0.0:
            knots, types = corner_knots(corners, True, per_side, *rounding)
            return knots, True, types
        points = []
        for j in range(4):
            a, b = corners[j], corners[(j + 1) % 4]
            for i in range(per_side):
                t = i / per_side
                points.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        return _polyline_knots(points, True), True, free
    step = 2.0 * math.pi / count
    handle = 4.0 / 3.0 * math.tan(step / 4.0)
    phase = float(shape.get("phase", 0.0))
    knots = []
    for i in range(count):
        t = phase + turn * i * step
        p = at(rx * math.cos(t), ry * math.sin(t))
        d = (-rx * math.sin(t) * turn * handle, ry * math.cos(t) * turn * handle)
        d = (u[0] * d[0] + v[0] * d[1], u[1] * d[0] + v[1] * d[1])
        knots.append(((p[0] - d[0], p[1] - d[1]), p, (p[0] + d[0], p[1] + d[1])))
    return knots, True, [(_HANDLE_ALIGN, _HANDLE_ALIGN)] * count


def _bezier(p0, p1, p2, p3, t):
    s = 1.0 - t
    return tuple(
        s * s * s * p0[i] + 3.0 * s * s * t * p1[i] + 3.0 * s * t * t * p2[i] + t * t * t * p3[i]
        for i in range(2)
    )


def sample_knots(knots, cyclic, count):
    """``count`` points along the outline, closing back to the start."""
    segments = [(knots[i], knots[i + 1]) for i in range(len(knots) - 1)]
    if cyclic:
        segments.append((knots[-1], knots[0]))
    lengths = [max(_dist(a[1], a[2]) + _dist(a[2], b[0]) + _dist(b[0], b[1]), 1.0e-6) for a, b in segments]
    total = sum(lengths)
    count = max(2, int(count))
    result = []
    for i in range(count):
        target = total * i / (count - 1)
        for (a, b), length in zip(segments, lengths):
            if target <= length or (a, b) == segments[-1]:
                t = min(max(target / length, 0.0), 1.0)
                result.append(_bezier(a[1], a[2], b[0], b[1], t))
                break
            target -= length
    return result
def _median(values, fallback):
    values = sorted(values)
    return values[len(values) // 2] if values else fallback
