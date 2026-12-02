"""Raster SDF backend for Grease Pencil Mask v2.

Input remains vector/polyline geometry; output is a Blender image-compatible
RGBA float stream.  Supports fill, line, both, per-point radius, expand/contract
and soft blur from the same signed distance field.
"""

from __future__ import annotations

import math
from array import array
from collections import OrderedDict

from .math_utils import point_inside_polygon_unchecked as _point_inside_polygon
from .math_utils import safe_float as _safe_float


_EXC = (AttributeError, IndexError, ReferenceError, RuntimeError, TypeError, ValueError)

DEFAULT_GP_MASK_STROKE_WIDTH = 0.002
_RGBA_CACHE = OrderedDict()
_RGBA_CACHE_BYTES = 0
_RGBA_CACHE_MAX_ENTRIES = 6
_RGBA_CACHE_MAX_BYTES = 32 * 1024 * 1024
_GRID_CACHE = OrderedDict()
_GRID_CACHE_BYTES = 0
_GRID_CACHE_MAX_ENTRIES = 8
_GRID_CACHE_MAX_BYTES = 16 * 1024 * 1024
_NUMPY_UNSET = object()
_NUMPY_MODULE = _NUMPY_UNSET



def _mask_toggle(canvas, toggle, value_prop):
    try:
        if canvas.is_property_set(toggle):
            return bool(getattr(canvas, toggle))
        # Masks from before the checkboxes keep whatever value they stored.
        return bool(canvas.is_property_set(value_prop))
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError):
        return bool(getattr(canvas, toggle, False))


def mask_blur(canvas) -> float:
    """Blur that applies: zero while the Blur checkbox is off."""
    if not _mask_toggle(canvas, "fbp_gp_mask_use_blur", "fbp_gp_mask_feather"):
        return 0.0
    return max(0.0, _safe_float(getattr(canvas, "fbp_gp_mask_feather", 0.0), 0.0))


def mask_expand(canvas) -> float:
    """Expand that applies: zero while the Expand checkbox is off."""
    if not _mask_toggle(canvas, "fbp_gp_mask_use_expand", "fbp_gp_mask_expand"):
        return 0.0
    return _safe_float(getattr(canvas, "fbp_gp_mask_expand", 0.0), 0.0)

def clear_runtime_caches():
    """Release reusable mask buffers after file reload, add-on reload or repair."""
    global _RGBA_CACHE_BYTES, _GRID_CACHE_BYTES
    _RGBA_CACHE.clear()
    _GRID_CACHE.clear()
    _RGBA_CACHE_BYTES = 0
    _GRID_CACHE_BYTES = 0


def numpy_module():
    """Return NumPy once; Blender 5.2 bundles it for the fast mask path."""
    global _NUMPY_MODULE
    if _NUMPY_MODULE is not _NUMPY_UNSET:
        return _NUMPY_MODULE
    try:
        import numpy as np  # type: ignore
        _NUMPY_MODULE = np
    except Exception:
        _NUMPY_MODULE = None
    return _NUMPY_MODULE


def _grid_numpy(bounds, resolution, np):
    """Return bounded reusable X/Y grids for one mask plane and resolution."""
    global _GRID_CACHE_BYTES
    min_x, max_x, min_y, max_y = (float(value) for value in bounds)
    key = (int(resolution), min_x, max_x, min_y, max_y)
    cached = _GRID_CACHE.get(key)
    if cached is not None:
        _GRID_CACHE.move_to_end(key)
        return cached[0], cached[1]
    grid_x = np.linspace(min_x, max_x, int(resolution), dtype=np.float32)[None, :]
    grid_y = np.linspace(min_y, max_y, int(resolution), dtype=np.float32)[:, None]
    byte_count = int(grid_x.nbytes + grid_y.nbytes)
    _GRID_CACHE[key] = (grid_x, grid_y, byte_count)
    _GRID_CACHE_BYTES += byte_count
    while len(_GRID_CACHE) > _GRID_CACHE_MAX_ENTRIES or _GRID_CACHE_BYTES > _GRID_CACHE_MAX_BYTES:
        _old_key, (_old_x, _old_y, old_bytes) = _GRID_CACHE.popitem(last=False)
        _GRID_CACHE_BYTES = max(0, _GRID_CACHE_BYTES - int(old_bytes or 0))
    return grid_x, grid_y


def _polyline_is_degenerate(points) -> bool:
    try:
        if len(points) <= 1:
            return True
        first = points[0]
        for point in points[1:]:
            if (float(point[0]) - float(first[0])) ** 2 + (float(point[1]) - float(first[1])) ** 2 > 1.0e-12:
                return False
    except (IndexError, TypeError, ValueError):
        return True
    return True


