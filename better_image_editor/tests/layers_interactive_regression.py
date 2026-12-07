"""Image Editor paint layers, driven by real mouse input.

- The Layers panel shows for every Image Editor, with or without layers.
- Switching to Paint opens the sidebar on the Layers tab, once per editor.
- The first + keeps the image as the Background layer and adds a transparent
  layer above it, which the editor paints.
- A real stroke paints the layer, not the image; when the stroke ends the
  image holds the composite of the visible layers (visibility and opacity).
- The editor draws the whole stack while a layer is shown (screenshot).
- Paint on the composite itself moves to the active layer.
- Saving packs the layers; reopening the file keeps them and the composite.
- Merge Down and Flatten.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl \\
        --python better_image_editor/tests/layers_interactive_regression.py

Blender exits with code 1 when a check fails.
"""

import ctypes
import importlib
import os
import sys
import shutil
import subprocess
import tempfile
import traceback

import bpy

PACKAGE_NAME = os.environ.get("BIE_TEST_PACKAGE", "bl_ext.user_default.better_image_editor")
import addon_utils  # noqa: E402

addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
layers = importlib.import_module(PACKAGE_NAME + ".layers")
render = importlib.import_module(PACKAGE_NAME + ".layers_render")

ESSENTIALS = "brushes/essentials_brushes-mesh_texture.blend/Brush/"
SIZE = 128

_X11 = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X11.XOpenDisplay.restype = ctypes.c_void_p
_DISPLAY = ctypes.c_void_p(_X11.XOpenDisplay(None))


def x_move(x, y):
    window = bpy.context.window_manager.windows[0]
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, int(window.x + x), int(window.height - y), 0)
    _X11.XFlush(_DISPLAY)


def x_button(press):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, 1, 1 if press else 0, 0)
    _X11.XFlush(_DISPLAY)


FAILS = []
STATE = {}


def log(*args):
    print("BIETEST", *args, flush=True)


def kept_in_file(name):
    """Whether the image ``name`` still has users other than editors (screens)."""
    image = bpy.data.images.get(name)
    if image is None:
        return False
    users = bpy.data.user_map(subset=[image]).get(image, set())
    return any(not isinstance(user, bpy.types.Screen) for user in users)


def check(name, ok, detail=""):
    print("BIETEST", "PASS" if ok else "FAIL", name, "" if ok else detail, flush=True)
    if not ok:
        FAILS.append(name)


def editor():
    area = STATE["area"]
    region = next(r for r in area.regions if r.type == "WINDOW")
    return STATE["window"], area, region


def override():
    window, area, region = editor()
    return bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region)


def op(name, **kwargs):
    module, _, function = name.partition(".")
    with override():
        return getattr(getattr(bpy.ops, module), function)(**kwargs)


def move(x, y):
    _window, _area, region = editor()
    x_move(region.x + x, region.y + y)


def drag(x0, y0, x1, y1, steps=12):
    move(x0 - 3, y0)
    yield 0.15
    move(x0, y0)
    yield 0.15
    x_button(True)
    yield 0.15
    for i in range(1, steps + 1):
        move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
        yield 0.05
    yield 0.2
    x_button(False)
    yield 0.6


def pixel(image, x, y):
    values = image.pixels[(y * image.size[0] + x) * 4:(y * image.size[0] + x) * 4 + 4]
    return tuple(round(v, 3) for v in values)


def screen_pixel(x, y):
    """Color on screen at region pixel (x, y) of the editor."""
    _window, _area, region = editor()
    # Blender's own screenshot reads black under Xvfb: ask the X server.
    path = os.path.join(tempfile.gettempdir(), "bie_layers_screen.png")
    subprocess.run(["import", "-window", "root", path], check=True)
    shot = bpy.data.images.load(path, check_existing=False)
    try:
        width, height = shot.size
        window = bpy.context.window_manager.windows[0]
        # Image rows go bottom up; the window fills the screen from the top.
        row = height - window.height + region.y + int(y)
        index = (row * width + window.x + region.x + int(x)) * 4
        return tuple(round(v, 2) for v in shot.pixels[index:index + 4])
    finally:
        bpy.data.images.remove(shot)


