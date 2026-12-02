"""Grease Pencil mask raster: the fast paths must match the reference math.

The fill parity runs as a scanline and dot strokes rasterize only near their
points. Both must give exactly the alpha of the per-pixel reference, at every
resolution, with Blur, Expand and Threshold, including contours that pass
through pixel centres. Dense lines are simplified below a fraction of a pixel
before rasterizing: their distance field must stay within that tolerance.

Run inside Blender (NumPy is bundled) or any Python with NumPy:

    blender -b --factory-startup --python tests/gp_mask_raster_regression.py
"""

import importlib
import math
import os
import random
import sys
import traceback
import types
from pathlib import Path


PACKAGE_NAME = os.environ.get("FBP_TEST_PACKAGE", "frame_by_plane")
if PACKAGE_NAME == "frame_by_plane" and PACKAGE_NAME not in sys.modules:
    # The raster module is pure Python + NumPy: load it without registering
    # the add-on so the test also runs outside Blender.
    package = types.ModuleType(PACKAGE_NAME)
    package.__path__ = [str(Path(__file__).resolve().parents[1])]
    sys.modules[PACKAGE_NAME] = package
raster = importlib.import_module(f"{PACKAGE_NAME}.gp_mask_raster")
np = raster.numpy_module()


def reference_parity(contour_closed, grid_x, grid_y):
    inside = np.zeros((grid_y.shape[0], grid_x.shape[1]), dtype=bool)
    previous = contour_closed[-1]
    for current in contour_closed:
        x1, y1 = previous
        x2, y2 = current
        previous = current
        crossing = (y1 > grid_y) != (y2 > grid_y)
        denom = np.float32(y2 - y1)
        if abs(float(denom)) <= 1.0e-12:
            denom = np.float32(1.0e-12)
        intersection = (x2 - x1) * (grid_y - y1) / denom + x1
        inside ^= crossing & (grid_x < intersection)
    return inside


class Canvas:
    fbp_gp_mask_stroke_width = 0.002
    fbp_gp_mask_threshold = 0.5
    fbp_gp_mask_feather = 0.0
    fbp_gp_mask_expand = 0.0

    def __init__(self):
        self.explicit = set()

    def is_property_set(self, name):
        return name in self.explicit


class Geometry:
    def __init__(self, fill_groups, polylines, bounds):
        self.fill_groups = fill_groups
        self.polylines = polylines
        self.bounds = bounds


def check_parity():
    rng = random.Random(3)
    for trial in range(300):
        resolution = rng.choice((8, 16, 64, 128, 257, 512))
        bounds = rng.choice(((-1.0, 1.0, -1.0, 1.0), (-0.7, 1.3, -0.4, 0.9)))
        grid_x, grid_y = raster._grid_numpy(bounds, resolution, np)
        count = rng.randint(3, 60)
        if trial % 3 == 0:
            # Vertices on pixel centres exercise every tie in the edge test.
            points = [
                (float(grid_x[0, rng.randrange(resolution)]), float(grid_y[rng.randrange(resolution), 0]))
                for _ in range(count)
            ]
        else:
            points = [
                (rng.uniform(bounds[0] - 0.2, bounds[1] + 0.2), rng.uniform(bounds[2] - 0.2, bounds[3] + 0.2))
                for _ in range(count)
            ]
        if trial % 5 == 0:
            points.insert(2, points[1])  # zero-length edge
        contour = raster._closed_contour(points)
        window = raster._contour_parity_window(contour, grid_x, grid_y, resolution, np)
        expected = reference_parity(contour, grid_x, grid_y)
        actual = np.zeros_like(expected)
        if window is not None:
            y0, y2, x0, x2, parity = window
            actual[y0:y2, x0:x2] = parity
        assert np.array_equal(actual, expected), (trial, resolution, int((actual != expected).sum()))


def reference_alpha(geometry, canvas, resolution):
    """Per-pixel parity and full-field dot distances, as before the fast paths."""
    original_parity = raster._contour_parity_window
    original_band = raster._point_band_numpy

    def dense_parity(contour, grid_x, grid_y, res, np_module):
        inside = reference_parity(contour, grid_x, grid_y)
        return 0, res, 0, res, inside

    def full_field(points, width, grid_x, grid_y, res, np_module, _bounds, _band, out=None):
        signed = np_module.float32(width) - raster._distance_to_points_numpy(points, grid_x, grid_y, res, np_module)
        if out is not None:
            np_module.maximum(out, signed, out=out)
            return out
        return signed

    raster._contour_parity_window = dense_parity
    raster._point_band_numpy = full_field
    try:
        return raster.generate_base_alpha(geometry, canvas, resolution)
    finally:
        raster._contour_parity_window = original_parity
        raster._point_band_numpy = original_band