def _closed_contour(points):
    try:
        values = tuple((float(p[0]), float(p[1])) for p in tuple(points or ()))
    except (TypeError, ValueError, IndexError):
        return ()
    if len(values) < 3:
        return values
    first = values[0]
    last = values[-1]
    if (first[0] - last[0]) ** 2 + (first[1] - last[1]) ** 2 <= 1.0e-18:
        return values
    return values + (first,)


def _width_samples(width, point_count, fallback):
    fallback = max(1.0e-6, _safe_float(fallback, 1.0e-6))
    try:
        if isinstance(width, (str, bytes)):
            raise TypeError
        values = tuple(width)
    except (TypeError, ValueError):
        scalar = max(1.0e-6, _safe_float(width, fallback))
        return tuple(scalar for _ in range(max(1, int(point_count or 1))))
    if not values:
        return tuple(fallback for _ in range(max(1, int(point_count or 1))))
    result = [
        max(1.0e-6, _safe_float(value, fallback))
        for value in values[:max(1, int(point_count or 1))]
    ]
    while len(result) < max(1, int(point_count or 1)):
        result.append(result[-1] if result else fallback)
    return tuple(result)


def _axis_step(bounds, resolution):
    try:
        min_x, max_x, min_y, max_y = bounds
        sx = abs(float(max_x) - float(min_x)) / max(1, int(resolution) - 1)
        sy = abs(float(max_y) - float(min_y)) / max(1, int(resolution) - 1)
        return max(1.0e-9, max(sx, sy))
    except (TypeError, ValueError):
        return 1.0e-4


def _coord_window(min_value, max_value, bounds_min, bounds_max, resolution, margin):
    try:
        span = float(bounds_max) - float(bounds_min)
        if abs(span) <= 1.0e-12:
            return 0, int(resolution)
        a = (float(min_value) - float(margin) - float(bounds_min)) / span
        b = (float(max_value) + float(margin) - float(bounds_min)) / span
        lo = int(math.floor(min(a, b) * (int(resolution) - 1))) - 1
        hi = int(math.ceil(max(a, b) * (int(resolution) - 1))) + 2
        return max(0, lo), min(int(resolution), hi)
    except (TypeError, ValueError, OverflowError):
        return 0, int(resolution)


def _coord_windows_numpy(min_values, max_values, bounds_min, bounds_max, resolution, margin, np):
    """Vectorized ``_coord_window`` for every segment of one stroke."""
    resolution = int(resolution)
    span = float(bounds_max) - float(bounds_min)
    count = int(min_values.shape[0])
    if abs(span) <= 1.0e-12:
        return np.zeros(count, dtype=np.int64), np.full(count, resolution, dtype=np.int64)
    scale = (resolution - 1) / span
    lo = np.floor((min_values.astype(np.float64) - float(margin) - float(bounds_min)) * scale).astype(np.int64) - 1
    hi = np.ceil((max_values.astype(np.float64) + float(margin) - float(bounds_min)) * scale).astype(np.int64) + 2
    return np.clip(lo, 0, resolution), np.clip(hi, 0, resolution)


_GROUP_MAX_ELEMENTS = 16384


def _segment_window_groups(wx0, wx2, wy0, wy2):
    """Group consecutive segments whose joined window stays small."""
    xs0 = wx0.tolist(); xs2 = wx2.tolist(); ys0 = wy0.tolist(); ys2 = wy2.tolist()
    groups = []
    first = None
    gx0 = gx2 = gy0 = gy2 = 0
    for index in range(len(xs0)):
        x0, x2, y0, y2 = xs0[index], xs2[index], ys0[index], ys2[index]
        if x2 <= x0 or y2 <= y0:
            if first is not None:
                groups.append((first, index, gx0, gx2, gy0, gy2))
                first = None
            continue
        if first is not None:
            nx0, nx2 = min(gx0, x0), max(gx2, x2)
            ny0, ny2 = min(gy0, y0), max(gy2, y2)
            if (index + 1 - first) * (nx2 - nx0) * (ny2 - ny0) <= _GROUP_MAX_ELEMENTS:
                gx0, gx2, gy0, gy2 = nx0, nx2, ny0, ny2
                continue
            groups.append((first, index, gx0, gx2, gy0, gy2))
        first = index
        gx0, gx2, gy0, gy2 = x0, x2, y0, y2
    if first is not None:
        groups.append((first, len(xs0), gx0, gx2, gy0, gy2))
    return groups


def _segment_chunk_size(resolution):
    try:
        res = int(resolution or 0)
    except (TypeError, ValueError):
        res = 128
    if res >= 1024:
        return 3
    if res >= 512:
        return 6
    if res >= 256:
        return 12
    return 24