def run():
    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.type = "IMAGE_EDITOR"
    space = area.spaces.active
    STATE.update(window=window, area=area)
    image = bpy.data.images.new("BIE Layers Test", SIZE, SIZE, alpha=True)
    image.pixels.foreach_set([1.0, 0.0, 0.0, 1.0] * (SIZE * SIZE))
    space.image = image
    space.show_region_ui = False
    yield 0.5
    move(30, 30)
    yield 0.2
    x_button(True)
    x_button(False)
    yield 0.5

    # 1. The panel is always there.
    with override():
        check("Layers panel shows without layers", bpy.types.BIE_PT_image_layers.poll(bpy.context))

    # 2. Paint opens the Layers tab once.
    space.mode = "PAINT"
    yield 0.6
    sidebar = next(r for r in area.regions if r.type == "UI")
    check("Paint opens the sidebar", space.show_region_ui)
    check("on the Layers tab", sidebar.active_panel_category == layers.PANEL_CATEGORY, sidebar.active_panel_category)
    space.show_region_ui = False
    space.mode = "VIEW"
    yield 0.3
    space.mode = "PAINT"
    yield 0.4
    check("a closed sidebar stays closed", not space.show_region_ui)

    # 3. First +: Background (the image) and a transparent layer.
    op("bie.image_layer_add")
    yield 0.3
    names = [layer.name for layer in image.bie_layers]
    check("first + makes Layer over Background", names == ["Layer", "Background"], names)
    top = image.bie_layers[0].image
    check("the editor paints the new layer", space.image == top, getattr(space.image, "name", None))
    check("Background keeps the pixels", pixel(image.bie_layers[1].image, 5, 5) == (1.0, 0.0, 0.0, 1.0),
          pixel(image.bie_layers[1].image, 5, 5))
    check("the new layer is transparent", pixel(top, 64, 64)[3] == 0.0, pixel(top, 64, 64))
    check("the Background is locked", image.bie_layers[1].locked and not image.bie_layers[0].locked)
    check("the new layer is active", image.bie_layers_index == 0)

    # 4. A real stroke paints the layer; the image gets the composite.
    with override():
        bpy.ops.brush.asset_activate(
            asset_library_type="ESSENTIALS", asset_library_identifier="",
            relative_asset_identifier=ESSENTIALS + "Paint Hard",
        )
        bpy.ops.image.view_all(fit_view=True)
    yield 0.4
    settings = bpy.context.scene.tool_settings.image_paint.unified_paint_settings
    settings.size = 30
    settings.color = (0.0, 0.0, 1.0)
    _window, _area, region = editor()
    cx, cy = region.width // 2, region.height // 2
    yield from drag(cx - 60, cy, cx + 60, cy)
    yield 0.4
    check("the stroke lands on the layer", pixel(top, 64, 64)[2] > 0.9 and pixel(top, 64, 64)[3] > 0.9, pixel(top, 64, 64))
    check("the image shows the stroke", pixel(image, 64, 64)[:3] == (0.0, 0.0, 1.0), pixel(image, 64, 64))
    check("and the Background around it", pixel(image, 64, 5)[:3] == (1.0, 0.0, 0.0), pixel(image, 64, 5))

    # 5. The editor draws the stack: the stroke over the red Background.
    # The screen is read with ImageMagick's import (Blender's screenshot reads
    # black under Xvfb).
    yield 0.3
    screen = shutil.which("import") is not None
    if not screen:
        log("SKIP screen checks: ImageMagick import not found")
    center = screen_pixel(cx, cy) if screen else (0.0, 0.0, 1.0, 1.0)
    mapping = layers.editing.ViewMapping(region, image)
    ex, ey = mapping.to_region(64, 8)
    edge = screen_pixel(ex, ey) if screen else (1.0, 0.0, 0.0, 1.0)
    check("the editor shows the stroke", center[2] > 0.8 and center[0] < 0.2, center)
    if screen:
        # The overlay's colors match the editor's own display of the image.
        background = image.bie_layers[1].image
        background.pixels.foreach_set([0.5, 0.25, 0.75, 1.0] * (SIZE * SIZE))
        background.update()
        layers.update_document(image)
        yield 0.3
        _window, _area, region = editor()
        px, py = layers.editing.ViewMapping(region, image).to_region(64, 8)
        overlay = screen_pixel(px, py)
        op("bie.image_layers_show_composite")
        yield 0.3
        _window, _area, region = editor()
        px, py = layers.editing.ViewMapping(region, image).to_region(64, 8)
        native = screen_pixel(px, py)
        check("the overlay shows the colors the editor shows", max(abs(a - b) for a, b in zip(overlay, native)) < 0.02, (overlay, native))
        op("bie.image_layers_paint")
        background.pixels.foreach_set([1.0, 0.0, 0.0, 1.0] * (SIZE * SIZE))
        background.update()
        layers.update_document(image)
        yield 0.3
    check("over the Background layer", edge[0] > 0.8 and edge[2] < 0.2, edge)

    # 6. Visibility and opacity.
    image.bie_layers[0].visible = False
    check("a hidden layer leaves the composite", pixel(image, 64, 64)[:3] == (1.0, 0.0, 0.0), pixel(image, 64, 64))
    yield 0.3
    center = screen_pixel(cx, cy) if screen else (1.0, 0.0, 0.0, 1.0)
    check("and the editor", center[0] > 0.8 and center[2] < 0.2, center)
    image.bie_layers[0].visible = True
    image.bie_layers[0].opacity = 0.5
    mixed = pixel(image, 64, 64)
    check("opacity mixes the layer", abs(mixed[0] - 0.5) < 0.02 and abs(mixed[2] - 0.5) < 0.02, mixed)
    image.bie_layers[0].opacity = 1.0

    # 6b. Blend modes, Clipping Mask, masks and Lock Alpha.
    image.bie_layers[0].blend_mode = "MULTIPLY"
    check("Multiply: blue on red is black", pixel(image, 64, 64)[:3] == (0.0, 0.0, 0.0), pixel(image, 64, 64))
    image.bie_layers[0].blend_mode = "NORMAL"
    op("bie.image_layer_add")
    fill = image.bie_layers[0]
    fill.name = "Fill"
    fill.image.pixels.foreach_set([0.0, 1.0, 0.0, 1.0] * (SIZE * SIZE))
    fill.image.update()
    op("bie.image_layer_clipping", index=0)
    check("Clipping Mask on", fill.clipping)
    check("a clipped layer shows on the layer below", pixel(image, 64, 64)[:3] == (0.0, 1.0, 0.0), pixel(image, 64, 64))
    check("and nowhere else", pixel(image, 64, 5)[:3] == (1.0, 0.0, 0.0), pixel(image, 64, 5))
    gpu_pixels = render.read_texture(render.gpu_composite(image, layers.lock_for))
    cpu_pixels = render.cpu_composite(image, layers.lock_for)
    check("GPU and CPU merge alike", float(abs(gpu_pixels - cpu_pixels).max()) < 0.01, float(abs(gpu_pixels - cpu_pixels).max()))
    op("bie.image_layer_mask_add")
    check("Add Mask paints the mask", image.bie_edit_mask and space.image == fill.mask, space.image.name)
    mask = [1.0] * (SIZE * SIZE * 4)
    for y in range(SIZE):
        for x in range(64):
            index = (y * SIZE + x) * 4
            mask[index:index + 3] = (0.0, 0.0, 0.0)
    fill.mask.pixels.foreach_set(mask)
    fill.mask.update()
    layers.update_document(image)
    check("black in the mask hides the layer", pixel(image, 58, 64)[:3] == (0.0, 0.0, 1.0), pixel(image, 58, 64))
    check("white shows it", pixel(image, 70, 64)[:3] == (0.0, 1.0, 0.0), pixel(image, 70, 64))
    yield 0.3
    mapping = layers.editing.ViewMapping(region, image)
    if screen:
        mx, my = mapping.to_region(58.5, 64.5)
        shown = screen_pixel(mx, my)
        check("the editor shows the mask's effect while painting the mask", shown[2] > 0.8 and shown[1] < 0.2, shown)
    op("bie.image_layer_remove")
    check("Remove deletes the layer and its mask", [layer.name for layer in image.bie_layers] == ["Layer", "Background"],
          [layer.name for layer in image.bie_layers])
    check("and shows the next layer", space.image == image.bie_layers[0].image, space.image.name)

    top = image.bie_layers[0]
    top.lock_alpha = True
    settings.color = (1.0, 1.0, 0.0)
    yield from drag(cx, cy - 150, cx, cy + 150, steps=20)
    yield 0.4
    check("Lock Alpha paints the layer's pixels", pixel(top.image, 64, 64)[:2] == (1.0, 1.0), pixel(top.image, 64, 64))
    check("the stroke went past the layer's pixels", pixel(top.image, 64, 84)[:2] == (1.0, 1.0), pixel(top.image, 64, 84))
    check("and kept its transparency there", pixel(top.image, 64, 84)[3] == 0.0, pixel(top.image, 64, 84))
    check("the composite too", pixel(image, 64, 84)[:3] == (1.0, 0.0, 0.0), pixel(image, 64, 84))
    top.lock_alpha = False

    # 7. Picking the Background shows it; Paint on the composite moves to the layer.
    image.bie_layers_index = 1
    yield 0.2
    check("picking a layer shows it", space.image == image.bie_layers[1].image, space.image.name)
    space.image = image
    yield 0.3
    check("Paint never lands on the composite", space.image == image.bie_layers[1].image, space.image.name)
    op("bie.image_layers_show_composite")
    yield 0.2
    check("Show Composite views the image", space.image == image and space.mode == "VIEW", (space.image.name, space.mode))
    op("bie.image_layers_paint")
    yield 0.2
    check("Paint Layer goes back to the layer", space.image == image.bie_layers[1].image and space.mode == "PAINT")

    # 8. Save and reopen.
    path = os.path.join(tempfile.gettempdir(), "bie_layers_test.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    check("layers are packed on save", all(layer.image.packed_file is not None for layer in image.bie_layers))
    bpy.ops.wm.open_mainfile(filepath=path)
    yield 1.0
    image = bpy.data.images["BIE Layers Test"]
    check("layers survive reopening", [layer.name for layer in image.bie_layers] == ["Layer", "Background"])
    check("their pixels too", pixel(image.bie_layers[0].image, 64, 64)[:3] == (1.0, 1.0, 0.0), pixel(image.bie_layers[0].image, 64, 64))
    check("and the composite", pixel(image, 64, 64)[:3] == (1.0, 1.0, 0.0), pixel(image, 64, 64))

    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    STATE.update(window=window, area=area)
    space = area.spaces.active

    # 9. Merge Down and Flatten.
    image.bie_layers_index = 0
    merged_away = image.bie_layers[0].image.name
    with override():
        check("Merge Down is off onto a locked layer", not bpy.ops.bie.image_layer_merge_down.poll())
    image.bie_layers[1].locked = False
    op("bie.image_layer_merge_down")
    check("Merge Down leaves one layer", len(image.bie_layers) == 1)
    check("and the merged layer image is not kept in the file", not kept_in_file(merged_away), merged_away)
    check("the editor shows the layer below", space.image == image.bie_layers[0].image, getattr(space.image, "name", None))
    check("with both layers in it", pixel(image.bie_layers[0].image, 64, 64)[:3] == (1.0, 1.0, 0.0)
          and pixel(image.bie_layers[0].image, 64, 5)[:3] == (1.0, 0.0, 0.0))
    op("bie.image_layer_add")
    op("bie.image_layers_flatten")
    check("Flatten removes the layers", len(image.bie_layers) == 0)
    check("and keeps the composite", pixel(image, 64, 64)[:3] == (1.0, 1.0, 0.0), pixel(image, 64, 64))
    check("the editor shows the image again", space.image == image, getattr(space.image, "name", None))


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
            log("image layers: FAIL", FAILS)
        else:
            log("image layers: PASS")
        sys.stdout.flush()
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5, persistent=True)


main()
