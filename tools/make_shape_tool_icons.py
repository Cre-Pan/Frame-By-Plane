"""Build the toolbar icons of the Grease Pencil shape tools.

Blender toolbar icons for add-on tools are ``.dat`` files: a "VCO" header
and colored triangles on a 256x256 grid. Each icon is drawn here from lines
and arcs with round caps, as in the design: a green "+" at the top left and
the white shape.

Run with any Python 3:
    python tools/make_shape_tool_icons.py
"""

import math
import struct
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "frame_by_plane" / "assets" / "icons" / "tools"
WHITE = (229, 229, 229, 255)
GREEN = (117, 255, 175, 255)
WIDTH = 13.0


def _circle(center, radius, steps=14):
    return [
        (center[0] + radius * math.cos(2.0 * math.pi * k / steps), center[1] + radius * math.sin(2.0 * math.pi * k / steps))
        for k in range(steps)
    ]


def _disc(center, radius, color):
    ring = _circle(center, radius)
    return [((center, ring[k], ring[(k + 1) % len(ring)]), color) for k in range(len(ring))]


def stroke(points, color=WHITE, width=WIDTH, closed=False):
    """Triangles of a polyline with round joins and caps."""
    half = width / 2.0
    triangles = []
    segments = list(zip(points, points[1:] + (points[:1] if closed else [])))
    for a, b in segments:
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 1.0e-6:
            continue
        nx, ny = -dy / length * half, dx / length * half
        p1, p2 = (a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny)
        p3, p4 = (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)
        triangles += [((p1, p2, p3), color), ((p1, p3, p4), color)]
    for p in points:
        triangles += _disc(p, half, color)
    return triangles


def arc(center, radius, start, end, steps=24):
    return [
        (center[0] + radius * math.cos(start + (end - start) * k / steps), center[1] + radius * math.sin(start + (end - start) * k / steps))
        for k in range(steps + 1)
    ]


def plus():
    cx, cy, arm = 46.0, 210.0, 27.0
    return stroke([(cx - arm, cy), (cx + arm, cy)], GREEN, 14.0) + stroke([(cx, cy - arm), (cx, cy + arm)], GREEN, 14.0)


def rounded_polygon(vertices, radius):
    """Outline of a polygon with round corners."""
    result = []
    count = len(vertices)
    for i, v in enumerate(vertices):
        p, n = vertices[i - 1], vertices[(i + 1) % count]
        a = (v[0] + (p[0] - v[0]) * radius, v[1] + (p[1] - v[1]) * radius)
        b = (v[0] + (n[0] - v[0]) * radius, v[1] + (n[1] - v[1]) * radius)
        for k in range(7):
            t = k / 6.0
            s = 1.0 - t
            result.append((s * s * a[0] + 2 * s * t * v[0] + t * t * b[0], s * s * a[1] + 2 * s * t * v[1] + t * t * b[1]))
    return result


def star_vertices(center, outer, inner, points=5):
    vertices = []
    for k in range(points * 2):
        angle = math.pi / 2.0 + math.pi * k / points
        r = outer if k % 2 == 0 else inner
        vertices.append((center[0] + r * math.cos(angle), center[1] + r * math.sin(angle)))
    return vertices


def icons():
    c = (150.0, 100.0)
    return {
        "line": stroke([(78.0, 28.0), (222.0, 172.0)]),
        "arc": stroke(arc((222.0, 28.0), 140.0, math.pi, math.pi / 2.0)),
        "arrow": stroke([(78.0, 28.0), (218.0, 168.0)]) + stroke([(160.0, 172.0), (220.0, 172.0), (220.0, 112.0)]),
        "rectangle": stroke(rounded_polygon([(82.0, 30.0), (222.0, 30.0), (222.0, 170.0), (82.0, 170.0)], 0.1), closed=True),
        "ellipse": stroke(_circle(c, 76.0, 48), closed=True),
        "polygon": stroke(rounded_polygon([(150.0, 176.0), (226.0, 38.0), (74.0, 38.0)], 0.12), closed=True),
        "star": stroke(rounded_polygon(star_vertices((150.0, 98.0), 82.0, 40.0), 0.2), closed=True),
        "polyline": stroke([(80.0, 24.0), (80.0, 92.0), (150.0, 92.0), (150.0, 160.0), (224.0, 160.0)]),
        "smooth": stroke(
            [(80.0 + 140.0 * t, 40.0 + 120.0 * t + 34.0 * math.sin(t * 3.0 * math.pi)) for t in (k / 40.0 for k in range(41))]
        ),
    }


def write(name, triangles):
    triangles = triangles + plus()
    coords = bytearray()
    colors = bytearray()
    for corners, color in triangles:
        for x, y in corners:
            coords += bytes((max(0, min(255, int(round(x)))), max(0, min(255, int(round(y))))))
            colors += bytes(color)
    data = b"VCO" + struct.pack("BBBBB", 0, 255, 255, 0, 0) + bytes(coords) + bytes(colors)
    (OUT / ("ops.fbp.shape_" + name + ".dat")).write_bytes(data)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, triangles in icons().items():
        write(name, triangles)
    print("wrote", len(icons()), "icons to", OUT)


if __name__ == "__main__":
    main()