def _distance_to_points_numpy(points, grid_x, grid_y, resolution, np):
    try:
        coords = np.asarray(points, dtype=np.float32)
    except (TypeError, ValueError):
        coords = np.empty((0, 2), dtype=np.float32)
    if coords.ndim != 2 or coords.shape[0] < 1 or coords.shape[1] < 2:
        return np.full((resolution, resolution), np.inf, dtype=np.float32)
    distance_sq = np.full((resolution, resolution), np.inf, dtype=np.float32)
    chunk_size = max(1, _segment_chunk_size(resolution) * 2)
    for start_index in range(0, coords.shape[0], chunk_size):
        chunk = coords[start_index:start_index + chunk_size]
        px = chunk[:, 0][:, None, None]
        py = chunk[:, 1][:, None, None]
        local = (grid_x[None, :, :] - px) ** 2 + (grid_y[None, :, :] - py) ** 2
        distance_sq = np.minimum(distance_sq, local.min(axis=0))
    return np.sqrt(distance_sq)


def _point_band_numpy(points, width, grid_x, grid_y, resolution, np, bounds, local_band, out=None):
    """Signed ``width - distance`` of a dot stroke, only near its points.

    Pixels farther than ``local_band`` keep the background value: their alpha
    is zero after Expand and Blur either way, as for the segment windows.
    """
    signed = out if out is not None else np.full((resolution, resolution), -1.0e6, dtype=np.float32)
    try:
        coords = np.asarray(points, dtype=np.float32)
    except (TypeError, ValueError):
        return signed
    if coords.ndim != 2 or coords.shape[0] < 1 or coords.shape[1] < 2:
        return signed
    min_x, max_x, min_y, max_y = bounds
    margin = max(float(local_band or 0.0), _axis_step(bounds, resolution) * 2.0)
    for px, py in np.unique(coords[:, :2], axis=0).tolist():
        x0, x2 = _coord_window(px, px, min_x, max_x, resolution, margin)
        y0, y2 = _coord_window(py, py, min_y, max_y, resolution, margin)
        if x2 <= x0 or y2 <= y0:
            continue
        gx = grid_x[:, x0:x2]
        gy = grid_y[y0:y2, :]
        dist = np.sqrt((gx - np.float32(px)) ** 2 + (gy - np.float32(py)) ** 2)
        window = signed[y0:y2, x0:x2]
        np.maximum(window, np.float32(width) - dist, out=window)
    return signed


def _segment_arrays(points, cyclic, np):
    try:
        coords = np.asarray(points, dtype=np.float32)
    except (TypeError, ValueError):
        return None
    if coords.ndim != 2 or coords.shape[0] < 2 or coords.shape[1] < 2:
        return None
    start = coords if cyclic else coords[:-1]
    end = np.roll(coords, -1, axis=0) if cyclic else coords[1:]
    dx = end[:, 0] - start[:, 0]
    dy = end[:, 1] - start[:, 1]
    length_sq = dx * dx + dy * dy
    mask = length_sq > np.float32(1.0e-12)
    if not bool(mask.any()):
        return None
    return start[mask, 0], start[mask, 1], dx[mask], dy[mask], length_sq[mask], mask


