"""Drawing Sequence: create an empty sequence plane and paint it frame by frame.

Needs a window (Linux: Xvfb) and the OpenGL backend::

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \
        --gpu-backend opengl --python tests/drawing_sequence_interactive_regression.py

Creates the plane with ``fbp.new_drawing_sequence``, checks the transparent
files and the Image Editor opened in Paint mode beside the 3D Viewport,
paints a stroke on two different drawings with the timeline moved in
between, saves the .blend and checks that exactly those two PNG files hold
the strokes, then reopens the file.

``FBP_TEST_WITH_BIE=1`` enables Better Image Editor from this repository
too. ``FBP_TEST_PACKAGE`` runs it against an installed extension
(``bl_ext.user_default.frame_by_plane``).
"""

import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path

import bpy


PACKAGE_NAME = os.environ.get("FBP_TEST_PACKAGE", "frame_by_plane")
if PACKAGE_NAME == "frame_by_plane":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    addon = importlib.import_module(PACKAGE_NAME)
    addon.register()
else:
    import addon_utils
    addon_utils.enable(PACKAGE_NAME, default_set=True, handle_error=None)
    addon = importlib.import_module(PACKAGE_NAME)
if os.environ.get("FBP_TEST_WITH_BIE") == "1":
    # Better Image Editor from this repository, enabled next to Frame By Plane.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    importlib.import_module("better_image_editor").register()
RESULT = {"ok": False}
W, H = 96, 64
FAILURES = []


def check(label, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + label + (f"  {detail}" if detail and not condition else ""), flush=True)
    if not condition:
        FAILURES.append(label)


def alpha_sum(path):
    import OpenImageIO as oiio
    buf = oiio.ImageBuf(str(path))
    pixels = buf.get_pixels(oiio.FLOAT)
    return float(pixels[..., 3].sum())


def image_editor():
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'IMAGE_EDITOR')
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return window, area, region


def redraw():
    window, area, region = image_editor()
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)


def stroke(color):
    window, area, region = image_editor()
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.wm.tool_set_by_id(name="builtin.brush", space_type='IMAGE_EDITOR')
        paint = bpy.context.scene.tool_settings.image_paint
        brush = paint.brush
        brush.color = color
        unified = getattr(paint, "unified_paint_settings", None)
        if unified is not None:
            unified.color = color
        cx, cy = region.width // 2, region.height // 2
        points = [{
            "name": "", "location": (0, 0, 0), "mouse": (cx + dx, cy), "mouse_event": (cx + dx, cy),
            "pressure": 1.0, "size": 40, "time": float(k), "is_start": k == 0, "x_tilt": 0, "y_tilt": 0,
        } for k, dx in enumerate(range(-60, 61, 4))]
        return bpy.ops.paint.image_paint(stroke=points, mode='NORMAL')


def goto(frame):
    """Move the playhead like the timeline does; the event loop then updates
    the scene and runs the frame handlers (Image Editors follow)."""
    window = bpy.context.window_manager.windows[0]
    area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
    with bpy.context.temp_override(window=window, area=area):
        bpy.ops.screen.frame_offset(delta=frame - bpy.context.scene.frame_current)
    yield 0.3
    redraw()


def steps():
    try:
        ds = importlib.import_module(f"{PACKAGE_NAME}.drawing_sequence")
        scene = bpy.context.scene
        scene.fbp_pre_duration = 2
        base = Path(tempfile.mkdtemp(prefix="fbp_drawing_seq_"))
        bpy.ops.wm.save_as_mainfile(filepath=str(base / "shot.blend"))
        window = bpy.context.window_manager.windows[0]
        view = max((a for a in window.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)
        region = next(r for r in view.regions if r.type == 'WINDOW')
        areas_before = len(window.screen.areas)
        with bpy.context.temp_override(window=window, area=view, region=region):
            result = bpy.ops.fbp.new_drawing_sequence(
                'EXEC_DEFAULT', name="Walk", directory="", width=W, height=H, frame_count=4,
            )
        check("operator finished", result == {'FINISHED'}, result)
        yield 0.5
        folder = base / "Walk"
        names = sorted(p.name for p in folder.glob("*.png"))
        check("four transparent PNGs beside the .blend", names == [f"walk_{i:04d}.png" for i in range(1, 5)], names)
        check("files start empty", all(alpha_sum(folder / n) == 0.0 for n in names))
        rigs = [o for o in bpy.context.scene.objects if ds.is_drawing_sequence(o)]
        check("one Drawing Sequence layer", len(rigs) == 1, rigs)
        rig = rigs[0]
        image = ds.rig_image(rig)
        check("plane plays the source files", image is not None and Path(bpy.path.abspath(image.filepath)).parent == folder,
              getattr(image, "filepath", None))
        check("screen split: one more area", len(window.screen.areas) == areas_before + 1)
        _window, area, _region = image_editor()
        space = area.spaces.active
        check("Image Editor shows the sequence in Paint mode", space.image == image and space.mode == 'PAINT',
              (space.image, space.mode))

        # Hold 2: frame 1-2 drawing 1, 3-4 drawing 2, 5-6 drawing 3.
        start = scene.frame_start
        yield from goto(start + 2)
        check("Image Editor follows the plane (drawing 2)", space.image_user.frame_current == 2,
              space.image_user.frame_current)
        redraw()
        check("stroke on drawing 2", stroke((1.0, 0.0, 0.0)) == {'FINISHED'})
        yield 0.2
        check("sequence is dirty", image.is_dirty)
        yield from goto(start + 6)  # drawing 4
        yield from goto(start + 4)  # drawing 3
        check("Image Editor follows the plane (drawing 3)", space.image_user.frame_current == 3,
              space.image_user.frame_current)
        check("stroke on drawing 3", stroke((0.0, 0.0, 1.0)) == {'FINISHED'})

        yield 0.2
        bpy.ops.wm.save_mainfile()
        sums = [alpha_sum(folder / n) for n in names]
        print("ALPHA", sums, flush=True)
        check("saving the .blend wrote drawings 2 and 3 only",
              sums[0] == 0.0 and sums[1] > 10 and sums[2] > 10 and sums[3] == 0.0, sums)
        check("nothing left to write", not image.is_dirty)

        # The Image Editor shows something else: saving still writes the drawing.
        yield from goto(start)  # drawing 1
        check("stroke on drawing 1", stroke((0.0, 1.0, 0.0)) == {'FINISHED'})
        yield 0.2
        space.image = None
        bpy.ops.wm.save_mainfile()
        check("saving without an Image Editor on the sequence wrote drawing 1", alpha_sum(folder / names[0]) > 10)
        check("drawing 4 still empty", alpha_sum(folder / names[3]) == 0.0)

        bpy.ops.wm.open_mainfile(filepath=str(base / "shot.blend"))
        yield 0.5
        rig = next(o for o in bpy.context.scene.objects if ds.is_drawing_sequence(o))
        check("reopened: plane still a Drawing Sequence", ds.rig_image(rig) is not None)
        RESULT["ok"] = not FAILURES
    except Exception:
        traceback.print_exc()
        RESULT["ok"] = False
    print("DRAWING SEQUENCE " + ("OK" if RESULT["ok"] else f"FAILED {FAILURES}"), flush=True)
    os._exit(0 if RESULT["ok"] else 1)


_STEPS = steps()


def tick():
    try:
        return next(_STEPS)
    except StopIteration:
        return None


bpy.app.timers.register(tick, first_interval=1.0, persistent=True)
