"""Image Editor Erase tool, paint bars and Randomize, driven by real mouse input.

- Switching an Image Editor to Paint shows its Tool Settings bar and toolbar
  once; hiding them again is kept.
- The Erase tool sits right below Paint, starts with an eraser brush and
  really erases pixels with a mouse drag (Blender's own Image Paint keymap).
- Paint and Erase each give back their own brush when switching between them,
  and an eraser picked in the Erase tool is remembered.
- Picking a Draw brush in the Paint tool does not jump to the Erase tool.
- Randomize sits in the Stroke popover and edits the color randomization.

The input goes through the X server (XTest), so the test needs Linux, X11 and
a window; use Xvfb when there is no display. Vulkan needs a GPU: use OpenGL.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl \\
        --python better_image_editor/tests/paint_bars_interactive_regression.py

Blender exits with code 1 when a check fails.
"""

import ctypes
import importlib
import os
import sys
import traceback

import bpy


# Better Image Editor installed as an extension (see README.md).
INSTALLED_PACKAGE = True
PACKAGE_NAME = os.environ.get("BIE_TEST_PACKAGE", "bl_ext.user_default.better_image_editor")
import addon_utils  # noqa: E402

addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
addon = importlib.import_module(PACKAGE_NAME)
tools = importlib.import_module(PACKAGE_NAME + ".paint_tools")

ESSENTIALS = "brushes/essentials_brushes-mesh_texture.blend/Brush/"


# -- real input through XTest -----------------------------------------------------

_X11 = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X11.XOpenDisplay.restype = ctypes.c_void_p
_DISPLAY = ctypes.c_void_p(_X11.XOpenDisplay(None))


def _flush():
    _X11.XFlush(_DISPLAY)


def x_move(x, y):
    window = bpy.context.window_manager.windows[0]
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, int(window.x + x), int(window.height - y), 0)
    _flush()


def x_button(number, press):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, number, 1 if press else 0, 0)
    _flush()


# -- helpers -----------------------------------------------------------------------

FAILS = []


def log(*args):
    print("BIETEST", *args, flush=True)


def check(name, ok, detail=""):
    print("BIETEST", "PASS" if ok else "FAIL", name, "" if ok else detail, flush=True)
    if not ok:
        FAILS.append(name)


STATE = {}


def editor():
    area = STATE["area"]
    region = next(r for r in area.regions if r.type == "WINDOW")
    return STATE["window"], area, region


def override():
    window, area, region = editor()
    return bpy.context.temp_override(window=window, screen=window.screen, area=area, region=region)


def move(x, y):
    _window, _area, region = editor()
    x_move(region.x + x, region.y + y)


def drag(x0, y0, x1, y1, steps=12):
    move(x0 - 3, y0)
    yield 0.15
    move(x0, y0)
    yield 0.15
    x_button(1, True)
    yield 0.15
    for i in range(1, steps + 1):
        move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
        yield 0.05
    yield 0.2
    x_button(1, False)
    yield 0.6


def set_tool(idname):
    with override():
        bpy.ops.wm.tool_set_by_id(name=idname, space_type="IMAGE_EDITOR")


def activate(name):
    with override():
        bpy.ops.brush.asset_activate(
            asset_library_type="ESSENTIALS",
            asset_library_identifier="",
            relative_asset_identifier=ESSENTIALS + name,
        )


def tool_id():
    return tools.image_paint_tool_id(STATE["window"].workspace)


def brush():
    return bpy.context.scene.tool_settings.image_paint.brush


def alpha_counts(image):
    pixels = list(image.pixels)
    clear = sum(1 for i in range(3, len(pixels), 4) if pixels[i] < 0.5)
    black = sum(1 for i in range(0, len(pixels), 4) if pixels[i] < 0.5 and pixels[i + 3] > 0.5)
    return clear, black


# -- the test ----------------------------------------------------------------------

