"""Extend in Edge Pixel mode must repeat the pixel at the crop edge.

Regression: after Crop or Crop Alpha, the faces added by Extend (Edge Pixel)
all sampled the crop line itself, which lies between the last kept pixel and
the first cropped one. With Closest interpolation the border came out
speckled with the cropped pixels (after Crop Alpha: transparent dots), with
Linear it was a half-transparent blend. They now sample the centre of the
last pixel inside the crop, and older files are rebuilt on load.
"""

import importlib
import math
import os
import struct
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

import bpy


INSTALLED_PACKAGE = os.environ.get("FBP_TEST_INSTALLED") == "1"
PACKAGE_NAME = os.environ.get(
    "FBP_TEST_PACKAGE",
    "bl_ext.fbp_audit.frame_by_plane" if INSTALLED_PACKAGE else "frame_by_plane",
)
if not INSTALLED_PACKAGE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


def use_bundled_pillow():
    """From the source tree Pillow is not installed (the extension installs it
    from ``wheels/``): unpack this platform's wheel so Crop Alpha can read
    the image's alpha."""
    try:
        import PIL  # noqa: F401
        return
    except ImportError:
        pass
    import platform
    import zipfile
    tags = {
        ("Linux", "x86_64"): "manylinux", ("Darwin", "arm64"): "macosx_11_0_arm64",
        ("Darwin", "x86_64"): "macosx_10_13_x86_64", ("Windows", "AMD64"): "win_amd64",
        ("Windows", "ARM64"): "win_arm64",
    }
    tag = tags.get((platform.system(), platform.machine()))
    wheels = Path(__file__).resolve().parents[1] / "wheels"
    for wheel in sorted(wheels.glob("pillow-*.whl")):
        if tag and tag in wheel.name:
            target = Path(tempfile.mkdtemp(prefix="fbp_pillow_"))
            with zipfile.ZipFile(wheel) as archive:
                archive.extractall(target)
            sys.path.insert(0, str(target))
            return



if not INSTALLED_PACKAGE:
    use_bundled_pillow()
addon = importlib.import_module(PACKAGE_NAME)

SIZE = 40
BORDER = 8
RED, BLUE, YELLOW, CYAN, GREEN = (
    (255, 0, 0, 255), (0, 0, 255, 255), (255, 255, 0, 255), (0, 255, 255, 255), (0, 160, 0, 255),
)


def pixel(x, y):
    """Transparent magenta border; the visible square has coloured sides."""
    if x < BORDER or x >= SIZE - BORDER or y < BORDER or y >= SIZE - BORDER:
        return (255, 0, 255, 0)
    if x == BORDER:
        return RED
    if x == SIZE - BORDER - 1:
        return BLUE
    if y == BORDER:
        return YELLOW
    if y == SIZE - BORDER - 1:
        return CYAN
    return GREEN


def write_png(path):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    # PNG rows run top to bottom; ``pixel`` uses Blender's bottom-up rows.
    raw = b"".join(
        b"\x00" + b"".join(bytes(pixel(x, SIZE - 1 - y)) for x in range(SIZE))
        for y in range(SIZE)
    )
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def extension_faces(rig):
    """(u, v) of every face outside the cropped image, with its side."""
    plane = rig.fbp_plane_target
    mesh = plane.data
    uv = mesh.uv_layers.active.data
    xs = sorted({round(vertex.co.x, 6) for vertex in mesh.vertices})
    ys = sorted({round(vertex.co.y, 6) for vertex in mesh.vertices})
    inner_x = (xs[1], xs[-2])
    inner_y = (ys[1], ys[-2])
    result = []
    for poly in mesh.polygons:
        center = poly.center
        outside_x = center.x < inner_x[0] or center.x > inner_x[1]
        outside_y = center.y < inner_y[0] or center.y > inner_y[1]
        if not (outside_x or outside_y):
            continue
        us = {round(uv[index].uv[0], 7) for index in poly.loop_indices}
        vs = {round(uv[index].uv[1], 7) for index in poly.loop_indices}
        side = (
            ("left" if center.x < inner_x[0] else "right" if center.x > inner_x[1] else ""),
            ("bottom" if center.y < inner_y[0] else "top" if center.y > inner_y[1] else ""),
        )
        result.append((side, us, vs))
    return result


