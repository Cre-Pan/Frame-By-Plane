"""Retouch session with real brush strokes in the 3D Viewport.

Needs a window (Linux: Xvfb) and the OpenGL backend::

    xvfb-run -a -s "-screen 0 1600x1000x24" blender --factory-startup \
        --gpu-backend opengl --python tests/paint_layers_interactive_regression.py

Paints a layer on one drawing, moves to another drawing (the first is saved),
paints the original's mask there, finishes, and checks the files on disk, the
merged frames the plane plays and that the original files are unchanged.
"""

import hashlib
import importlib
import os
import struct
import sys
import tempfile
import traceback
import zlib
from pathlib import Path

import bpy


PACKAGE_NAME = os.environ.get("FBP_TEST_PACKAGE", "frame_by_plane")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
addon = importlib.import_module(PACKAGE_NAME)
RESULT = {"ok": False}
W, H = 64, 64


def write_png(path, rgba):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgba) * W
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * H))
        + chunk(b"IEND", b"")
    )


def center(path):
    import OpenImageIO as oiio
    return tuple(int(round(v * 255)) for v in oiio.ImageBuf(str(path)).getpixel(W // 2, H // 2))


def view3d():
    window = bpy.context.window_manager.windows[0]
    area = max((a for a in window.screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    return window, area, region


def redraw():
    window, area, region = view3d()
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)


def stroke(color):
    window, area, region = view3d()
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.wm.tool_set_by_id(name="builtin.brush")
        paint = bpy.context.scene.tool_settings.image_paint
        brush = paint.brush
        brush.color = color
        unified = getattr(paint, "unified_paint_settings", None)
        if unified is not None:
            unified.color = color
        cx, cy = region.width // 2, region.height // 2
        points = [{
            "name": "", "location": (0, 0, 0), "mouse": (cx + dx, cy), "mouse_event": (cx + dx, cy),
            "pressure": 1.0, "size": 60, "time": float(k), "is_start": k == 0, "x_tilt": 0, "y_tilt": 0,
        } for k, dx in enumerate(range(-40, 41, 4))]
        assert bpy.ops.paint.image_paint(stroke=points, mode='NORMAL') == {'FINISHED'}


def run():
    try:
        addon.register()
        pl = importlib.import_module(f"{PACKAGE_NAME}.paint_layers")
        native = importlib.import_module(f"{PACKAGE_NAME}.native_backend")
        workdir = Path(tempfile.mkdtemp(prefix="fbp_paint_session_"))
        names = [f"shot_{index:04d}.png" for index in range(1, 4)]
        for name, color in zip(names, [(200, 0, 0, 255), (0, 200, 0, 255), (0, 0, 200, 255)]):
            write_png(workdir / name, color)
        originals = {name: hashlib.sha256((workdir / name).read_bytes()).hexdigest() for name in names}
        assert bpy.ops.fbp.import_sequence(
            'EXEC_DEFAULT', synchronous=True, filepath=str(workdir / names[0]),
            directory=str(workdir), files=[{"name": name} for name in names],
            media_filter='IMAGES',
        ) == {'FINISHED'}
        rig = next(obj for obj in bpy.context.scene.objects if getattr(obj, "is_fbp_control", False))
        plane = rig.fbp_plane_target
        for obj in bpy.context.selected_objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        bpy.context.scene.frame_set(3)  # drawing 2
        window, area, region = view3d()
        with bpy.context.temp_override(window=window, area=area, region=region):
            plane.select_set(True)
            bpy.ops.view3d.view_axis(type='FRONT')
            bpy.ops.view3d.view_selected()
            plane.select_set(False)
            assert bpy.ops.fbp.paint_layers_edit() == {'FINISHED'}
        assert pl.session_active(rig)
        assert bpy.context.object == plane and plane.mode == 'TEXTURE_PAINT'
        assert plane.data.materials[0].name == pl._PREVIEW_MATERIAL
        redraw()
        stroke((1.0, 1.0, 1.0))
        # Image Editor preview: the whole stack, never the bare transparent layer.
        import gpu
        from mathutils import Matrix
        ui = importlib.import_module(f"{PACKAGE_NAME}.paint_layers_ui")
        offscreen = gpu.types.GPUOffScreen(32, 32)
        with offscreen.bind():
            fb = gpu.state.active_framebuffer_get()
            fb.clear(color=(0.0, 0.0, 0.0, 0.0))
            to_ndc = Matrix.Translation((-1.0, -1.0, 0.0)) @ Matrix.Diagonal((2.0, 2.0, 1.0, 1.0))
            assert ui.draw_session_preview(to_ndc)
            pixels = fb.read_color(0, 0, 32, 32, 4, 0, 'FLOAT')
        offscreen.free()
        pixels.dimensions = 32 * 32 * 4
        corner = tuple(round(v, 2) for v in pixels[0:4])
        middle = tuple(round(v, 2) for v in pixels[(16 * 32 + 16) * 4:(16 * 32 + 16) * 4 + 4])
        print("PREVIEW", corner, middle, flush=True)
        assert middle[0] > 0.9 and middle[1] > 0.9, ("stroke not in preview", middle)
        assert corner[1] > 0.6 and corner[0] < 0.2, ("original drawing missing from preview", corner)
        layers_dir = Path(pl.rig_layers_dir(rig))
        folder = rig.fbp_paint_layers[0].folder

        # Another drawing: the stroke on drawing 2 is saved to its layer file.
        bpy.context.scene.frame_set(6)  # drawing 3
        assert (layers_dir / folder / names[1]).is_file(), "layer of drawing 2 not saved"
        assert not (layers_dir / folder / names[2]).exists()
        with bpy.context.temp_override(window=window, area=area, region=region):
            assert bpy.ops.fbp.paint_layer_mask(original=True, enable=True) == {'FINISHED'}
        assert rig.fbp_paint_target == 'ORIGINAL_MASK'
        redraw()
        stroke((0.0, 0.0, 0.0))
        with bpy.context.temp_override(window=window, area=area, region=region):
            assert bpy.ops.fbp.paint_layers_edit() == {'FINISHED'}
        assert not pl.session_active()
        assert plane.data.materials[0] and plane.data.materials[0].name != pl._PREVIEW_MATERIAL
        assert (layers_dir / pl.ORIGINAL_DIRNAME / pl.MASK_DIRNAME / names[2]).is_file()

        assert pl.rig_plays_composite(rig)
        mat = native._native_material_from_rig(rig)
        directory, files = native._runtime_sequence_from_material(mat)
        painted = center(Path(directory) / files[1])
        assert painted[:3] == (255, 255, 255), painted
        masked = center(Path(directory) / files[2])
        assert masked[3] == 0, masked
        assert os.path.samefile(Path(directory) / files[0], workdir / names[0])
        assert native.fbp_native_rig_contract_issues(rig) == []
        for name in names:
            assert hashlib.sha256((workdir / name).read_bytes()).hexdigest() == originals[name], name
        kept = [(image.name, image.users) for image in bpy.data.images if image.get("fbp_paint_layers_temp") and image.users]
        assert not kept, kept
        RESULT["ok"] = True
        print("FBPTEST paint_layers_interactive: PASS", flush=True)
    except Exception:
        traceback.print_exc()
    finally:
        try:
            addon.unregister()
        except Exception:
            traceback.print_exc()
        sys.stdout.flush()
        os._exit(0 if RESULT["ok"] else 1)


bpy.app.timers.register(run, first_interval=1.5)
