"""Anti-aliased rasterizing and compositing for the Image Editor tools.

Pure NumPy, no ``bpy``: the shape tools and the pixel selection both turn
outlines (lists of (x, y) points in image pixels, y up as in
``Image.pixels``) into coverage arrays and blend them into an RGBA array of
shape (height, width, 4).

A pixel (i, j) covers [i, i + 1) x [j, j + 1); its center is (i + 0.5, j + 0.5).
"""

from __future__ import annotations

import math

from ._shared.lazy_numpy import np  # NumPy loads on first use, not at Blender start

# Sub-rows per pixel row for the vertical anti-aliasing of fills. The
# horizontal one is exact (box filter).
FILL_SUBROWS = 4


def bounds(paths, pad, width, height):
    """Integer box (x0, y0, x1, y1) around ``paths`` grown by ``pad``,
    clipped to the image; None when it is empty."""
    xs = [p[0] for path in paths for p in path]
    ys = [p[1] for path in paths for p in path]
    if not xs:
        return None
    x0 = max(int(math.floor(min(xs) - pad)), 0)
    y0 = max(int(math.floor(min(ys) - pad)), 0)
    x1 = min(int(math.ceil(max(xs) + pad)) + 1, int(width))
    y1 = min(int(math.ceil(max(ys) + pad)) + 1, int(height))
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def fill_coverage(polygons, box, subrows=FILL_SUBROWS):
    """Coverage (0..1, float32, shape (y1 - y0, x1 - x0)) of the closed
    ``polygons`` inside ``box``, even-odd rule (holes stay empty).

    Each edge lists the sub-rows it crosses; the crossings, sorted by row
    and x, pair up into spans. The work grows with the crossings, not with
    edges x rows."""
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    coverage = np.zeros((height, width), dtype=np.float32)
    starts, ends = [], []
    for polygon in polygons:
        if len(polygon) < 3:
            continue
        points = np.asarray(polygon, dtype=np.float64)
        starts.append(points)
        ends.append(np.roll(points, -1, axis=0))
    if not starts:
        return coverage
    a = np.concatenate(starts)
    b = np.concatenate(ends)
    # Horizontal edges never cross a scan line.
    keep = a[:, 1] != b[:, 1]
    a, b = a[keep], b[keep]
    if not len(a):
        return coverage
    rows_total = height * subrows
    low = np.minimum(a[:, 1], b[:, 1])
    high = np.maximum(a[:, 1], b[:, 1])
    # Sub-row k has its center at y0 + (k + 0.5) / subrows; an edge crosses
    # the sub-rows with low <= y < high (the same rule for both ends of a
    # vertex, so each row meets a closed outline an even number of times).
    first = np.clip(np.ceil((low - y0) * subrows - 0.5), 0, rows_total).astype(np.int64)
    last = np.clip(np.ceil((high - y0) * subrows - 0.5), 0, rows_total).astype(np.int64)
    counts = last - first
    total = int(counts.sum())
    if total <= 0:
        return coverage
    edge = np.repeat(np.arange(len(a)), counts)
    offsets = np.cumsum(counts) - counts
    row = first[edge] + (np.arange(total) - offsets[edge])
    y = y0 + (row + 0.5) / subrows
    ax, ay, bx, by = a[edge, 0], a[edge, 1], b[edge, 0], b[edge, 1]
    x = ax + (y - ay) * (bx - ax) / (by - ay)
    order = np.lexsort((x, row))
    x, row = x[order], row[order]
    if len(x) % 2:
        # Rounding at a vertex: drop the odd crossing rather than fill a whole row.
        x, row = x[:-1], row[:-1]
    left, right, span_row = x[0::2], x[1::2], row[0::2]
    valid = row[1::2] == span_row
    left = np.clip(left[valid] - x0, 0.0, float(width))
    right = np.clip(right[valid] - x0, 0.0, float(width))
    span_row = span_row[valid]
    stride = width + 2
    diff = np.zeros(rows_total * stride, dtype=np.float32)
    for position, sign in ((left, 1.0), (right, -1.0)):
        column = np.floor(position)
        fraction = (position - column).astype(np.float32)
        column = column.astype(np.int64)
        np.add.at(diff, span_row * stride + column, sign * (1.0 - fraction))
        np.add.at(diff, span_row * stride + column + 1, sign * fraction)
    spans = np.cumsum(diff.reshape(rows_total, stride)[:, :width], axis=1)
    coverage = spans.reshape(height, subrows, width).sum(axis=1, dtype=np.float32)
    coverage /= float(subrows)
    np.clip(coverage, 0.0, 1.0, out=coverage)
    return coverage