def check_edge_pixels(rig, label, expected):
    faces = extension_faces(rig)
    assert len(faces) == 8, (label, len(faces))
    for side, us, vs in faces:
        # Edge Pixel: one sample per axis for an outside axis.
        for outside, values in ((side[0], us), (side[1], vs)):
            if not outside:
                continue
            assert len(values) == 1, (label, side, values)
            (value,) = values
            texel = value * SIZE
            assert abs(texel - math.floor(texel) - 0.5) < 1.0e-4, (
                label, side, value, "samples a pixel border, not a pixel centre",
            )
        if side[0] and not side[1]:
            (u,) = us
            assert pixel(int(u * SIZE), SIZE // 2) == expected[side[0]], (label, side, u)
        if side[1] and not side[0]:
            (v,) = vs
            assert pixel(SIZE // 2, int(v * SIZE)) == expected[side[1]], (label, side, v)
        if side[0] and side[1]:
            (u,) = us
            (v,) = vs
            assert pixel(int(u * SIZE), int(v * SIZE))[3] == 255, (label, side, u, v)


if not INSTALLED_PACKAGE:
    addon.register()
temporary = []
try:
    builder = importlib.import_module(f"{PACKAGE_NAME}.builder")
    operator_import = importlib.import_module(f"{PACKAGE_NAME}.operator_import")
    operator_procedural = importlib.import_module(f"{PACKAGE_NAME}.operator_procedural")
    for operator_class in (operator_import.FBP_OT_ImportSequence, operator_procedural.FBP_OT_CropAlpha):
        if getattr(bpy.types, operator_class.__name__, None) is None:
            bpy.utils.register_class(operator_class)
            temporary.append(operator_class)

    workdir = Path(tempfile.mkdtemp(prefix="fbp_edge_pixel_"))
    write_png(workdir / "art.png")
    assert bpy.ops.fbp.import_sequence(
        'EXEC_DEFAULT', synchronous=True, filepath=str(workdir / "art.png"),
        directory=str(workdir), files=[{"name": "art.png"}], media_filter='IMAGES',
    ) == {'FINISHED'}
    (rig,) = [obj for obj in bpy.context.scene.objects if bool(getattr(obj, "is_fbp_control", False))]
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig

    sides = {"left": RED, "right": BLUE, "bottom": YELLOW, "top": CYAN}

    # Crop Alpha: the pixels just past the crop are transparent.
    assert bpy.ops.fbp.crop_alpha() == {'FINISHED'}
    assert abs(rig.fbp_crop_left - 2.0 * BORDER / SIZE) < 1.0e-4, rig.fbp_crop_left
    rig.fbp_extend_mode = 'EDGE'
    for name in ("left", "right", "bottom", "top"):
        setattr(rig, f"fbp_extend_{name}", 0.5)
    check_edge_pixels(rig, "crop alpha", sides)

    # Crop that is not on a pixel border keeps the partly visible pixel.
    rig.fbp_crop_left = 2.0 * (BORDER + 0.4) / SIZE
    rig.fbp_crop_right = 2.0 * (BORDER + 0.4) / SIZE
    rig.fbp_crop_bottom = 2.0 * (BORDER + 0.6) / SIZE
    rig.fbp_crop_top = 2.0 * (BORDER + 0.6) / SIZE
    check_edge_pixels(rig, "crop inside a pixel", sides)

    # Crop deeper inside: the green pixels become the edge.
    for name in ("left", "right", "bottom", "top"):
        setattr(rig, f"fbp_crop_{name}", 2.0 * (BORDER + 3) / SIZE)
    check_edge_pixels(rig, "crop inside", {name: GREEN for name in sides})

    # Repeat modes still tile from the crop line.
    rig.fbp_extend_mode = 'REPEAT'
    uvs = {round(loop.uv[0], 6) for loop in rig.fbp_plane_target.data.uv_layers.active.data}
    assert round(2.0 * (BORDER + 3) / SIZE / 2.0, 6) in uvs, uvs
    rig.fbp_extend_mode = 'EDGE'
    check_edge_pixels(rig, "back to Edge Pixel", {name: GREEN for name in sides})

    # A file saved by an earlier version sampled the crop line: rebuilt on load.
    plane = rig.fbp_plane_target
    u0 = rig.fbp_crop_left / 2.0
    for loop in plane.data.uv_layers.active.data:
        if abs(loop.uv[0] - (u0 + 0.5 / SIZE)) < 1.0e-6:
            loop.uv[0] = u0
    plane["fbp_crop_extend_contract_version"] = builder.FBP_CROP_EXTEND_CONTRACT_VERSION - 1
    location = rig.location.copy()
    assert builder.fbp_upgrade_edge_pixel_extend_meshes() == 1
    assert builder.fbp_upgrade_edge_pixel_extend_meshes() == 0
    assert (rig.location - location).length < 1.0e-6
    check_edge_pixels(rig, "upgraded on load", {name: GREEN for name in sides})
    print("FBPTEST edge_pixel_crop: PASS")
except Exception:
    traceback.print_exc()
    raise
finally:
    for operator_class in reversed(temporary):
        try:
            bpy.utils.unregister_class(operator_class)
        except RuntimeError:
            pass
    if not INSTALLED_PACKAGE:
        try:
            addon.unregister()
        except Exception:
            traceback.print_exc()
