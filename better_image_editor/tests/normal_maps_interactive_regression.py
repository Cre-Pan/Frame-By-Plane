"""Normal Map panel: generated maps that follow their source, PBR Set, tools
and Paint Direction.

- Generate Normal Map with New Image makes a linked map: changing its settings
  draws it again, and with Live on it follows its source when the source is
  painted (shown in an editor); with Live off it does not.
- PBR Set makes Normal, Ambient Occlusion, Curvature and Roughness maps and a
  material with them wired to a Principled BSDF.
- Flip Green, Normalize and Blend Normal Map change the normal map as data,
  each as one Ctrl+Z.
- Paint Direction sets the brush color to the normal of a direction.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl \\
        --python better_image_editor/tests/normal_maps_interactive_regression.py

Blender exits with code 1 when a check fails.
"""

import ctypes
import importlib
import math
import os
import sys
import traceback

import bpy
import numpy as np

PACKAGE_NAME = os.environ.get("BIE_TEST_PACKAGE", "bl_ext.user_default.better_image_editor")
import addon_utils  # noqa: E402

addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
normal_maps = importlib.import_module(PACKAGE_NAME + ".normal_maps")

SIZE = 64
FAILS = []
STATE = {}
ESSENTIALS = "brushes/essentials_brushes-mesh_texture.blend/Brush/"

_X11 = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X11.XOpenDisplay.restype = ctypes.c_void_p
_DISPLAY = ctypes.c_void_p(_X11.XOpenDisplay(None))


def x_move(x, y):
    window = bpy.context.window_manager.windows[0]
    region = next(r for r in STATE["area"].regions if r.type == "WINDOW")
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, int(window.x + region.x + x), int(window.height - region.y - y), 0)
    _X11.XFlush(_DISPLAY)


def x_button(press):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, 1, 1 if press else 0, 0)
    _X11.XFlush(_DISPLAY)


def log(*args):
    print("BIETEST", *args, flush=True)


def check(name, ok, detail=""):
    print("BIETEST", "PASS" if ok else "FAIL", name, "" if ok else detail, flush=True)
    if not ok:
        FAILS.append(name)


def override():
    window, area = STATE["window"], STATE["area"]
    region = next(r for r in area.regions if r.type == "WINDOW")
    return bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region)


def op(name, **kwargs):
    module, _, function = name.partition(".")
    with override():
        return getattr(getattr(bpy.ops, module), function)("EXEC_DEFAULT", **kwargs)


def pixels(image):
    width, height = image.size
    values = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(values)
    return values.reshape(height, width, 4)


def set_pixels(image, values):
    image.pixels.foreach_set(np.ascontiguousarray(values, dtype=np.float32).ravel())
    image.update()


def gray(values):
    result = np.ones((SIZE, SIZE, 4), dtype=np.float32)
    result[..., :3] = np.asarray(values, dtype=np.float32)[..., None]
    return result


def undo():
    with override():
        bpy.ops.ed.undo()


