"""Better Timeline in a real window, driven by real keyboard and mouse input.

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \\
        --gpu-backend opengl --python better_timeline/tests/interactive_regression.py

Needs Better Timeline installed as an extension in the user_default repository.
BTL_SCREENSHOT_DIR=<folder> also saves screenshots of the pinned Scrub Bar.

Checks:
* the < shortcut is in the 3D View and time editor keymaps, the header button once;
* holding < over the Viewport scrubs, releasing glides back to the start frame;
* the header pin keeps the bar open, the same button closes it;
* Preferences draw both tabs without a UILayout error; the live preview toggles;
* Frame By Plane's tutorial hook receives the "scrub_bar.started" event.
"""

import ctypes
import importlib
import os
import sys
import traceback
from pathlib import Path

import addon_utils
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ui_layout_stub import StubLayout  # noqa: E402

PACKAGE = os.environ.get("BTL_TEST_PACKAGE", "bl_ext.user_default.better_timeline")
addon_utils.enable(PACKAGE, default_set=True, handle_error=None)
scrub = importlib.import_module(f"{PACKAGE}.scrub_bar")
SHOTS = os.environ.get("BTL_SCREENSHOT_DIR", "")

_X11 = ctypes.CDLL("libX11.so.6")
_XTEST = ctypes.CDLL("libXtst.so.6")
_X11.XOpenDisplay.restype = ctypes.c_void_p
_X11.XStringToKeysym.restype = ctypes.c_ulong
_X11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
_DISPLAY = ctypes.c_void_p(_X11.XOpenDisplay(None))

FAILS = []


def check(name, ok, detail=""):
    print(("[PASS] " if ok else "[FAIL] ") + name + ("" if ok else f"  {detail}"), flush=True)
    if not ok:
        FAILS.append(name)


def x_key(name, press):
    code = _X11.XKeysymToKeycode(_DISPLAY, _X11.XStringToKeysym(name.encode()))
    _XTEST.XTestFakeKeyEvent(_DISPLAY, code, 1 if press else 0, 0)
    _X11.XFlush(_DISPLAY)


def x_button(number, press):
    _XTEST.XTestFakeButtonEvent(_DISPLAY, number, 1 if press else 0, 0)
    _X11.XFlush(_DISPLAY)