def check_alpha():
    rng = random.Random(7)
    bounds = (-1.0, 1.0, -0.6, 0.6)
    for trial in range(80):
        resolution = rng.choice((64, 128, 256, 512))
        canvas = Canvas()
        if trial % 2:
            canvas.fbp_gp_mask_feather = rng.uniform(0.0, 0.05)
            canvas.explicit.add("fbp_gp_mask_feather")
        if trial % 3 == 0:
            canvas.fbp_gp_mask_expand = rng.uniform(-0.05, 0.05)
            canvas.explicit.add("fbp_gp_mask_expand")
        if trial % 4 == 0:
            canvas.fbp_gp_mask_threshold = rng.uniform(0.0, 1.0)
        fill_groups = tuple(
            tuple(
                tuple((rng.uniform(-1.1, 1.1), rng.uniform(-0.7, 0.7)) for _ in range(rng.randint(3, 40)))
                for _ in range(rng.randint(1, 3))
            )
            for _ in range(rng.randint(0, 3))
        )
        polylines = []
        for _ in range(rng.randint(0, 6)):
            count = rng.choice((1, 1, 2, 5, 30))
            anchor = (rng.uniform(-1.0, 1.0), rng.uniform(-0.6, 0.6))
            points = tuple(
                anchor if count < 3 and rng.random() < 0.5 else (rng.uniform(-1.0, 1.0), rng.uniform(-0.6, 0.6))
                for _ in range(count)
            )
            width = rng.choice((0.01, tuple(rng.uniform(0.001, 0.03) for _ in range(count))))
            polylines.append((points, rng.random() < 0.3, width))
        geometry = Geometry(fill_groups, tuple(polylines), bounds)
        actual = raster.generate_base_alpha(geometry, canvas, resolution)
        expected = reference_alpha(geometry, canvas, resolution)
        assert np.array_equal(actual, expected), (trial, resolution, float(np.abs(actual - expected).max()))


def check_large_fill():
    """A dense freehand fill used to cost edges x pixels; it must stay exact."""
    count = 2000
    contour = tuple(
        (
            0.8 * math.cos(math.tau * i / count) * (1.0 + 0.1 * math.sin(7.0 * math.tau * i / count)),
            0.8 * math.sin(math.tau * i / count),
        )
        for i in range(count)
    )
    geometry = Geometry(((contour,),), (), (-1.0, 1.0, -1.0, 1.0))
    actual = raster.generate_base_alpha(geometry, Canvas(), 1024)
    expected = reference_alpha(geometry, Canvas(), 1024)
    assert np.array_equal(actual, expected)


def check_simplify():
    """Simplified dense strokes stay within the tolerance of the full stroke."""
    rng = random.Random(11)
    bounds = (-1.0, 1.0, -1.0, 1.0)
    resolution = 512
    grid_x, grid_y = raster._grid_numpy(bounds, resolution, np)
    step = raster._axis_step(bounds, resolution)
    polylines = []
    for _ in range(12):
        count = rng.choice((9, 40, 300))
        cx, cy, radius = rng.uniform(-0.6, 0.6), rng.uniform(-0.6, 0.6), rng.uniform(0.05, 0.3)
        points = tuple(
            (
                cx + radius * math.cos(math.tau * i / count) + rng.uniform(-0.3, 0.3) * step,
                cy + radius * math.sin(math.tau * i / count) + rng.uniform(-0.3, 0.3) * step,
            )
            for i in range(count)
        )
        widths = tuple(0.01 + 0.005 * math.sin(i * 0.1) for i in range(count))
        polylines.append((points, rng.random() < 0.5, widths))
    original = raster._SIMPLIFY_PIXELS
    try:
        raster._SIMPLIFY_PIXELS = 0.0
        full = raster._line_signed_distance_numpy(polylines, bounds, resolution, 0.002, np, 0.05, grid_x, grid_y)
        raster._SIMPLIFY_PIXELS = original
        simple = raster._line_signed_distance_numpy(polylines, bounds, resolution, 0.002, np, 0.05, grid_x, grid_y)
    finally:
        raster._SIMPLIFY_PIXELS = original
    near = (full > -0.05) | (simple > -0.05)
    error = float(np.abs(full[near] - simple[near]).max())
    assert error <= 2.0 * original * step + 1.0e-6, (error, original * step)
    reduced = sum(
        len(raster._simplify_polyline(points, widths, original * step, np)[0])
        for points, _cyclic, widths in polylines
    )
    assert reduced < sum(len(points) for points, _cyclic, _widths in polylines)


def check_threshold_continuous():
    """Threshold moves the soft edge smoothly; 0.5 is the identity."""
    contour = ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5))
    geometry = Geometry(((contour,),), (), (-1.0, 1.0, -1.0, 1.0))
    canvas = Canvas()
    canvas.fbp_gp_mask_feather = 0.2
    canvas.explicit.add("fbp_gp_mask_feather")
    previous = None
    for value in (0.0, 0.25, 0.49, 0.5, 0.51, 0.75, 1.0):
        canvas.fbp_gp_mask_threshold = value
        coverage = float(raster.generate_base_alpha(geometry, canvas, 128).mean())
        if previous is not None:
            assert coverage <= previous + 1.0e-6, (value, coverage, previous)
            if value in (0.5, 0.51):
                assert previous - coverage < 0.01, (value, coverage, previous)
        previous = coverage
    canvas.fbp_gp_mask_threshold = 0.5
    identity = raster.generate_base_alpha(geometry, canvas, 128)
    assert raster._threshold_ramp(0.5) == (0.0, 1.0)
    assert float(identity.max()) == 1.0


try:
    if np is None:
        raise RuntimeError("NumPy is required for the Grease Pencil mask raster test")
    check_parity()
    check_alpha()
    check_large_fill()
    check_simplify()
    check_threshold_continuous()
    print("FBPTEST gp_mask_raster: PASS")
except Exception:
    traceback.print_exc()
    raise
