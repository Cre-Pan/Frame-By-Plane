"""Image Editor filters, adjustments and Transform Layer.

- Blur, Sharpen, Add Noise, Pixelate and Make Seamless change the pixels the
  way they say; Invert, Desaturate, Levels, Hue/Saturation/Value and
  Brightness/Contrast too.
- Each is one Ctrl+Z; with a pixel selection only the selected pixels change.
- With layers they change the active layer and the composite follows.
- Transform selects the layer's pixels and picks Select Box (its gizmo).
- Normal Map turns a height map into tangent space normals (OpenGL or
  DirectX), in place (one Ctrl+Z) or into a new packed Non-Color image.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl \\
        --python better_image_editor/tests/filters_interactive_regression.py

Blender exits with code 1 when a check fails.
"""

import importlib
import os
import sys
import traceback

import bpy
import numpy as np

PACKAGE_NAME = os.environ.get("BIE_TEST_PACKAGE", "bl_ext.user_default.better_image_editor")
import addon_utils  # noqa: E402

addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
layers = importlib.import_module(PACKAGE_NAME + ".layers")
selection = importlib.import_module(PACKAGE_NAME + ".selection")
image_filters = importlib.import_module(PACKAGE_NAME + ".image_filters")

SIZE = 64
FAILS = []
STATE = {}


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
    values = np.empty(SIZE * SIZE * 4, dtype=np.float32)
    image.pixels.foreach_get(values)
    return values.reshape(SIZE, SIZE, 4)


def set_pixels(image, values):
    image.pixels.foreach_set(np.ascontiguousarray(values, dtype=np.float32).ravel())
    image.update()