def view3d():
    window = bpy.context.window_manager.windows[0]
    area = max((a for a in window.screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == "WINDOW")
    return window, area, region


def move(x, y):
    window, _area, region = view3d()
    sx, sy = int(window.x + region.x + x), int(window.height - (region.y + y))
    _XTEST.XTestFakeMotionEvent(_DISPLAY, -1, sx, sy, 0)
    _X11.XFlush(_DISPLAY)


def screenshot(name):
    """Grab the X screen (Blender's own screenshot is black under Xvfb)."""
    if not SHOTS:
        return
    import subprocess

    os.makedirs(SHOTS, exist_ok=True)
    subprocess.run(["import", "-window", "root", os.path.join(SHOTS, name)], check=False)


def case_registration():
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    items = [(km.name, kmi.type, kmi.shift) for km in keyconfig.keymaps for kmi in km.keymap_items
             if kmi.idname in {"btl.grease_pencil_frame_scrub", "btl.timeline_hold_scrub"}]
    check("< shortcut in 3D View", ("3D View", "GRLESS", False) in items, str(items))
    check("< shortcut in time editors", any(name != "3D View" for name, _t, _s in items), str(items))
    header = bpy.types.VIEW3D_HT_header
    hooks = [cb for cb in header.draw._draw_funcs if getattr(cb, "_btl_scrub_center_patch", False)]
    check("header hook installed once", len(hooks) == 1, str(hooks))
    yield 0.1


def case_hold_scrub():
    # The first click of a new window only gives it the focus.
    move(30, 30)
    yield 0.2
    x_button(1, True)
    x_button(1, False)
    yield 0.4
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 100
    scene.frame_set(20)
    heard = []
    namespace = bpy.app.driver_namespace.setdefault("better_addons_events", {})
    namespace.setdefault("scrub_bar.started", {})["test"] = lambda context: heard.append(True)
    _window, _area, region = view3d()
    cx, cy = region.width // 2, region.height // 2
    move(cx, cy)
    yield 0.3
    x_key("Shift_L", True)
    x_key("comma", True)
    yield 0.4
    check("holding < starts the Scrub Bar", scrub._ACTIVE_OPERATOR is not None)
    check("Frame By Plane hook hears it", bool(heard))
    # The bar is vertical on the left edge by default: scrub along it.
    for step in range(1, 13):
        move(cx, cy + step * 20)
        yield 0.05
    yield 0.3
    moved = scene.frame_current
    check("moving the pointer scrubs", moved != 20, f"frame {moved}")
    screenshot("scrub_hold.png")
    x_key("comma", False)
    x_key("Shift_L", False)
    yield 1.5
    check("release glides back to the start frame", scene.frame_current == 20, f"frame {scene.frame_current}")
    check("Scrub Bar closed after release", scrub._ACTIVE_OPERATOR is None)
    namespace["scrub_bar.started"].pop("test", None)


def case_pin():
    window, area, region = view3d()
    with bpy.context.temp_override(window=window, area=area, region=region):
        result = bpy.ops.btl.toggle_grease_pencil_scrub_slider()
    yield 0.6
    active = scrub._ACTIVE_OPERATOR
    check("header pin opens the bar", result == {"FINISHED"} and active is not None
          and bool(getattr(active, "_is_persistent", False)), str(result))
    screenshot("scrub_pinned.png")
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.btl.toggle_grease_pencil_scrub_slider()
    yield 0.4
    check("header pin closes the bar", scrub._ACTIVE_OPERATOR is None)


class _PanelProxy:
    """``self`` for a draw function: a recording layout, the real properties."""

    def __init__(self, cls, owner):
        object.__setattr__(self, "_cls", cls)
        object.__setattr__(self, "_owner", owner)
        object.__setattr__(self, "layout", StubLayout())

    def __getattr__(self, name):
        owner = object.__getattribute__(self, "_owner")
        cls = object.__getattribute__(self, "_cls")
        attribute = getattr(cls, name, None)
        if callable(attribute) and name.startswith("_draw"):
            return lambda *args: attribute(self, *args)
        return getattr(owner, name)


def case_preferences():
    prefs = bpy.context.preferences.addons[PACKAGE].preferences
    for tab in ("SCRUB", "TIMELINES"):
        prefs.tab = tab
        proxy = _PanelProxy(type(prefs), prefs)
        layout = proxy.layout
        try:
            type(prefs).draw(proxy, bpy.context)
            check(f"preferences draw: {tab}", len(layout.calls) > 5, str(len(layout.calls)))
        except Exception as exc:
            check(f"preferences draw: {tab}", False, f"{exc}\n{traceback.format_exc()}")
    prefs.tab = "SCRUB"
    check("live preview starts", scrub._start_scrub_preview() and scrub.is_scrub_preview_active())
    yield 0.2
    scrub._stop_scrub_preview()
    check("live preview stops", not scrub.is_scrub_preview_active())


def run_all():
    yield 1.0
    for case in (case_registration, case_hold_scrub, case_pin, case_preferences):
        try:
            yield from case()
        except Exception:
            traceback.print_exc()
            check(case.__name__, False, "raised")


def main():
    steps = run_all()

    def tick():
        try:
            return next(steps)
        except StopIteration:
            pass
        except Exception:
            traceback.print_exc()
            FAILS.append("runner")
        print("Better Timeline interactive:", "FAIL " + str(FAILS) if FAILS else "PASS", flush=True)
        os._exit(1 if FAILS else 0)

    bpy.app.timers.register(tick, first_interval=1.5)


main()