def _segment_distance_numpy(points, cyclic, grid_x, grid_y, resolution, np, widths=None, fallback_width=0.0, *, bounds=None, local_band=None, out=None):
    arrays = _segment_arrays(points, cyclic, np)
    use_local = bool(bounds is not None and local_band is not None and float(local_band or 0.0) > 0.0)
    if arrays is None:
        if widths is not None and use_local:
            width = max(1.0e-6, _safe_float(max(widths) if widths else fallback_width, fallback_width))
            return _point_band_numpy(points, width, grid_x, grid_y, resolution, np, bounds, local_band, out)
        distance = _distance_to_points_numpy(points, grid_x, grid_y, resolution, np)
        if widths is None:
            return distance
        width = max(1.0e-6, _safe_float(max(widths) if widths else fallback_width, fallback_width))
        return np.float32(width) - distance
    x1, y1, dx, dy, length_sq, valid_mask = arrays
    if widths is None:
        distance_sq = np.full((resolution, resolution), np.inf, dtype=np.float32)
    else:
        # ``out`` lets callers accumulate many strokes into one buffer instead
        # of allocating and merging a full-resolution field per stroke.
        signed = out if out is not None and use_local else np.full((resolution, resolution), -1.0e6, dtype=np.float32)
        try:
            width_values = np.asarray(widths, dtype=np.float32)
        except (TypeError, ValueError):
            width_values = np.full(len(points), float(fallback_width or 1.0e-6), dtype=np.float32)
        w1_all = width_values if cyclic else width_values[:-1]
        w2_all = np.roll(width_values, -1) if cyclic else width_values[1:]
        w1_all = w1_all[valid_mask]
        w2_all = w2_all[valid_mask]

    if use_local:
        min_x, max_x, min_y, max_y = bounds
        margin = max(float(local_band or 0.0), _axis_step(bounds, resolution) * 2.0)
        ex = x1 + dx
        ey = y1 + dy
        wx0, wx2 = _coord_windows_numpy(np.minimum(x1, ex), np.maximum(x1, ex), min_x, max_x, resolution, margin, np)
        wy0, wy2 = _coord_windows_numpy(np.minimum(y1, ey), np.maximum(y1, ey), min_y, max_y, resolution, margin, np)
        target = signed if widths is not None else distance_sq
        for first, last, x0, x2, y0, y2 in _segment_window_groups(wx0, wx2, wy0, wy2):
            # One vectorized pass per run of neighbouring segments over their
            # shared window. Pixels a segment's own window would have skipped
            # lie farther than the band, so the mask alpha does not change.
            gx = grid_x[:, x0:x2][None, :, :]
            gy = grid_y[y0:y2, :][None, :, :]
            sx = x1[first:last, None, None]
            sy = y1[first:last, None, None]
            sdx = dx[first:last, None, None]
            sdy = dy[first:last, None, None]
            t = ((gx - sx) * sdx + (gy - sy) * sdy) / length_sq[first:last, None, None]
            np.clip(t, 0.0, 1.0, out=t)
            dist = np.sqrt((gx - (sx + t * sdx)) ** 2 + (gy - (sy + t * sdy)) ** 2)
            window = target[y0:y2, x0:x2]
            if widths is None:
                np.minimum(window, (dist * dist).min(axis=0), out=window)
            else:
                sw1 = w1_all[first:last, None, None]
                sw2 = w2_all[first:last, None, None]
                np.maximum(window, (sw1 + (sw2 - sw1) * t - dist).max(axis=0), out=window)
        return np.sqrt(distance_sq) if widths is None else signed

    chunk_size = max(1, _segment_chunk_size(resolution))
    for start_index in range(0, x1.shape[0], chunk_size):
        stop = start_index + chunk_size
        sx = x1[start_index:stop][:, None, None]
        sy = y1[start_index:stop][:, None, None]
        sdx = dx[start_index:stop][:, None, None]
        sdy = dy[start_index:stop][:, None, None]
        slen = length_sq[start_index:stop][:, None, None]
        t = ((grid_x[None, :, :] - sx) * sdx + (grid_y[None, :, :] - sy) * sdy) / slen
        t = np.clip(t, 0.0, 1.0)
        cx = sx + t * sdx
        cy = sy + t * sdy
        dist = np.sqrt((grid_x[None, :, :] - cx) ** 2 + (grid_y[None, :, :] - cy) ** 2)
        if widths is None:
            distance_sq = np.minimum(distance_sq, (dist * dist).min(axis=0))
        else:
            sw1 = w1_all[start_index:stop][:, None, None]
            sw2 = w2_all[start_index:stop][:, None, None]
            local_width = sw1 + (sw2 - sw1) * t
            signed = np.maximum(signed, (local_width - dist).max(axis=0))
    return np.sqrt(distance_sq) if widths is None else signed


_PARITY_CHUNK_ELEMENTS = 1 << 21