def run():
    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.type = "IMAGE_EDITOR"
    space = area.spaces.active
    STATE.update(window=window, area=area)
    check("the Normal Map panel is registered", hasattr(bpy.types, "BIE_PT_normal_map"))

    y, x = np.mgrid[0:SIZE, 0:SIZE].astype(np.float32)
    ramp = gray(x / (SIZE - 1))
    height = bpy.data.images.new("BIE Height", SIZE, SIZE, alpha=True)
    height.colorspace_settings.is_data = True
    set_pixels(height, ramp)
    space.image = height
    space.show_region_ui = False
    yield 0.5
    x_move(30, 30)  # focus the window, as a person would
    yield 0.2
    x_button(True)
    x_button(False)
    yield 0.3
    space.mode = "PAINT"
    yield 0.5
    space.show_region_ui = False

    # -- a linked, live normal map
    op("bie.image_filter_normal_map", strength=4.0, new_image=True, live=True)
    normal = space.image
    settings = normal.bie_map
    check("Generate makes a linked normal map", normal != height and settings.kind == "NORMAL" and settings.source == height,
          (normal.name, settings.kind, settings.source))
    check("with the dialog's settings", abs(settings.strength - 4.0) < 1.0e-6 and settings.live)
    check("the map is a ramp's normal map", float(pixels(normal)[4:-4, 4:-4, 0].max()) < 0.45)

    settings.convention = "DIRECTX"
    check("a setting draws it again", np.allclose(pixels(normal)[4:-4, 4:-4, 1], 0.5, atol=2.0 / 255.0))
    rise = gray(y / (SIZE - 1))
    space.image = height  # painting the source
    set_pixels(height, rise)
    yield 1.0
    green = float(pixels(normal)[32, 32, 1])
    check("Live: the map follows its source", green > 0.55, green)  # DirectX: up is green down

    settings.live = False
    set_pixels(height, ramp)
    yield 1.0
    check("Live off: the map stays", abs(float(pixels(normal)[32, 32, 1]) - green) < 1.0e-3)
    space.image = normal
    op("bie.normal_map_refresh")
    check("Update Map draws it now", float(pixels(normal)[4:-4, 4:-4, 0].max()) < 0.45)

    # -- a real stroke on the source: the map follows while the button is down
    settings.convention = "OPENGL"
    settings.live = True
    black = gray(np.zeros((SIZE, SIZE)))
    set_pixels(height, black)
    space.image = height
    with override():
        bpy.ops.brush.asset_activate(
            asset_library_type="ESSENTIALS", asset_library_identifier="",
            relative_asset_identifier=ESSENTIALS + "Paint Hard",
        )
        bpy.ops.image.view_all(fit_view=True)
    yield 0.6
    paint = bpy.context.scene.tool_settings.image_paint.unified_paint_settings
    paint.size = 40
    paint.color = (1.0, 1.0, 1.0)
    region = next(r for r in area.regions if r.type == "WINDOW")
    cx, cy = region.width // 2, region.height // 2
    yield 0.6  # the map is flat
    flat_before = float(abs(pixels(normal)[..., :2] - 0.5).max())
    x_move(cx - 150, cy)
    yield 0.15
    x_button(True)
    yield 0.15
    for i in range(1, 11):
        x_move(cx - 150 + 30 * i, cy)
        yield 0.05
    yield 1.0
    during = float(abs(pixels(normal)[..., :2] - 0.5).max())
    x_button(False)
    yield 0.6
    check("a real stroke on the source: the map was flat", flat_before < 0.01, flat_before)
    check("and follows the stroke before the button is up", during > 0.1, during)
    check("and after it", float(abs(pixels(normal)[..., :2] - 0.5).max()) > 0.1)

    # -- PBR Set from a pit in the middle
    pit = gray(np.clip(np.hypot(x - 32.0, y - 32.0) / 12.0, 0.0, 1.0))
    photo = bpy.data.images.new("BIE Photo", SIZE, SIZE, alpha=True)
    set_pixels(photo, pit)
    space.image = photo
    count = len(bpy.data.images)
    op("bie.normal_map_pbr_set", smooth=0.0, material=True)
    made = [image for image in bpy.data.images if image.bie_map.kind != "NONE" and image.bie_map.source == photo]
    kinds = sorted(image.bie_map.kind for image in made)
    check("PBR Set makes four maps", len(bpy.data.images) == count + 4 and kinds == ["AO", "CURVATURE", "NORMAL", "ROUGHNESS"], kinds)
    maps = {image.bie_map.kind: image for image in made}
    check("all Non-Color and packed", all(image.colorspace_settings.is_data and image.packed_file is not None for image in made))
    ao = pixels(maps["AO"])
    check("Ambient Occlusion is dark in the pit", float(ao[32, 32, 0]) < float(ao[2, 2, 0]) - 0.1, (float(ao[32, 32, 0]), float(ao[2, 2, 0])))
    curvature = pixels(maps["CURVATURE"])
    check("Curvature is dark in the groove, gray on flat", float(curvature[32, 32, 0]) < 0.45 and abs(float(curvature[2, 2, 0]) - 0.5) < 0.02,
          (float(curvature[32, 32, 0]), float(curvature[2, 2, 0])))
    rough = pixels(maps["ROUGHNESS"])
    check("Roughness is higher where it is darker", float(rough[32, 32, 0]) > float(rough[2, 2, 0]))
    material = bpy.data.materials.get("BIE Photo_PBR")
    ok = material is not None
    if ok:
        bsdf = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        ok = all(bsdf.inputs[name].is_linked for name in ("Base Color", "Roughness", "Normal"))
        images = {n.image for n in material.node_tree.nodes if n.type == "TEX_IMAGE"}
        ok = ok and set(maps.values()) | {photo} == images
    check("and a material with them wired", ok, material and material.name)

    # -- tools
    normals = bpy.data.images.new("BIE Normals", SIZE, SIZE, alpha=True)
    normals.colorspace_settings.is_data = True
    tilted = np.ones((SIZE, SIZE, 4), dtype=np.float32)
    tilted[..., :3] = normal_maps.direction_color(math.radians(30.0), math.radians(40.0))
    set_pixels(normals, tilted)
    space.image = normals
    with override():
        bpy.ops.ed.undo_push(message="normals")
    op("bie.normal_map_flip_green")
    check("Flip Green inverts green only", np.allclose(pixels(normals)[..., 1], 1.0 - tilted[..., 1], atol=1.0 / 255.0)
          and np.allclose(pixels(normals)[..., 0], tilted[..., 0], atol=1.0 / 255.0))
    undo()
    yield 0.2
    check("Flip Green is one Ctrl+Z", np.allclose(pixels(normals), tilted, atol=1.0 / 255.0))

    long = np.array(tilted, copy=True)
    long[..., :3] = 0.5 + (tilted[..., :3] - 0.5) * 0.5  # too short
    set_pixels(normals, long)
    op("bie.normal_map_normalize")
    lengths = np.linalg.norm(pixels(normals)[..., :3] * 2.0 - 1.0, axis=-1)
    check("Normalize makes unit normals", np.allclose(lengths, 1.0, atol=0.02), (float(lengths.min()), float(lengths.max())))
    check("in the same direction", np.allclose(pixels(normals)[..., :3], tilted[..., :3], atol=2.0 / 255.0))

    flat = np.ones((SIZE, SIZE, 4), dtype=np.float32)
    flat[..., :3] = (0.5, 0.5, 1.0)
    blended = normal_maps.blend_normals(flat, tilted)
    check("Blend: a flat base gives the detail", np.allclose(blended, tilted[..., :3], atol=1.0e-3))
    blended = normal_maps.blend_normals(tilted, flat)
    check("Blend: a flat detail keeps the base", np.allclose(blended, tilted[..., :3], atol=1.0e-3))
    detail = bpy.data.images.new("BIE Detail", SIZE, SIZE, alpha=True)
    detail.colorspace_settings.is_data = True
    set_pixels(detail, flat)
    set_pixels(normals, tilted)
    op("bie.normal_map_blend", detail=detail.name, strength=1.0)
    check("Blend Normal Map works on the image", np.allclose(pixels(normals)[..., :3], tilted[..., :3], atol=2.0 / 255.0))

    # -- Paint Direction
    wm = bpy.context.window_manager
    with override():
        wm.bie_normal_angle = math.radians(90.0)
        wm.bie_normal_tilt = math.radians(45.0)
        bpy.ops.bie.normal_map_brush_direction()
        owner = normal_maps.editing.color_owner(bpy.context)
        color = tuple(owner.color)
    check("Paint Direction: up is green above 0.5, red 0.5", abs(color[0] - 0.5) < 0.01 and color[1] > 0.8 and color[2] > 0.8, color)

    # -- saving keeps the maps
    normal.pixels[0] = normal.pixels[0]
    normal_maps.bie_normal_maps_save_pre()
    check("Save packs the maps", all(image.packed_file is not None for image in (normal, *made)))


def main():
    steps = run()

    def tick():
        try:
            return next(steps)
        except StopIteration:
            pass
        except Exception:
            traceback.print_exc()
            FAILS.append("runner")
        if FAILS:
            log("normal maps: FAIL", FAILS)
        else:
            log("normal maps: PASS")
        sys.stdout.flush()
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5)


main()
