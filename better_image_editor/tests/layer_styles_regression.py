"""Layer Styles: Outline and Drop Shadow follow their layer (no window needed).

    blender -b --factory-startup --python-exit-code 1 \
        --python better_image_editor/tests/layer_styles_regression.py
"""

import importlib
import os
import sys
import traceback

import addon_utils
import bpy
import numpy as np

PACKAGE = os.environ.get("BIE_TEST_PACKAGE", "bl_ext.user_default.better_image_editor")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
layers = importlib.import_module(PACKAGE + ".layers")
render = importlib.import_module(PACKAGE + ".layers_render")
styles = importlib.import_module(PACKAGE + ".layer_styles")

FAILURES = []
W, H = 60, 50


def _check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f" ({detail})" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(name)


def _fill(image, rgba, box=None):
    pixels = render.read_straight(image)
    if box is None:
        pixels[...] = rgba
    else:
        x0, y0, x1, y1 = box
        pixels[y0:y1, x0:x1] = rgba
    render.write_straight(image, pixels)
    image.update()


def _document():
    document = bpy.data.images.new("StyleDoc", W, H, alpha=True)
    _fill(document, (1.0, 1.0, 1.0, 1.0))
    layers.start_document(document)
    paint = layers.add_layer(document, "Paint")
    _fill(paint.image, (1.0, 0.0, 0.0, 1.0), (20, 20, 30, 30))
    layers.update_document(document)
    return document


def case_pixel_math():
    alpha = np.zeros((21, 21), dtype=np.float32)
    alpha[10, 10] = 1.0
    grown = styles.dilate(alpha, 4)
    _check("dilate reaches the radius on the axes", grown[10, 14] == 1.0 and grown[10, 15] == 0.0 and grown[14, 10] == 1.0)
    _check("dilate is round-ish (corner cut)", grown[14, 14] == 0.0 and grown[12, 12] == 1.0, str(grown[12:15, 12:15]))
    moved = styles.shift(alpha, 3, -2)
    _check("shift right and down", moved[8, 13] == 1.0 and moved.sum() == 1.0)
    soft = styles.blur(alpha, 4)
    _check("blur keeps the amount", abs(soft.sum() - 1.0) < 1e-3, soft.sum())
    _check("blur spreads", soft[10, 10] < 0.5 and soft[10, 12] > 0.0)


def case_outline():
    document = _document()
    style_item = styles.add_style(document, 0, "OUTLINE")
    _check("outline layer below its layer", document.bie_layers[1] == style_item and document.bie_layers[0].name == "Paint",
           [i.name for i in document.bie_layers])
    _check("source stays active", document.bie_layers_index == 0)
    style_item.image.bie_style.size = 3
    layers.update_document(document)
    pixels = render.read_straight(style_item.image)
    _check("outline around the shape", pixels[25, 32, 3] > 0.99 and pixels[25, 34, 3] < 0.01, (pixels[25, 32, 3], pixels[25, 34, 3]))
    composite = render.read_straight(document)
    _check("composite: black outline, red inside",
           composite[25, 31, :3].max() < 0.05 and composite[25, 25, 0] > 0.95 and composite[25, 25, 1] < 0.05)

    paint = document.bie_layers["Paint"]
    _fill(paint.image, (1.0, 0.0, 0.0, 1.0), (40, 5, 45, 10))
    layers.update_document(document)
    pixels = render.read_straight(style_item.image)
    _check("outline follows new paint", pixels[7, 47, 3] > 0.99, pixels[7, 47, 3])

    style_item.image.bie_style.color = (0.0, 0.0, 1.0, 1.0)
    pixels = render.read_straight(style_item.image)
    _check("color change redraws", pixels[25, 32, 2] > 0.99 and pixels[25, 32, 0] < 0.01)

    _fill(style_item.image, (0.0, 1.0, 0.0, 1.0), (0, 0, 5, 5))
    layers.update_document(document)
    pixels = render.read_straight(style_item.image)
    _check("strokes on the style layer are replaced", pixels[2, 2, 3] < 0.01)


