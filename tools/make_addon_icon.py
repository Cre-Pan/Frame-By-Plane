"""Draw icon_fbp_addon.png: the Frame By Plane tile of the welcome splash.

A blue rounded tile with three planes stacked in depth, the same glyph the
splash draws (better_splash._glyph "PLANES"). Used where Blender menus show
the add-on itself, such as Add Scene Effect > Frame By Plane.

Usage: python tools/make_addon_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 64
SCALE = 8
TINT = (0.04, 0.46, 0.92)
OUTPUT = Path(__file__).resolve().parents[1] / "frame_by_plane" / "assets" / "icons" / "icon_fbp_addon.png"


def rgb(color, alpha=1.0):
    return tuple(round(c * 255) for c in color) + (round(alpha * 255),)


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def main():
    s = SIZE * SCALE
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, s - 1, s - 1), radius=s * 0.26, fill=rgb(TINT))
    white = (1.0, 1.0, 1.0)
    gap = max(1.0, s * 0.035)
    for index, alpha in enumerate((0.55, 0.78, 1.0)):
        off = index * s * 0.14
        px, py, pw, ph = s * 0.14 + off, s * 0.42 - off, s * 0.46, s * 0.34
        # The splash draws with y up; flip to image rows.
        top = s - (py + ph)
        if index:
            draw.rounded_rectangle((px - gap, top - gap, px + pw + gap, top + ph + gap), radius=s * 0.08, fill=rgb(TINT))
        draw.rounded_rectangle((px, top, px + pw, top + ph), radius=s * 0.06, fill=rgb(mix(TINT, white, alpha)))
    image.resize((SIZE, SIZE), Image.LANCZOS).save(OUTPUT)
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