def stroke_coverage(paths, closed, line_width, box):
    """Coverage of lines ``line_width`` pixels wide along ``paths`` (round
    caps and joins) inside ``box``. ``closed`` tells, for each path, if it
    also goes back from its last point to the first."""
    x0, y0, x1, y1 = box
    coverage = np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
    radius = max(float(line_width), 0.05) / 2.0
    # Lines thinner than a pixel get fainter instead of thinner.
    strength = min(1.0, float(line_width)) if line_width < 1.0 else 1.0
    reach = max(radius, 0.5) + 1.0
    for path, is_closed in zip(paths, closed):
        points = [tuple(map(float, p)) for p in path]
        if len(points) == 1:
            points = points * 2
        segments = list(zip(points, points[1:]))
        if is_closed and len(points) > 2:
            segments.append((points[-1], points[0]))
        for (ax, ay), (bx, by) in segments:
            wx0 = max(int(math.floor(min(ax, bx) - reach)), x0)
            wy0 = max(int(math.floor(min(ay, by) - reach)), y0)
            wx1 = min(int(math.ceil(max(ax, bx) + reach)) + 1, x1)
            wy1 = min(int(math.ceil(max(ay, by) + reach)) + 1, y1)
            if wx1 <= wx0 or wy1 <= wy0:
                continue
            px = np.arange(wx0, wx1, dtype=np.float32)[None, :] + 0.5 - ax
            py = np.arange(wy0, wy1, dtype=np.float32)[:, None] + 0.5 - ay
            dx, dy = bx - ax, by - ay
            length2 = dx * dx + dy * dy
            if length2 > 1.0e-12:
                t = np.clip((px * dx + py * dy) / length2, 0.0, 1.0)
                distance = np.hypot(px - t * dx, py - t * dy)
            else:
                distance = np.hypot(px, py)
            value = np.clip(radius - distance + 0.5, 0.0, 1.0)
            if strength < 1.0:
                value *= strength
            window = coverage[wy0 - y0:wy1 - y0, wx0 - x0:wx1 - x0]
            np.maximum(window, value, out=window)
    return coverage


# -- running sums ----------------------------------------------------------------


def cumsum64(values, axis):
    """``np.cumsum(values, axis=axis, dtype=np.float64)``, the same sums.

    Along the first axis NumPy's cumsum walks the array one column at a time,
    many times slower than along the last one: adding whole rows gives the
    same values (the same additions, in the same order) much faster. The box
    blurs of the filters and the layer styles spend most of their time here.
    """
    values = np.asarray(values)
    if axis != 0 or values.ndim < 2 or values.shape[0] < 2:
        return np.cumsum(values, axis=axis, dtype=np.float64)
    total = np.empty(values.shape, dtype=np.float64)
    total[0] = values[0]
    for row in range(1, values.shape[0]):
        np.add(total[row - 1], values[row], out=total[row])
    return total


def window_sums(total, radius, axis):
    """Sums of ``2 * radius + 1`` values along ``axis`` from the running sums
    ``total`` of values padded with ``radius + 1`` before and ``radius`` after."""
    upper = [slice(None)] * total.ndim
    lower = [slice(None)] * total.ndim
    upper[axis] = slice(2 * radius + 1, total.shape[axis])
    lower[axis] = slice(0, total.shape[axis] - 2 * radius - 1)
    return total[tuple(upper)] - total[tuple(lower)]


# -- color -----------------------------------------------------------------------


def linear_to_srgb(value):
    value = max(0.0, float(value))
    if value <= 0.0031308:
        return value * 12.92
    return 1.055 * value ** (1.0 / 2.4) - 0.055


def srgb_to_linear_array(values):
    values = np.maximum(values, 0.0)
    return np.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4)


def linear_to_srgb_array(values):
    values = np.maximum(values, 0.0)
    return np.where(values <= 0.0031308, values * 12.92, 1.055 * np.power(values, 1.0 / 2.4) - 0.055)


def unpremultiply(pixels):
    """Straight colors of premultiplied RGBA ``pixels``, in place: the color
    divided by alpha, black where alpha is about 0 (the same values as
    ``np.where(alpha > 1e-6, rgb / alpha, 0)``, without its temporary arrays)."""
    alpha = pixels[..., 3:4]
    seen = alpha > 1.0e-6
    rgb = pixels[..., :3]
    np.divide(rgb, alpha, out=rgb, where=seen)
    np.copyto(rgb, 0.0, where=~seen)
    return pixels


# -- compositing -----------------------------------------------------------------


def blend(pixels, box, coverage, color, opacity=1.0, mode="MIX", premultiplied=False):
    """Blend ``color`` (r, g, b in the image's own color encoding) into
    ``pixels`` (h, w, 4) inside ``box``, weighted by ``coverage`` x ``opacity``.

    ``mode`` "MIX" paints over, "ERASE" lowers the alpha. ``premultiplied``
    tells how the image stores its colors (float images do). Only the
    covered pixels are touched."""
    x0, y0, x1, y1 = box
    target = pixels[y0:y1, x0:x1]
    amount = coverage * np.float32(opacity)
    rgb = np.asarray(color[:3], dtype=np.float32)
    if mode != "ERASE":
        # Fully covered pixels just take the color (the inside of fills).
        full = amount >= 1.0 - 1.0e-6
        if full.any():
            target[full] = np.append(rgb, np.float32(1.0))
            amount = np.where(full, np.float32(0.0), amount)
    touched = amount > 1.0e-6
    count = int(np.count_nonzero(touched))
    if not count:
        return
    if count > 0.4 * amount.size:
        # Most of the box: whole-array math is faster than gathering.
        where = (slice(None), slice(None))
        alpha = amount[..., None]
    else:
        where = np.nonzero(touched)
        alpha = amount[where][:, None]
    values = target[where]
    if mode == "ERASE":
        if premultiplied:
            values *= 1.0 - alpha
        else:
            values[:, 3:4] *= 1.0 - alpha
        target[where] = values
        return
    if premultiplied:
        values *= 1.0 - alpha
        values[:, :3] += rgb * alpha
        values[:, 3:4] += alpha
    else:
        over(values, rgb, alpha)
    target[where] = values


