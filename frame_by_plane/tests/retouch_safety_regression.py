"""Retouch layers never lose work: renamed drawings, failed saves, damaged list.

Renaming a sequence on disk renames its layers and masks too; a stroke whose
file cannot be written stays in memory until it can; a damaged
``fbp_layers.json`` is rebuilt from its backup and the folders.
"""

import importlib
import json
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
addon = importlib.import_module(PACKAGE_NAME)

W, H = 8, 6


def write_png(path, pixels):
    """``pixels``: rows top first of (r, g, b, a) byte tuples."""
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"".join(bytes(px) for px in row) for row in pixels)
    height, width = len(pixels), len(pixels[0])
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def solid(rgba):
    return [[tuple(rgba)] * W for _ in range(H)]


def pixel(path, x, y):
    import OpenImageIO as oiio
    config = oiio.ImageSpec()
    config.attribute("oiio:UnassociatedAlpha", 1)
    buf = oiio.ImageBuf(str(path), 0, 0, config)
    values = buf.getpixel(x, y)
    return tuple(int(round(v * 255)) for v in values)


def rigs():
    return [obj for obj in bpy.context.scene.objects if bool(getattr(obj, "is_fbp_control", False))]


if not INSTALLED_PACKAGE:
    addon.register()
temporary = []
try:
    native = importlib.import_module(f"{PACKAGE_NAME}.native_backend")
    pl = importlib.import_module(f"{PACKAGE_NAME}.paint_layers")
    operator_import = importlib.import_module(f"{PACKAGE_NAME}.operator_import")
    for operator_class in (operator_import.FBP_OT_ImportSequence, operator_import.FBP_OT_RenameSequenceForBlender):
        if getattr(bpy.types, operator_class.__name__, None) is None:
            bpy.utils.register_class(operator_class)
            temporary.append(operator_class)

    import numpy as np

    workdir = Path(tempfile.mkdtemp(prefix="fbp_retouch_safety_"))
    names = [f"shot_{index:04d}.png" for index in range(1, 4)]
    for name, color in zip(names, [(200, 0, 0, 255), (0, 200, 0, 255), (0, 0, 200, 255)]):
        write_png(workdir / name, solid(color))
    assert bpy.ops.fbp.import_sequence(
        'EXEC_DEFAULT', synchronous=True, filepath=str(workdir / names[0]),
        directory=str(workdir), files=[{"name": name} for name in names],
        media_filter='IMAGES',
    ) == {'FINISHED'}
    (rig,) = rigs()
    rig.fbp_start_frame = 1
    scene = bpy.context.scene
    layers_dir = workdir / pl.LAYERS_DIRNAME

    def shown(index):
        """Left pixel of the file the plane plays for one drawing."""
        directory, files = native._runtime_sequence_from_material(native._native_material_from_rig(rig))
        return pixel(Path(directory) / files[index], 0, 0)

    def rename(**options):
        for obj in bpy.context.selected_objects:
            obj.select_set(False)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        try:
            return bpy.ops.fbp.rename_sequence_for_blender('EXEC_DEFAULT', confirm_disk_rename=True, **options)
        except RuntimeError:  # An ERROR report raises in scripts.
            return {'CANCELLED'}

    # --- Rename on disk ----------------------------------------------------
    assert pl.add_layer(rig) == ""
    folder = pl.layer_items(rig)[0].folder
    assert pl.set_mask(rig, 0, True) == ""
    write_png(layers_dir / folder / names[1], solid((255, 255, 255, 255)))
    write_png(layers_dir / folder / pl.MASK_DIRNAME / names[1], solid((255, 255, 255, 255)))
    assert pl.refresh_plane(rig)
    assert shown(1) == (255, 255, 255, 255), shown(1)

    # A retouch file already using the new name blocks the rename untouched.
    write_png(layers_dir / folder / "scene_0002.png", solid((9, 9, 9, 255)))
    assert rename(prefix="scene") == {'CANCELLED'}
    assert sorted(path.name for path in workdir.glob("*.png")) == names
    (layers_dir / folder / "scene_0002.png").unlink()

    # A failure after the originals moved puts every name back.
    real_rename = os.rename

    def failing_rename(source, target):
        if os.path.basename(target) == "scene_0002.png" and pl.LAYERS_DIRNAME in target:
            raise PermissionError("locked")
        return real_rename(source, target)

    os.rename = failing_rename
    try:
        assert rename(prefix="scene") == {'CANCELLED'}
    finally:
        os.rename = real_rename
    assert sorted(path.name for path in workdir.glob("*.png")) == names
    assert [path.name for path in (layers_dir / folder).glob("*.png")] == [names[1]]
    assert not list(workdir.rglob(".fbp_tmp_*"))

    assert rename(prefix="scene") == {'FINISHED'}
    assert (layers_dir / folder / "scene_0002.png").is_file()
    assert (layers_dir / folder / pl.MASK_DIRNAME / "scene_0002.png").is_file()
    assert [shown(index) for index in range(3)] == [(200, 0, 0, 255), (255, 255, 255, 255), (0, 0, 200, 255)]
    # Renumbering overlaps old and new names.
    assert rename(prefix="scene", start_index=2) == {'FINISHED'}
    assert [path.name for path in (layers_dir / folder).glob("*.png")] == ["scene_0003.png"]
    assert [shown(index) for index in range(3)] == [(200, 0, 0, 255), (255, 255, 255, 255), (0, 0, 200, 255)]

    # --- A stroke that cannot be written -----------------------------------
    assert pl.set_mask(rig, 0, False) == ""
    scene.frame_set(1)
    assert pl.start_session(bpy.context, rig) == ""
    first = pl.current_drawing(rig)
    assert rename(prefix="other") == {'CANCELLED'}, "renamed while retouching"
    target = Path(pl._SESSION["canvas_path"])
    stroke = np.tile(np.array([1.0, 0.5, 0.0, 0.5], np.float32), W * H)

    def paint(values):
        image = bpy.data.images[pl._SESSION["images"]["canvas"]]
        image.pixels.foreach_set(values)
        image.update()

    def canvas():
        values = np.zeros(W * H * 4, np.float32)
        bpy.data.images[pl._SESSION["images"]["canvas"]].pixels.foreach_get(values)
        return values

    paint(stroke)
    target.mkdir()  # A folder in the way: the file cannot be written.
    scene.frame_set(3)
    pl._session_frame_changed()
    assert pl.current_drawing(rig) != first and pl.unsaved_count() == 1
    scene.frame_set(1)
    pl._session_frame_changed()
    assert np.allclose(canvas(), stroke, atol=1 / 255), "the stroke was lost"
    pl.finish_session(bpy.context)
    assert pl.unsaved_count() == 1
    assert rename(prefix="other") == {'CANCELLED'}, "renamed with unsaved strokes"
    target.rmdir()
    pl.fbp_paint_layers_save_pre()
    assert pl.unsaved_count() == 0 and pixel(target, 0, 0) == (255, 128, 0, 128), pixel(target, 0, 0)
    assert rig.name in pl._PENDING_REFRESH
    assert pl.refresh_plane(rig)
    assert shown(0) != (200, 0, 0, 255), "the plane does not show the saved stroke"

    # Visiting a drawing again does not darken its soft strokes.
    assert pl.start_session(bpy.context, rig) == ""
    for frame in (3, 1, 3, 1):
        scene.frame_set(frame)
        pl._session_frame_changed()
    pl.finish_session(bpy.context)
    assert pixel(target, 0, 0) == (255, 128, 0, 128), pixel(target, 0, 0)
    # Straight alpha in every format with transparency, and when merging.
    soft = np.tile(np.array([1.0, 0.5, 0.0, 0.5], np.float32), (H, W, 1))
    for extension in (".png", ".tif", ".tga", ".webp", ".exr"):
        path = str(workdir / f"soft{extension}")
        pl.write_rgba(path, soft)
        read = pl.read_rgba(path)
        assert np.allclose(read[0, 0], soft[0, 0], atol=0.03), (extension, read[0, 0])
    over_white = pl.over(np.ones((H, W, 4), np.float32), soft, soft[:, :, 3])
    assert np.allclose(over_white[0, 0], (1.0, 0.75, 0.5, 1.0), atol=1e-5), over_white[0, 0]

    # A failed write keeps the file saved before, and leaves no temporary file.
    saved = target.read_bytes()
    assert pl.start_session(bpy.context, rig) == ""
    paint(np.ones(W * H * 4, np.float32))
    real_replace = os.replace

    def failing_replace(source, destination):
        if os.path.basename(destination) == target.name:
            raise OSError("disk full")
        return real_replace(source, destination)

    os.replace = failing_replace
    try:
        pl._save_session_target()
    finally:
        os.replace = real_replace
    assert target.read_bytes() == saved and pl.unsaved_count() == 1
    assert not list(target.parent.glob(".*")), list(target.parent.glob(".*"))
    pl.finish_session(bpy.context)
    assert pl.unsaved_count() == 0 and pixel(target, 0, 0) == (255, 255, 255, 255)

    # --- Damaged fbp_layers.json -------------------------------------------
    assert pl.add_layer(rig, "Ink") == ""
    pl.layer_items(rig)[0].opacity = 0.5
    assert pl.add_layer(rig, "Light") == ""
    manifest = layers_dir / pl.MANIFEST_NAME
    before = {layer["folder"] for layer in pl.read_manifest(layers_dir)["layers"]}
    assert len(before) == 3
    for damage in (manifest.read_text(encoding="utf-8")[:40], "[]", ""):
        manifest.write_text(damage, encoding="utf-8")
        read = pl.read_manifest(layers_dir)["layers"]
        assert {layer["folder"] for layer in read} == before, (damage, read)
        assert [layer["opacity"] for layer in read if layer["name"] == "Ink"] == [0.5], read
    assert pl.add_layer(rig) == ""
    assert before < {layer["folder"] for layer in json.loads(manifest.read_text(encoding="utf-8"))["layers"]}
    assert (layers_dir / pl.MANIFEST_DAMAGED_NAME).is_file()
    # Without a backup the folders are enough; a removed layer stays removed.
    removed = pl.layer_items(rig)[0].folder
    assert pl.remove_layer(rig, 0) == ""
    (layers_dir / pl.MANIFEST_BACKUP_NAME).unlink()
    manifest.write_text("{", encoding="utf-8")
    assert {layer["folder"] for layer in pl.read_manifest(layers_dir)["layers"]} == before
    assert removed not in before
    print("FBPTEST retouch_safety: PASS")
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