def pattern():
    y, x = np.mgrid[0:SIZE, 0:SIZE]
    values = np.ones((SIZE, SIZE, 4), dtype=np.float32)
    values[..., 0] = ((x // 4 + y // 4) % 2).astype(np.float32)
    values[..., 1] = x / (SIZE - 1)
    values[..., 2] = 0.25
    return values


def undo():
    with override():
        bpy.ops.ed.undo()


def run():
    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.type = "IMAGE_EDITOR"
    space = area.spaces.active
    STATE.update(window=window, area=area)
    image = bpy.data.images.new("BIE Filters Test", SIZE, SIZE, alpha=True)
    image.colorspace_settings.is_data = True  # values in = values out, for exact checks
    set_pixels(image, pattern())
    space.image = image
    space.mode = "PAINT"
    yield 0.5
    with override():
        bpy.ops.ed.undo_push(message="start")
    original = pixels(image)

    op("bie.image_filter_blur", radius=4.0)
    blurred = pixels(image)
    check("Blur smooths the checkers", blurred[..., 0].std() < original[..., 0].std() * 0.5,
          (float(blurred[..., 0].std()), float(original[..., 0].std())))
    yield 0.1
    undo()
    yield 0.2
    check("Blur is one Ctrl+Z", np.allclose(pixels(image), original, atol=1.0 / 255.0))

    op("bie.image_filter_sharpen", amount=1.0, radius=2.0)
    check("Sharpen raises the contrast of details", pixels(image)[..., 1].std() >= original[..., 1].std() - 1.0e-3)
    undo()
    yield 0.1

    op("bie.image_filter_pixelate", size=8)
    blocks = pixels(image)
    check("Pixelate makes blocks of one color", np.allclose(blocks[0:8, 0:8, 1], blocks[0, 0, 1], atol=1.0 / 255.0))
    undo()
    yield 0.1

    op("bie.image_filter_noise", amount=0.2, monochrome=True, seed=3)
    noisy = pixels(image)
    check("Add Noise changes the colors", float(abs(noisy - original).max()) > 0.05)
    check("not the alpha", np.allclose(noisy[..., 3], 1.0))
    undo()
    yield 0.1

    op("bie.image_filter_seamless", blend=0.5)
    seamless = pixels(image)
    edge_gap = float(abs(seamless[:, 0, 1] - seamless[:, -1, 1]).max())
    before_gap = float(abs(original[:, 0, 1] - original[:, -1, 1]).max())
    check("Make Seamless joins the left and right edges", edge_gap < before_gap * 0.2, (edge_gap, before_gap))
    undo()
    yield 0.1

    op("bie.image_adjust_invert")
    check("Invert inverts the colors", np.allclose(pixels(image)[..., :3], 1.0 - original[..., :3], atol=1.0 / 255.0))
    check("and keeps the alpha", np.allclose(pixels(image)[..., 3], original[..., 3]))
    undo()
    yield 0.1

    op("bie.image_adjust_desaturate")
    gray = pixels(image)
    check("Desaturate makes gray", np.allclose(gray[..., 0], gray[..., 1], atol=1.0 / 255.0) and np.allclose(gray[..., 1], gray[..., 2], atol=1.0 / 255.0))
    undo()
    yield 0.1

    op("bie.image_adjust_levels", channel="RGB", in_black=0.0, in_white=0.5)
    leveled = pixels(image)
    check("Levels: Input White 0.5 doubles the values", abs(float(leveled[0, 20, 1]) - min(1.0, 2.0 * float(original[0, 20, 1]))) < 0.01,
          (float(leveled[0, 20, 1]), float(original[0, 20, 1])))
    undo()
    yield 0.1

    # Normal Map: a ramp rising to the right tilts the normals to the left.
    y, x = np.mgrid[0:SIZE, 0:SIZE]
    ramp = np.ones((SIZE, SIZE, 4), dtype=np.float32)
    ramp[..., :3] = (x / (SIZE - 1))[..., None]
    set_pixels(image, ramp)
    with override():
        bpy.ops.ed.undo_push(message="ramp")
    op("bie.image_filter_normal_map", strength=4.0, new_image=False)
    normals = pixels(image)
    inner = normals[4:-4, 4:-4]
    check("Normal Map: a ramp to the right points red left", float(inner[..., 0].max()) < 0.45, float(inner[..., 0].max()))
    check("green stays flat on a horizontal ramp", np.allclose(inner[..., 1], 0.5, atol=1.0 / 255.0), float(abs(inner[..., 1] - 0.5).max()))
    check("blue points out of the surface", float(inner[..., 2].min()) > 0.5)
    lengths = np.linalg.norm(inner[..., :3] * 2.0 - 1.0, axis=-1)
    check("the normals have length 1", np.allclose(lengths, 1.0, atol=0.02), (float(lengths.min()), float(lengths.max())))
    undo()
    yield 0.2
    check("Normal Map is one Ctrl+Z", np.allclose(pixels(image), ramp, atol=1.0 / 255.0))

    flat = np.full((SIZE, SIZE, 4), 0.5, dtype=np.float32)
    flat[..., 3] = 1.0
    set_pixels(image, flat)
    op("bie.image_filter_normal_map", new_image=False)
    check("a flat image is (0.5, 0.5, 1)", np.allclose(pixels(image)[..., :3], (0.5, 0.5, 1.0), atol=1.0 / 255.0), pixels(image)[5, 5])

    rise = np.ones((SIZE, SIZE, 4), dtype=np.float32)
    rise[..., :3] = (y / (SIZE - 1))[..., None]  # rows bottom up: rising upward
    set_pixels(image, rise)
    op("bie.image_filter_normal_map", strength=4.0, convention="OPENGL", new_image=False)
    opengl_green = float(pixels(image)[32, 32, 1])
    set_pixels(image, rise)
    op("bie.image_filter_normal_map", strength=4.0, convention="DIRECTX", new_image=False)
    directx_green = float(pixels(image)[32, 32, 1])
    check("OpenGL: a slope rising upward points green down", opengl_green < 0.45, opengl_green)
    check("DirectX flips the green", abs((1.0 - directx_green) - opengl_green) < 2.0 / 255.0, (opengl_green, directx_green))

    set_pixels(image, rise)
    op("bie.image_filter_normal_map", strength=4.0, invert=True, convention="OPENGL", new_image=False)
    check("Invert Height flips the slope", float(pixels(image)[32, 32, 1]) > 0.55, float(pixels(image)[32, 32, 1]))

    wave = np.sin(np.arange(SIZE) / SIZE * 2.0 * np.pi)[None, :] * np.ones((SIZE, 1))
    wrapped = image_filters.normal_map(wave.astype(np.float32), 3.0, wrap=True)
    rolled = image_filters.normal_map(np.roll(wave, 7, axis=1).astype(np.float32), 3.0, wrap=True)
    check("Tileable: the normals tile like the height", np.allclose(np.roll(wrapped, 7, axis=1), rolled, atol=1.0e-5))

    set_pixels(image, ramp)
    count = len(bpy.data.images)
    op("bie.image_filter_normal_map", strength=4.0, new_image=True)
    made = space.image
    check("New Image makes one image", len(bpy.data.images) == count + 1 and made != image, (len(bpy.data.images), count))
    check("named after the source", made.name.startswith(image.name + "_normal"), made.name)
    check("Non-Color, packed, the editor shows it", made.colorspace_settings.is_data and made.packed_file is not None)
    made_pixels = pixels(made)
    check("with the normal map", float(made_pixels[4:-4, 4:-4, 0].max()) < 0.45 and np.allclose(made_pixels[..., 3], 1.0))
    check("and the source keeps its pixels", np.allclose(pixels(image), ramp, atol=1.0 / 255.0))
    space.image = image
    set_pixels(image, original)

    red = np.zeros((SIZE, SIZE, 4), dtype=np.float32)
    red[..., 0] = 1.0
    red[..., 3] = 1.0
    set_pixels(image, red)
    with override():
        bpy.ops.ed.undo_push(message="red")
    op("bie.image_adjust_hsv", hue=0.5 + 1.0 / 3.0, saturation=1.0, value=1.0)
    check("Hue shifts red to green", np.allclose(pixels(image)[5, 5, :3], (0.0, 1.0, 0.0), atol=0.01), pixels(image)[5, 5])
    op("bie.image_adjust_brightness_contrast", brightness=-0.5, contrast=0.0)
    check("Brightness darkens", np.allclose(pixels(image)[5, 5, :3], (0.0, 0.5, 0.0), atol=0.01), pixels(image)[5, 5])

    # A selection limits the change.
    set_pixels(image, original)
    selection.set_selection(image, [("ADD", selection.box_polygon((0.0, 0.0), (32.0, 64.0)))])
    op("bie.image_adjust_invert")
    inverted = pixels(image)
    check("with a selection only the selected pixels change",
          np.allclose(inverted[:, :30, :3], 1.0 - original[:, :30, :3], atol=1.0 / 255.0)
          and np.allclose(inverted[:, 34:, :3], original[:, 34:, :3], atol=1.0 / 255.0))
    selection.clear_selection()

    # With layers: the active layer changes and the composite follows.
    image.colorspace_settings.is_data = False
    set_pixels(image, red)
    op("bie.image_layer_add")
    top = image.bie_layers[0]
    paint = np.zeros((SIZE, SIZE, 4), dtype=np.float32)
    paint[16:48, 16:48] = (0.0, 0.0, 1.0, 1.0)
    set_pixels(top.image, paint)
    layers.update_document(image)
    check("filters work on the active layer", space.image == top.image)
    op("bie.image_adjust_invert")
    yield 0.3
    composite = pixels(image)
    check("the composite follows the layer", np.allclose(composite[32, 32, :3], (1.0, 1.0, 0.0), atol=0.01), composite[32, 32])
    check("and keeps the layers below", np.allclose(composite[2, 2, :3], (1.0, 0.0, 0.0), atol=0.01), composite[2, 2])

    with override():
        result = bpy.ops.bie.image_transform_layer()
    state = selection.selection(None, top.image)
    check("Transform selects the layer's pixels", "FINISHED" in result and state is not None
          and tuple(selection.selection_box(state)) == (16, 16, 48, 48), state and selection.selection_box(state))
    tool = window.workspace.tools.from_space_image_mode("PAINT", create=False)
    check("and picks Select Box for its gizmo", tool is not None and tool.idname == selection.SELECT_TOOL_IDS[0],
          getattr(tool, "idname", None))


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
            log("image filters: FAIL", FAILS)
        else:
            log("image filters: PASS")
        sys.stdout.flush()
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5)


main()