def over(target, rgb, alpha):
    """Straight-alpha "over" in place: ``rgb`` with ``alpha`` (..., 1) on
    ``target`` (..., 4)."""
    below = target[..., 3:4] * (1.0 - alpha)
    out_alpha = alpha + below
    safe = np.maximum(out_alpha, 1.0e-6)
    mixed = (rgb * alpha + target[..., :3] * below) / safe
    target[..., :3] = np.where(out_alpha > 1.0e-6, mixed, target[..., :3])
    target[..., 3:4] = out_alpha


def paste(pixels, source, mask, offset, premultiplied=False):
    """Blend ``source`` (h, w, 4, same encoding as ``pixels``) weighted by
    ``mask`` (h, w) with its lower left corner at the integer ``offset``.
    Parts outside the image are dropped. Returns the box written, or None."""
    height, width = pixels.shape[:2]
    sh, sw = source.shape[:2]
    ox, oy = int(offset[0]), int(offset[1])
    x0, y0 = max(ox, 0), max(oy, 0)
    x1, y1 = min(ox + sw, width), min(oy + sh, height)
    if x1 <= x0 or y1 <= y0:
        return None
    src = source[y0 - oy:y1 - oy, x0 - ox:x1 - ox]
    weight = mask[y0 - oy:y1 - oy, x0 - ox:x1 - ox][..., None].astype(np.float32)
    target = pixels[y0:y1, x0:x1]
    if premultiplied:
        src_weighted = src * weight
        target[:] = src_weighted + target * (1.0 - src_weighted[..., 3:4])
    else:
        over(target, src[..., :3], src[..., 3:4] * weight)
    return (x0, y0, x1, y1)


def clear(pixels, mask, box, premultiplied=False):
    """Erase ``pixels`` under ``mask`` (shape of ``box``) to transparent."""
    x0, y0, x1, y1 = box
    target = pixels[y0:y1, x0:x1]
    keep = (1.0 - mask)[..., None].astype(np.float32)
    if premultiplied:
        target *= keep
    else:
        target[..., 3:4] *= keep


def mask_box(mask, threshold=1.0e-4):
    """Smallest box (x0, y0, x1, y1) holding the mask's non-zero pixels, or None."""
    rows = np.flatnonzero((mask > threshold).any(axis=1))
    if not len(rows):
        return None
    columns = np.flatnonzero((mask > threshold).any(axis=0))
    return (int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1)


def affine_resample(source, matrix, offset, box):
    """Pixels of ``box`` (x0, y0, x1, y1) sampled from ``source`` (h, w, 4,
    straight alpha) through an affine map: an output pixel center q reads
    ``source`` at ``matrix @ q + offset`` (source pixel centers at i + 0.5).

    Bilinear, with colors weighted by alpha so transparent pixels do not
    darken the edges; outside ``source`` is transparent. Returns straight
    alpha pixels of shape (y1 - y0, x1 - x0, 4)."""
    x0, y0, x1, y1 = box
    height, width = source.shape[:2]
    qx = np.arange(x0, x1, dtype=np.float64)[None, :] + 0.5
    qy = np.arange(y0, y1, dtype=np.float64)[:, None] + 0.5
    (a, b), (c, d) = matrix
    sx = a * qx + b * qy + offset[0] - 0.5
    sy = c * qx + d * qy + offset[1] - 0.5
    ix = np.floor(sx).astype(np.int64)
    iy = np.floor(sy).astype(np.int64)
    fx = (sx - ix).astype(np.float32)[..., None]
    fy = (sy - iy).astype(np.float32)[..., None]
    padded = np.zeros((height + 2, width + 2, 4), dtype=np.float32)
    padded[1:-1, 1:-1, :3] = source[..., :3] * source[..., 3:4]
    padded[1:-1, 1:-1, 3] = source[..., 3]
    # Indices into the padded source (one transparent pixel all around).
    ix0 = np.clip(ix + 1, 0, width + 1)
    ix1 = np.clip(ix + 2, 0, width + 1)
    iy0 = np.clip(iy + 1, 0, height + 1)
    iy1 = np.clip(iy + 2, 0, height + 1)
    result = (
        padded[iy0, ix0] * (1.0 - fx) * (1.0 - fy)
        + padded[iy0, ix1] * fx * (1.0 - fy)
        + padded[iy1, ix0] * (1.0 - fx) * fy
        + padded[iy1, ix1] * fx * fy
    )
    alpha = result[..., 3:4]
    result[..., :3] = np.where(alpha > 1.0e-6, result[..., :3] / np.maximum(alpha, 1.0e-6), 0.0)
    return result
