"""Image layers: groups, text layers and Color Curves.

- A group merges its layers on their own, then as one layer with its blend
  mode, opacity and visibility; GPU and CPU agree.
- Moving a layer steps into and out of groups; a group moves with its layers;
  Ungroup and Remove Group.
- The list hides the layers of a closed group.
- A text layer draws its text and draws it again when the text changes.
- Color Curves maps the colors through Blender's curve editor.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl \\
        --python better_image_editor/tests/groups_text_curves_interactive_regression.py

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
render = importlib.import_module(PACKAGE_NAME + ".layers_render")
filters = importlib.import_module(PACKAGE_NAME + ".image_filters")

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


def fill(image, color, box=None):
    values = np.zeros((SIZE, SIZE, 4), dtype=np.float32)
    if box is None:
        values[...] = color
    else:
        x0, y0, x1, y1 = box
        values[y0:y1, x0:x1] = color
    image.pixels.foreach_set(values.ravel())
    image.update()


def names(document):
    return [(layer.name, layer.kind, bool(layer.parent)) for layer in document.bie_layers]


def run():
    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.type = "IMAGE_EDITOR"
    space = area.spaces.active
    STATE.update(window=window, area=area)
    document = bpy.data.images.new("BIE Groups Test", SIZE, SIZE, alpha=True)
    fill(document, (1.0, 1.0, 1.0, 1.0))
    space.image = document
    space.mode = "PAINT"
    yield 0.5

    # Background (white), then a red square in a group with a blue one clipped on it.
    op("bie.image_layer_add")
    red = document.bie_layers[0]
    red.name = "Red"
    fill(red.image, (1.0, 0.0, 0.0, 1.0), (8, 8, 40, 40))
    op("bie.image_layer_group_add")
    check("Add Group puts the active layer in a new group",
          names(document)[:2] == [("Group", "GROUP", False), ("Red", "LAYER", True)], names(document))
    group = document.bie_layers[0]
    check("the group is active", document.bie_layers_index == 0)
    op("bie.image_layer_add")
    check("Add Layer with a group active adds its first layer",
          names(document)[:3] == [("Group", "GROUP", False), ("Layer", "LAYER", True), ("Red", "LAYER", True)], names(document))
    blue = document.bie_layers[1]
    blue.name = "Blue"
    fill(blue.image, (0.0, 0.0, 1.0, 1.0), (24, 24, 56, 56))
    blue.clipping = True
    layers.update_document(document)
    composite = pixels(document)
    check("a clipped layer clips inside the group", np.allclose(composite[30, 30, :3], (0.0, 0.0, 1.0), atol=0.01), composite[30, 30])
    check("not outside its base", np.allclose(composite[50, 50, :3], (1.0, 1.0, 1.0), atol=0.01), composite[50, 50])

    # The group as one layer: opacity, blend and visibility.
    group = document.bie_layers[0]
    group.opacity = 0.5
    composite = pixels(document)
    check("group opacity", np.allclose(composite[12, 12, :3], (1.0, 0.5, 0.5), atol=0.02), composite[12, 12])
    group.opacity = 1.0
    group.blend_mode = "MULTIPLY"
    gpu_result = pixels(document)
    cpu_result = render.cpu_composite(document)
    check("GPU and CPU agree with groups", np.allclose(gpu_result, cpu_result, atol=2.0 / 255.0),
          float(abs(gpu_result - cpu_result).max()))
    group.blend_mode = "NORMAL"
    group.visible = False
    composite = pixels(document)
    check("a hidden group hides its layers", np.allclose(composite[12, 12, :3], (1.0, 1.0, 1.0), atol=0.01), composite[12, 12])
    group.visible = True

    # A group isolates its blend modes: Multiply on the group's own layers.
    blue = document.bie_layers[1]
    blue.clipping = False
    blue.blend_mode = "MULTIPLY"
    composite = pixels(document)
    check("Multiply inside the group, over the group's red", np.allclose(composite[30, 30, :3], (0.0, 0.0, 0.0), atol=0.01), composite[30, 30])
    check("and over nothing it shows its own color", np.allclose(composite[50, 50, :3], (0.0, 0.0, 1.0), atol=0.01), composite[50, 50])
    blue.blend_mode = "NORMAL"

    # Moving into and out of the group.
    layers.set_active(document, 1)  # Blue, first layer of the group
    op("bie.image_layer_move", direction="UP")
    check("Up from the first layer of a group leaves it, above",
          names(document)[:3] == [("Blue", "LAYER", False), ("Group", "GROUP", False), ("Red", "LAYER", True)], names(document))
    op("bie.image_layer_move", direction="DOWN")
    check("Down onto a group enters it as its first layer",
          names(document)[:3] == [("Group", "GROUP", False), ("Blue", "LAYER", True), ("Red", "LAYER", True)], names(document))
    layers.set_active(document, 2)  # Red, last layer
    op("bie.image_layer_move", direction="DOWN")
    check("Down from the last layer leaves the group, below",
          names(document)[:3] == [("Group", "GROUP", False), ("Blue", "LAYER", True), ("Red", "LAYER", False)], names(document))
    op("bie.image_layer_move", direction="UP")
    check("Up under a group enters it as its last layer",
          names(document)[:3] == [("Group", "GROUP", False), ("Blue", "LAYER", True), ("Red", "LAYER", True)], names(document))
    layers.set_active(document, 0)
    op("bie.image_layer_move", direction="DOWN")
    check("a group moves with its layers",
          names(document) == [("Background", "LAYER", False), ("Group", "GROUP", False), ("Blue", "LAYER", True), ("Red", "LAYER", True)],
          names(document))
    op("bie.image_layer_move", direction="UP")
    check("and back up", names(document)[0] == ("Group", "GROUP", False) and document.bie_layers_index == 0, names(document))

    # A closed group hides its layers in the list.
    op("bie.image_layer_group_toggle", index=0)
    fake = type("List", (), {"filter_name": "", "use_filter_invert": False, "bitflag_filter_item": 1 << 30})()
    flags, _order = layers.BIE_UL_image_layers.filter_items(fake, bpy.context, document, "bie_layers")
    shown = [bool(flag) for flag in flags]
    check("a closed group hides its layers in the list", shown == [True, False, False, True], shown)
    op("bie.image_layer_group_toggle", index=0)

    # Ungroup, then group again and remove the group with its layers.
    layers.set_active(document, 0)
    op("bie.image_layer_ungroup")
    check("Ungroup keeps the layers", names(document) == [("Blue", "LAYER", False), ("Red", "LAYER", False), ("Background", "LAYER", False)],
          names(document))
    layers.set_active(document, 0)
    op("bie.image_layer_group_add")
    layers.set_active(document, 0)
    op("bie.image_layer_remove")
    check("Remove on a group deletes its layers", names(document) == [("Red", "LAYER", False), ("Background", "LAYER", False)], names(document))
    check("and their images", "BIE Groups Test · Blue" not in bpy.data.images)

    # Text layers.
    layers.set_active(document, 0)
    with override():
        result = bpy.ops.bie.image_layer_text_add("EXEC_DEFAULT", text="HI")
    yield 0.2
    text = document.bie_layers[0]
    check("Add Text Layer", "FINISHED" in result and text.is_text and text.text == "HI", (result, names(document)))
    text.text_color = (0.0, 1.0, 0.0, 1.0)
    text.text_size = 24
    drawn = pixels(text.image)
    covered = drawn[..., 3] > 0.5
    check("the text is drawn", covered.sum() > 20, int(covered.sum()))
    ys, xs = np.nonzero(covered)
    check("around the middle", abs(float(xs.mean()) - SIZE / 2) < 8 and abs(float(ys.mean()) - SIZE / 2) < 8,
          (float(xs.mean()), float(ys.mean())))
    check("in its color", np.allclose(drawn[covered][:, :3].mean(axis=0), (0.0, 1.0, 0.0), atol=0.05), drawn[covered][:, :3].mean(axis=0))
    text.text_x = 0.25
    moved = pixels(text.image)
    xs2 = np.nonzero(moved[..., 3] > 0.5)[1]
    check("changing X draws it again", float(xs2.mean()) < float(xs.mean()) - 8, (float(xs2.mean()), float(xs.mean())))
    text.text = "HI\\nHI"
    two = np.nonzero(pixels(text.image)[..., 3] > 0.5)[0]
    check("\\n makes two lines", two.max() - two.min() > ys.max() - ys.min() + 10, (int(two.max() - two.min()), int(ys.max() - ys.min())))
    composite = pixels(document)
    check("the composite shows the text", (np.abs(composite[..., :3] - (0.0, 1.0, 0.0)).sum(axis=-1) < 0.1).sum() > 20)
    op("bie.image_layer_rasterize")
    check("Rasterize keeps the pixels as a plain layer", not text.is_text)

    # Color Curves.
    target = document.bie_layers[1]  # Red
    layers.set_active(document, 1)
    node = filters.curves_node(create=True)
    filters.reset_curves(node)
    curve = node.mapping.curves[3]  # combined
    curve.points[1].location = (1.0, 0.5)
    node.mapping.update()
    before = pixels(target.image)
    op("bie.image_adjust_curves")
    after = pixels(target.image)
    check("Color Curves maps the colors", abs(float(after[12, 12, 0]) - 0.5) < 0.02, (after[12, 12], before[12, 12]))
    check("and keeps the alpha", np.allclose(after[..., 3], before[..., 3]))
    with override():
        bpy.ops.bie.image_curves_reset()
    check("Reset Curves", tuple(node.mapping.curves[3].points[1].location) == (1.0, 1.0))
    yield 0.3
    composite = pixels(document)
    check("the composite follows the curves", abs(float(composite[12, 12, 0]) - 0.5) < 0.03, composite[12, 12])

    # Save and reopen keeps groups and text.
    op("bie.image_layer_group_add")
    path = os.path.join(bpy.app.tempdir, "bie_groups_test.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    yield 0.6
    document = bpy.data.images["BIE Groups Test"]
    check("groups are kept in the file",
          names(document) == [("Text", "LAYER", False), ("Group", "GROUP", False), ("Red", "LAYER", True), ("Background", "LAYER", False)],
          names(document))
    composite = pixels(document)
    check("and the composite", abs(float(composite[12, 12, 0]) - 0.5) < 0.03, composite[12, 12])
    check("the curves are kept in the file", filters.curves_node() is not None)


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
            log("groups text curves: FAIL", FAILS)
        else:
            log("groups text curves: PASS")
        sys.stdout.flush()
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5, persistent=True)


main()