def case_shadow():
    document = _document()
    shadow = styles.add_style(document, 0, "SHADOW")
    style = shadow.image.bie_style
    style.softness = 0
    style.offset_x, style.offset_y = 5, -5
    layers.update_document(document)
    pixels = render.read_straight(shadow.image)
    _check("shadow moved right and down", pixels[17, 33, 3] > 0.5 and pixels[32, 22, 3] < 0.01, (pixels[17, 33, 3], pixels[32, 22, 3]))
    _check("shadow color alpha", abs(pixels[17, 33, 3] - 0.6) < 0.01, pixels[17, 33, 3])
    style.softness = 6
    pixels = render.read_straight(shadow.image)
    _check("soft shadow edge", 0.01 < pixels[15, 26, 3] < 0.6, pixels[15, 26, 3])


def case_group_and_mask():
    document = _document()
    paint = document.bie_layers["Paint"]
    paint.mask = layers._new_layer_image(document, "mask", mask=True)
    _fill(paint.mask, (0.0, 0.0, 0.0, 1.0), (0, 0, 25, H))
    item = styles.add_style(document, 0, "OUTLINE")
    pixels = render.read_straight(item.image)
    _check("the mask shapes the outline", pixels[25, 20, 3] < 0.01 and pixels[25, 31, 3] > 0.99, (pixels[25, 20, 3], pixels[25, 31, 3]))


def case_order():
    document = _document()
    styles.add_style(document, 0, "SHADOW")
    styles.add_style(document, 0, "OUTLINE")
    styles.add_style(document, 0, "SHADOW")
    names = [i.name for i in document.bie_layers]
    _check("outline right below its layer, shadows below the outline",
           names == ["Paint", "Paint Outline", "Paint Shadow", "Paint Shadow 1", "Background"], names)


def case_source_deleted():
    document = _document()
    item = styles.add_style(document, 0, "OUTLINE")
    name = item.name
    before = render.read_straight(item.image).copy()
    document.bie_layers.remove(0)
    layers.update_document(document)
    still = document.bie_layers[name]
    _check("style keeps its pixels when its layer is gone", np.array_equal(before, render.read_straight(still.image)))


def case_registration():
    _check("Image.bie_style", hasattr(bpy.types.Image, "bie_style"))
    _check("panel", hasattr(bpy.types, "BIE_PT_image_layer_style"))
    _check("hook", styles.refresh in layers.BEFORE_COMPOSITE)


def case_translations():
    i18n = importlib.import_module(f"{PACKAGE}._shared.i18n")
    catalog = i18n._catalog("it")
    for english in ("Layer Style", "Outline", "Drop Shadow", "Softness"):
        _check(f"translation: {english}", catalog.get(("*", english)) not in (None, english))


def case_locked_layer():
    """A locked layer goes back to the pixels it had when it was last locked."""
    document = bpy.data.images.new("LockDoc", W, H, alpha=True)
    document.use_fake_user = True
    layers.start_document(document)
    layers.add_layer(document, "Ink")
    index = int(document.bie_layers_index)
    _fill(document.bie_layers[index].image, (1.0, 0.0, 0.0, 1.0))
    bpy.ops.ed.undo_push(message="red")
    document.bie_layers[index].locked = True
    bpy.ops.ed.undo_push(message="lock")
    bpy.ops.ed.undo()
    layers._after_undo()
    document = bpy.data.images["LockDoc"]
    layer = document.bie_layers[index]
    _check("lock: Undo unlocks", not layer.locked)
    _fill(layer.image, (0.0, 1.0, 0.0, 1.0))
    layer.locked = True

    def refused():
        _fill(layer.image, (0.0, 0.0, 1.0, 1.0))
        layers.restore_frozen(layer.image)
        return render.read_straight(layer.image)[0, 0, :3].round(2).tolist()

    _check("lock: what was painted after Undo is kept", refused() == [0.0, 1.0, 0.0], refused())
    layer.name = "Renamed ink"
    _check("lock: still locked after a rename", refused() == [0.0, 1.0, 0.0], refused())
    layer.locked = False
    _fill(layer.image, (1.0, 1.0, 0.0, 1.0))
    layer.locked = True
    _check("lock: locking again takes the new pixels", refused() == [1.0, 1.0, 0.0], refused())
    bpy.data.images.remove(document)


def main():
    for case in (case_pixel_math, case_outline, case_shadow, case_group_and_mask, case_order, case_source_deleted, case_locked_layer, case_registration, case_translations):
        try:
            case()
        except Exception:
            traceback.print_exc()
            _check(case.__name__, False)
    if FAILURES:
        print("FAILED:", FAILURES, flush=True)
        sys.exit(1)
    print("Better Image Editor layer styles regression passed", flush=True)


main()