def _contour_parity_window(contour_closed, grid_x, grid_y, resolution, np):
    """Even/odd parity of one closed contour, only inside its bounding box.

    Outside the box a ray to +X crosses the contour an even number of times,
    so the parity there is always False.

    Scanline form: every edge crosses each row at most once, and toggles the
    pixels left of that crossing. Counting crossings per (row, column) and
    taking a suffix sum gives the same parity as testing every edge against
    every pixel, at a cost of edges x rows instead of edges x pixels.
    """
    bounds = (float(grid_x[0, 0]), float(grid_x[0, -1]), float(grid_y[0, 0]), float(grid_y[-1, 0]))
    xs = [float(point[0]) for point in contour_closed]
    ys = [float(point[1]) for point in contour_closed]
    x0, x2 = _coord_window(min(xs), max(xs), bounds[0], bounds[1], resolution, 0.0)
    y0, y2 = _coord_window(min(ys), max(ys), bounds[2], bounds[3], resolution, 0.0)
    if x2 <= x0 or y2 <= y0:
        return None
    gx_row = grid_x[0, x0:x2]
    if gx_row.shape[0] > 1 and not bool((gx_row[1:] >= gx_row[:-1]).all()):
        return _contour_parity_window_dense(contour_closed, grid_x, grid_y, x0, x2, y0, y2, np)
    gy = grid_y[y0:y2, 0][None, :]
    rows = y2 - y0
    cols = x2 - x0
    # Same float32 arithmetic as the per-pixel test, one value per row.
    x_prev = np.asarray(xs[-1:] + xs[:-1], dtype=np.float64)
    y_prev = np.asarray(ys[-1:] + ys[:-1], dtype=np.float64)
    x_cur = np.asarray(xs, dtype=np.float64)
    y_cur = np.asarray(ys, dtype=np.float64)
    denom = (y_cur - y_prev).astype(np.float32)
    denom[np.abs(denom.astype(np.float64)) <= 1.0e-12] = np.float32(1.0e-12)
    span_x = (x_cur - x_prev).astype(np.float32)[:, None]
    y1 = y_prev.astype(np.float32)[:, None]
    y2v = y_cur.astype(np.float32)[:, None]
    x1 = x_prev.astype(np.float32)[:, None]
    denom = denom[:, None]
    counts = np.zeros(rows * (cols + 1), dtype=np.int64)
    row_offsets = (np.arange(rows, dtype=np.int64) * (cols + 1))[None, :]
    edge_chunk = max(1, _PARITY_CHUNK_ELEMENTS // max(1, rows))
    for start in range(0, len(xs), edge_chunk):
        stop = start + edge_chunk
        crossing = (y1[start:stop] > gy) != (y2v[start:stop] > gy)
        if not bool(crossing.any()):
            continue
        intersection = span_x[start:stop] * (gy - y1[start:stop]) / denom[start:stop] + x1[start:stop]
        hits = intersection[crossing]
        # Number of window columns strictly left of the crossing.
        left = np.searchsorted(gx_row, hits, side="left")
        left[np.isnan(hits)] = 0  # ``gx < nan`` toggles nothing
        flat = np.broadcast_to(row_offsets, crossing.shape)[crossing] + left
        counts += np.bincount(flat, minlength=counts.shape[0])
    counts = counts.reshape(rows, cols + 1)
    # A crossing with ``left`` columns toggles columns 0..left-1: the parity of
    # column j is the number of crossings with left > j.
    suffix = np.cumsum(counts[:, ::-1], axis=1)[:, ::-1]
    inside = (suffix[:, 1:] & 1).astype(bool)
    return y0, y2, x0, x2, inside


def _contour_parity_window_dense(contour_closed, grid_x, grid_y, x0, x2, y0, y2, np):
    """Per-pixel parity test, kept for grids that are not sorted along X."""
    gx = grid_x[:, x0:x2]
    gy = grid_y[y0:y2, :]
    inside = np.zeros((y2 - y0, x2 - x0), dtype=bool)
    previous = contour_closed[-1]
    for current in contour_closed:
        x1, y1 = previous
        x2_, y2_ = current
        previous = current
        crossing = (y1 > gy) != (y2_ > gy)
        denom = np.float32(y2_ - y1)
        if abs(float(denom)) <= 1.0e-12:
            denom = np.float32(1.0e-12)
        intersection = (x2_ - x1) * (gy - y1) / denom + x1
        inside ^= crossing & (gx < intersection)
    return y0, y2, x0, x2, inside


def _fill_mask_numpy(polygons, grid_x, grid_y, resolution, np):
    """Return even/odd fill parity without calculating an SDF boundary."""
    combined_inside = np.zeros((resolution, resolution), dtype=bool)
    for contours in tuple(polygons or ()):
        inside = np.zeros((resolution, resolution), dtype=bool)
        for contour in tuple(contours or ()):
            contour_closed = _closed_contour(contour)
            if len(contour_closed) < 4:
                continue
            window = _contour_parity_window(contour_closed, grid_x, grid_y, resolution, np)
            if window is not None:
                y0, y2, x0, x2, parity = window
                inside[y0:y2, x0:x2] ^= parity
        combined_inside |= inside
    return combined_inside


# Points closer than this (in pixels of the mask) to the simplified line are
# dropped before rasterizing. Dense hand-drawn strokes keep their shape and
# pressure, but cost a fraction of the segments.
_SIMPLIFY_PIXELS = 0.2
_SIMPLIFY_MIN_POINTS = 8


def _simplify_polyline(points, widths, tolerance, np):
    """Douglas-Peucker on position and radius, for the raster only.

    A point is kept when it lies farther than ``tolerance`` from the chord of
    its neighbours that survive, or when its radius differs from the radius
    interpolated along that chord by more than ``tolerance``. The drawn
    stroke itself is never changed.
    """
    count = len(points)
    if count < _SIMPLIFY_MIN_POINTS or not tolerance > 0.0:
        return points, widths
    try:
        coords = np.asarray(points, dtype=np.float64)[:, :2]
        radii = np.asarray(widths, dtype=np.float64)
    except (TypeError, ValueError, IndexError):
        return points, widths
    if coords.shape != (count, 2) or radii.shape != (count,) or not bool(np.isfinite(coords).all()):
        return points, widths
    keep = np.zeros(count, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, count - 1)]
    while stack:
        first, last = stack.pop()
        if last - first < 2:
            continue
        inner = coords[first + 1:last]
        start = coords[first]
        chord = coords[last] - start
        length_sq = float(chord @ chord)
        offset = inner - start
        if length_sq <= 1.0e-24:
            t = np.zeros(inner.shape[0])
            distance = np.sqrt((offset * offset).sum(axis=1))
        else:
            t = np.clip((offset @ chord) / length_sq, 0.0, 1.0)
            delta = offset - t[:, None] * chord
            distance = np.sqrt((delta * delta).sum(axis=1))
        radius_error = np.abs(radii[first + 1:last] - (radii[first] + (radii[last] - radii[first]) * t))
        error = np.maximum(distance, radius_error)
        worst = int(np.argmax(error))
        if float(error[worst]) > tolerance:
            split = first + 1 + worst
            keep[split] = True
            stack.append((first, split))
            stack.append((split, last))
    if bool(keep.all()):
        return points, widths
    indices = np.flatnonzero(keep).tolist()
    return tuple(points[i] for i in indices), tuple(widths[i] for i in indices)