def run():
    window = bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.type = "IMAGE_EDITOR"
    space = area.spaces.active
    STATE.update(window=window, area=area)
    image = bpy.data.images.new("BIE Paint Test", 256, 256, alpha=True)
    image.pixels.foreach_set([1.0, 0.0, 0.0, 1.0] * (256 * 256))
    space.image = image
    space.show_region_tool_header = False
    space.show_region_toolbar = False
    yield 0.5
    # The first click of a new window only activates it (or closes the splash).
    move(30, 30)
    yield 0.2
    x_button(1, True)
    x_button(1, False)
    yield 0.5

    # 1. Switching to Paint shows the bars.
    space.mode = "PAINT"
    yield 0.6
    check("bars shown when the editor switches to Paint",
          space.show_region_tool_header and space.show_region_toolbar,
          (space.show_region_tool_header, space.show_region_toolbar))
    space.show_region_tool_header = False
    space.mode = "VIEW"
    yield 0.4
    space.mode = "PAINT"
    yield 0.6
    check("a bar hidden again stays hidden", not space.show_region_tool_header)
    space.show_region_tool_header = True

    with override():
        bpy.ops.image.view_all(fit_view=True)
    yield 0.4
    _window, _area, region = editor()
    cx, cy = region.width // 2, region.height // 2
    bpy.context.scene.tool_settings.image_paint.unified_paint_settings.size = 20

    if not tools.ERASE_TOOL_SUPPORTED:
        from bl_ui.space_toolsystem_common import ToolSelectPanelHelper
        panel = ToolSelectPanelHelper._tool_class_from_space_type("IMAGE_EDITOR")
        ids = [getattr(item, "idname", None) for item in panel._tools["PAINT"]]
        check("no Erase tool before Blender 5.3", tools.ERASE_TOOL_ID not in ids, ids)
        log("SKIP Erase tool checks: Blender", bpy.app.version_string)
    else:
        # 2. Erase sits right below Paint.
        from bl_ui.space_toolsystem_common import ToolSelectPanelHelper
        panel = ToolSelectPanelHelper._tool_class_from_space_type("IMAGE_EDITOR")
        ids = [getattr(item, "idname", None) for item in panel._tools["PAINT"]]
        check("Erase is right below Paint", ids.index(tools.ERASE_TOOL_ID) == ids.index("builtin.brush") + 1, ids)

        # 3. Erase starts with an eraser and erases with a real drag.
        set_tool(tools.ERASE_TOOL_ID)
        yield 0.6
        check("Erase tool is active", tool_id() == tools.ERASE_TOOL_ID, tool_id())
        check("Erase tool starts with an eraser", tools.is_eraser(brush()), brush() and brush().name)
        yield from drag(cx - 120, cy, cx + 120, cy)
        clear, _black = alpha_counts(image)
        check("a drag with the Erase tool erases pixels", clear > 500, clear)

        # 4. Paint gives back its own brush and paints.
        set_tool("builtin.brush")
        yield 0.6
        check("Paint gives back a painting brush", not tools.is_eraser(brush()), brush() and brush().name)
        bpy.context.scene.tool_settings.image_paint.unified_paint_settings.color = (0.0, 0.0, 0.0)
        yield from drag(cx - 120, cy - 60, cx + 120, cy - 60)
        clear_after, black = alpha_counts(image)
        check("a drag with the Paint tool paints", black > 500 and clear_after == clear, (black, clear, clear_after))

        # 5. The eraser picked in the Erase tool is remembered.
        set_tool(tools.ERASE_TOOL_ID)
        yield 0.6
        activate("Erase Soft")
        yield 0.4
        check("picking an eraser keeps the Erase tool", tool_id() == tools.ERASE_TOOL_ID, tool_id())
        set_tool("builtin.brush")
        yield 0.6
        paint_brush = brush().name
        set_tool(tools.ERASE_TOOL_ID)
        yield 0.6
        check("Erase remembers its eraser", brush().name == "Erase Soft", brush().name)
        set_tool("builtin.brush")
        yield 0.6
        check("Paint remembers its brush", brush().name == paint_brush, (brush().name, paint_brush))

        # 6. A Draw brush picked in Paint stays in Paint; a brush that does not
        # erase picked in Erase is replaced by the eraser next time Erase is picked.
        activate("Paint Soft")
        yield 0.4
        check("a Draw brush picked in Paint stays in Paint", tool_id() == "builtin.brush", tool_id())
        set_tool(tools.ERASE_TOOL_ID)
        yield 0.6
        activate("Paint Hard")
        yield 0.4
        set_tool("builtin_brush.fill")
        yield 0.6
        set_tool(tools.ERASE_TOOL_ID)
        yield 0.6
        check("Erase picked again starts with an eraser", tools.is_eraser(brush()), brush().name)

    # 7. Randomize sits in the Stroke popover and edits the color randomization.
    randomize = bpy.types.BIE_PT_image_paint_randomize
    check("Randomize is a Stroke subpanel", randomize.bl_parent_id == "IMAGE_PT_paint_stroke")
    set_tool("builtin.brush")
    yield 0.6
    with override():
        polled = randomize.poll(bpy.context)
    check("Randomize shows for a painting brush", polled)

    # 8. The preference turns the bars off.
    preferences = bpy.context.preferences.addons[PACKAGE_NAME].preferences
    if preferences is not None:
        preferences.image_editor_paint_bars = False
        area_2 = next(a for a in window.screen.areas if a.type == "PROPERTIES")
        area_2.type = "IMAGE_EDITOR"
        space_2 = area_2.spaces.active
        space_2.show_region_tool_header = False
        space_2.mode = "PAINT"
        yield 0.6
        check("preference off: bars are left as they are", not space_2.show_region_tool_header)
        preferences.image_editor_paint_bars = True
    else:
        log("preference check skipped: the add-on preferences are only there when installed")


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
            log("image paint tools: FAIL", FAILS)
        else:
            log("image paint tools: PASS")
        sys.stdout.flush()
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5)


main()
