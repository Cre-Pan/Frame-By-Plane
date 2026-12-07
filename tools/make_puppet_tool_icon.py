"""Build the toolbar icon of the Grease Pencil Puppet tool.

Same ``.dat`` format and stroke style as ``make_shape_tool_icons.py``: a
white bent stroke held by three pins. The anchor pins are white dots, the
pin being dragged is green with an arrow showing the pull.

Run with any Python 3:
    python tools/make_puppet_tool_icon.py
"""

import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_shape_tool_icons import GREEN, OUT, WHITE, _disc, stroke  # noqa: E402

PIN_RADIUS = 27.0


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




def _arrow(tail, head, color):
    angle = math.atan2(head[1] - tail[1], head[0] - tail[0])
    wing = 30.0
    left = (head[0] - wing * math.cos(angle - 0.7), head[1] - wing * math.sin(angle - 0.7))
    right = (head[0] - wing * math.cos(angle + 0.7), head[1] - wing * math.sin(angle + 0.7))
    return stroke([tail, head], color, 15.0) + stroke([left, head, right], color, 15.0)


def triangles():
    # A limb bent at the middle pin, like an arm being posed.
    start, middle, end = (34.0, 34.0), (104.0, 150.0), (206.0, 118.0)
    limb = _bezier(start, (44.0, 104.0), (62.0, 150.0), middle) + _bezier(middle, (146.0, 150.0), (180.0, 140.0), end)[1:]
    result = stroke(limb, width=16.0)
    result += _disc(start, PIN_RADIUS, WHITE) + _disc(middle, PIN_RADIUS, WHITE)
    result += _disc(end, PIN_RADIUS, GREEN)
    result += _arrow((end[0], end[1] + 44.0), (end[0], end[1] + 112.0), GREEN)
    return result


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