def _line_signed_distance_numpy(polylines, bounds, resolution, stroke_width, np, band_margin, grid_x, grid_y):
    combined = np.full((resolution, resolution), -1.0e6, dtype=np.float32)
    for points, cyclic, line_width in tuple(polylines or ()):
        if len(points) < 1:
            continue
        widths = _width_samples(line_width, len(points), stroke_width)
        half_width = max(widths)
        points, widths = _simplify_polyline(
            points, widths, _axis_step(bounds, resolution) * _SIMPLIFY_PIXELS, np
        )
        local_band = max(
            float(half_width) + float(band_margin or 0.0),
            _axis_step(bounds, resolution) * 3.0,
        )
        signed = _segment_distance_numpy(
            points,
            cyclic,
            grid_x,
            grid_y,
            resolution,
            np,
            widths=widths,
            fallback_width=stroke_width,
            bounds=bounds,
            local_band=local_band,
            out=combined,
        )
        if signed is not combined:
            np.maximum(combined, signed, out=combined)
    return combined


def _signed_distance_numpy(polygons, polylines, bounds, resolution, stroke_width, np, band_margin=0.0):
    grid_x, grid_y = _grid_numpy(bounds, resolution, np)
    combined = np.full((resolution, resolution), -1.0e6, dtype=np.float32)
    boundary_band = max(float(band_margin or 0.0), _axis_step(bounds, resolution) * 3.0)

    def boundary_distance(points, cyclic, *, local_band=None):
        if len(points) < 1:
            return np.full((resolution, resolution), np.inf, dtype=np.float32)
        if len(points) == 1 or _polyline_is_degenerate(points):
            return _distance_to_points_numpy(points, grid_x, grid_y, resolution, np)
        return _segment_distance_numpy(points, cyclic, grid_x, grid_y, resolution, np, bounds=bounds, local_band=local_band)

    for contours in tuple(polygons or ()):  # fill groups, even/odd parity within group
        inside = np.zeros((resolution, resolution), dtype=bool)
        boundary = np.full((resolution, resolution), np.inf, dtype=np.float32)
        for contour in tuple(contours or ()):
            contour_closed = _closed_contour(contour)
            if len(contour_closed) < 4:
                continue
            window = _contour_parity_window(contour_closed, grid_x, grid_y, resolution, np)
            if window is not None:
                y0, y2, x0, x2, parity = window
                inside[y0:y2, x0:x2] ^= parity
            # Only the band around the edge reaches the alpha: farther pixels
            # are fully in or out, and an infinite distance keeps that sign.
            boundary = np.minimum(
                boundary,
                boundary_distance(contour_closed, True, local_band=boundary_band),
            )
        signed = np.where(inside, boundary, -boundary)
        combined = np.maximum(combined, signed)

    if polylines:
        line_signed = _line_signed_distance_numpy(
            polylines,
            bounds,
            resolution,
            stroke_width,
            np,
            band_margin,
            grid_x,
            grid_y,
        )
        combined = np.maximum(combined, line_signed)
    return combined


def _distance_to_polyline(x, y, points, cyclic):
    if len(points) == 1:
        x1, y1 = points[0]
        return math.hypot(x - x1, y - y1)
    best = float("inf")
    count = len(points) if cyclic else len(points) - 1
    for index in range(max(0, count)):
        x1, y1 = points[index]; x2, y2 = points[(index + 1) % len(points)]
        dx = x2 - x1; dy = y2 - y1
        length_sq = dx * dx + dy * dy
        if length_sq <= 1.0e-12:
            continue
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_sq))
        best = min(best, math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)))
    if not math.isfinite(best):
        for x1, y1 in points:
            best = min(best, math.hypot(x - x1, y - y1))
    return best


