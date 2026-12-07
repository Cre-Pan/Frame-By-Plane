"""Build the toolbar icon of the Grease Pencil Puppet tool.

Same ``.dat`` format and stroke style as ``make_shape_tool_icons.py``: a
white line pulled up into a hill by a green pushpin that floats just above
it.

Run with any Python 3:
    python tools/make_puppet_tool_icon.py
"""

import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_shape_tool_icons import GREEN, OUT, WHITE, stroke  # noqa: E402

LINE_WIDTH = 16.0


def _bezier(p0, p1, p2, p3, steps=48):
    points = []
    for k in range(steps + 1):
        t = k / steps
        s = 1.0 - t
        points.append(
            (
                s * s * s * p0[0] + 3 * s * s * t * p1[0] + 3 * s * t * t * p2[0] + t * t * t * p3[0],
                s * s * s * p0[1] + 3 * s * s * t * p1[1] + 3 * s * t * t * p2[1] + t * t * t * p3[1],
            )
        )
    return points


def _smoothstep(a, b, y):
    t = min(1.0, max(0.0, (y - a) / (b - a)))
    return t * t * (3.0 - 2.0 * t)


def _pin_half_width(y, bottom, top, radius=9.0):
    """Half width of the pushpin silhouette: wide base, narrow waist, head."""
    height = top - bottom
    u = (y - bottom) / height * 72.0  # profile designed on a 72 px tall pin
    if u < 18.0:
        width = 34.0
    elif u < 40.0:
        width = 34.0 + (16.0 - 34.0) * _smoothstep(18.0, 40.0, u)
    else:
        width = 16.0 + (27.0 - 16.0) * _smoothstep(40.0, 52.0, u)
    width *= height / 72.0
    r = radius * height / 72.0
    if y < bottom + r:
        width -= r - math.sqrt(max(0.0, r * r - (bottom + r - y) ** 2))
    if y > top - r:
        width -= r - math.sqrt(max(0.0, r * r - (y - (top - r)) ** 2))
    return width


def pushpin(center_x, needle_tip, bottom, top, color=GREEN):
    """Upright pushpin: a short white needle below a green head."""
    triangles = stroke([(center_x, needle_tip), (center_x, bottom + 4.0)], WHITE, 14.0)
    step = 1.5
    count = int((top - bottom) / step)
    ys = [bottom + k * (top - bottom) / count for k in range(count + 1)]
    for y0, y1 in zip(ys, ys[1:]):
        w0, w1 = _pin_half_width(y0, bottom, top), _pin_half_width(y1, bottom, top)
        p1, p2, p3, p4 = (center_x - w0, y0), (center_x + w0, y0), (center_x + w1, y1), (center_x - w1, y1)
        triangles += [((p1, p2, p3), color), ((p1, p3, p4), color)]
    return triangles


def triangles():
    hill = _bezier((24.0, 36.0), (80.0, 36.0), (90.0, 106.0), (128.0, 106.0))
    hill += _bezier((128.0, 106.0), (166.0, 106.0), (176.0, 36.0), (232.0, 36.0))[1:]
    # The needle stops short of the hill: the pin hovers, detached from the line.
    return stroke(hill, width=LINE_WIDTH) + pushpin(128.0, 140.0, 164.0, 236.0)


def write(path, tris):
    coords = bytearray()
    colors = bytearray()
    for corners, color in tris:
        for x, y in corners:
            coords += bytes((max(0, min(255, int(round(x)))), max(0, min(255, int(round(y))))))
            colors += bytes(color)
    path.write_bytes(b"VCO" + struct.pack("BBBBB", 0, 255, 255, 0, 0) + bytes(coords) + bytes(colors))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "ops.bgp.puppet.dat"
    write(path, triangles())
    print("wrote", path)


if __name__ == "__main__":
    main()