def _signed_distance_fallback(polygons, polylines, bounds, resolution, stroke_width):
    min_x, max_x, min_y, max_y = bounds
    values = []
    for row in range(resolution):
        y = min_y + (max_y - min_y) * (row / max(1, resolution - 1))
        for col in range(resolution):
            x = min_x + (max_x - min_x) * (col / max(1, resolution - 1))
            signed = -1.0e6
            for contours in tuple(polygons or ()):
                inside = False
                distance = float("inf")
                for contour in tuple(contours or ()):
                    contour_closed = _closed_contour(contour)
                    if len(contour_closed) < 4:
                        continue
                    inside ^= _point_inside_polygon(x, y, contour_closed)
                    distance = min(distance, _distance_to_polyline(x, y, contour_closed, True))
                if math.isfinite(distance):
                    signed = max(signed, distance if inside else -distance)
            for points, cyclic, line_width in tuple(polylines or ()):
                widths = _width_samples(line_width, len(points), stroke_width)
                count = len(points) if cyclic else max(1, len(points) - 1)
                if len(points) <= 1 or _polyline_is_degenerate(points):
                    signed = max(signed, max(widths) - _distance_to_polyline(x, y, points, cyclic))
                    continue
                for index in range(max(0, count)):
                    x1, y1 = points[index]; x2, y2 = points[(index + 1) % len(points)]
                    dx = x2 - x1; dy = y2 - y1
                    length_sq = dx * dx + dy * dy
                    if length_sq <= 1.0e-12:
                        continue
                    t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length_sq))
                    local_width = widths[index] + (widths[(index + 1) % len(widths)] - widths[index]) * t
                    signed = max(signed, local_width - math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)))
            values.append(signed)
    return values


def _rgba_numpy(alpha, np):
    global _RGBA_CACHE_BYTES
    height, width = alpha.shape
    key = (int(height), int(width))
    cached = _RGBA_CACHE.get(key)
    if cached is None:
        rgba = np.empty((height, width, 4), dtype=np.float32)
        byte_count = int(getattr(rgba, "nbytes", 0) or 0)
        _RGBA_CACHE[key] = (rgba, byte_count)
        _RGBA_CACHE_BYTES += byte_count
        while len(_RGBA_CACHE) > _RGBA_CACHE_MAX_ENTRIES or _RGBA_CACHE_BYTES > _RGBA_CACHE_MAX_BYTES:
            old_key, (_old_buffer, old_bytes) = _RGBA_CACHE.popitem(last=False)
            _RGBA_CACHE_BYTES = max(0, _RGBA_CACHE_BYTES - int(old_bytes or 0))
            if old_key == key:
                break
        cached = _RGBA_CACHE.get(key, (rgba, byte_count))
    else:
        _RGBA_CACHE.move_to_end(key)
    rgba = cached[0]
    rgba[...] = alpha[:, :, None]
    return rgba.reshape(-1)


def _threshold_ramp(threshold):
    """Return ``(low, span)`` of the alpha ramp for one Threshold value.

    0.5 leaves the mask unchanged; lower values grow the soft edge (at 0 any
    coverage is opaque), higher values trim it (at 1 only full coverage
    stays). The ramp moves continuously: the former remap jumped from no
    change at 0.5 to a strong trim at 0.49.
    """
    threshold = max(0.0, min(1.0, float(threshold)))
    if threshold < 0.5:
        return 0.0, max(1.0e-6, 2.0 * threshold)
    return 2.0 * threshold - 1.0, max(1.0e-6, 2.0 - 2.0 * threshold)


def generate_base_alpha(mask_geometry, canvas, resolution):
    """Return the reusable pre-Reveal NumPy alpha field when available.

    Geometry, Expand, Blur and Threshold are frame-invariant during a normal
    Reveal animation.  Keeping this single-channel result lets the caller apply
    only the inexpensive directional Reveal gate on subsequent frames.
    """
    resolution = max(8, int(resolution or 128))
    polygons = tuple(getattr(mask_geometry, "fill_groups", ()) or ())
    polylines = tuple(getattr(mask_geometry, "polylines", ()) or ())
    bounds = tuple(getattr(mask_geometry, "bounds", (-1.0, 1.0, -1.0, 1.0)))
    stroke_width = max(1.0e-6, _safe_float(getattr(canvas, "fbp_gp_mask_stroke_width", DEFAULT_GP_MASK_STROKE_WIDTH), DEFAULT_GP_MASK_STROKE_WIDTH))
    np = numpy_module()
    if np is None:
        return None
    if not polygons and not polylines:
        return np.zeros((resolution, resolution), dtype=np.float32)

    expand = mask_expand(canvas)
    blur = mask_blur(canvas)
    threshold = _safe_float(getattr(canvas, "fbp_gp_mask_threshold", 0.5), 0.5)
    band_margin = max(abs(expand) + blur, _axis_step(bounds, resolution) * 4.0)
    if abs(expand) <= 1.0e-7 and blur <= 1.0e-7:
        # Fill/Both preview does not need a fill boundary SDF when there is
        # no expand or feather. Compute parity directly and calculate only
        # the variable-width line component when present.
        grid_x, grid_y = _grid_numpy(bounds, resolution, np)
        alpha_bool = _fill_mask_numpy(polygons, grid_x, grid_y, resolution, np)
        if polylines:
            line_signed = _line_signed_distance_numpy(
                polylines,
                bounds,
                resolution,
                stroke_width,
                np,
                band_margin,
                grid_x,
                grid_y,
            )
            alpha_bool |= line_signed >= 0.0
        alpha = alpha_bool.astype(np.float32, copy=False)
    else:
        signed = _signed_distance_numpy(
            polygons,
            polylines,
            bounds,
            resolution,
            stroke_width,
            np,
            band_margin=band_margin,
        )
        # Positive signed distance means inside the mask. Expand pushes the
        # edge out; negative values contract it. Blur controls softness.
        shifted = signed + np.float32(expand)
        if blur > 1.0e-7:
            alpha = np.clip(0.5 + shifted / np.float32(2.0 * blur), 0.0, 1.0)
            alpha = alpha * alpha * (np.float32(3.0) - np.float32(2.0) * alpha)
        else:
            alpha = np.where(shifted >= 0.0, 1.0, 0.0).astype(np.float32, copy=False)
    if abs(threshold - 0.5) > 1.0e-6:
        low, span = _threshold_ramp(threshold)
        alpha = np.clip((alpha - low) / span, 0.0, 1.0)
    return alpha.astype(np.float32, copy=False)


def generate_pixels(
    mask_geometry,
    canvas,
    resolution,
    *,
    reveal_callback=None,
    frame_number=1,
    base_alpha=None,
):
    """Return flat RGBA pixels for Blender Image.foreach_set."""
    resolution = max(8, int(resolution or 128))
    np = numpy_module()
    if np is not None:
        alpha = base_alpha
        if not (
            isinstance(alpha, np.ndarray)
            and alpha.dtype == np.float32
            and alpha.shape == (resolution, resolution)
        ):
            alpha = generate_base_alpha(mask_geometry, canvas, resolution)
        if reveal_callback is not None:
            alpha = reveal_callback(alpha, frame_number)
        return _rgba_numpy(alpha.astype(np.float32, copy=False), np)

    polygons = tuple(getattr(mask_geometry, "fill_groups", ()) or ())
    polylines = tuple(getattr(mask_geometry, "polylines", ()) or ())
    bounds = tuple(getattr(mask_geometry, "bounds", (-1.0, 1.0, -1.0, 1.0)))
    stroke_width = max(1.0e-6, _safe_float(getattr(canvas, "fbp_gp_mask_stroke_width", DEFAULT_GP_MASK_STROKE_WIDTH), DEFAULT_GP_MASK_STROKE_WIDTH))
    if not polygons and not polylines:
        pixels = array("f")
        pixels.extend((0.0, 0.0, 0.0, 0.0) * (resolution * resolution))
        return pixels

    expand = mask_expand(canvas)
    blur = mask_blur(canvas)
    threshold = _safe_float(getattr(canvas, "fbp_gp_mask_threshold", 0.5), 0.5)

    # Pure-Python safety path. The output length must exactly match the Blender
    # image datablock. Earlier builds silently capped this at 128, producing an
    # invalid pixel buffer whenever a higher-resolution mask was requested.
    values = _signed_distance_fallback(polygons, polylines, bounds, resolution, stroke_width)
    pixels = array("f")
    softness = max(1.0e-6, blur)
    for signed in values:
        shifted = float(signed) + float(expand)
        if blur > 1.0e-7:
            alpha = max(0.0, min(1.0, 0.5 + shifted / (2.0 * softness)))
            alpha = alpha * alpha * (3.0 - 2.0 * alpha)
        else:
            alpha = 1.0 if shifted >= 0.0 else 0.0
        if abs(threshold - 0.5) > 1.0e-6:
            low, span = _threshold_ramp(threshold)
            alpha = max(0.0, min(1.0, (alpha - low) / span))
        pixels.extend((alpha, alpha, alpha, alpha))
    return pixels
