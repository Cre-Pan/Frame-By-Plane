"""Retouch layers: ``+Livelli`` next to the drawings, merged into ``.composito``.

Checks that the original files are never written, that the plane plays the
merged frames (so effects sampling the image see the retouch), that masks,
clipping, visibility and opacity merge like an image editor, and that removing
the last layer makes the plane play the original files again.
"""

import hashlib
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


def left_half(rgba):
    return [[tuple(rgba) if x < W // 2 else (0, 0, 0, 0) for x in range(W)] for _ in range(H)]


def pixel(path, x, y):
    import OpenImageIO as oiio
    buf = oiio.ImageBuf(str(path))
    values = buf.getpixel(x, y)
    return tuple(int(round(v * 255)) for v in values)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rigs():
    return [obj for obj in bpy.context.scene.objects if bool(getattr(obj, "is_fbp_control", False))]


if not INSTALLED_PACKAGE:
    addon.register()
temporary = []
try:
    native = importlib.import_module(f"{PACKAGE_NAME}.native_backend")
    pl = importlib.import_module(f"{PACKAGE_NAME}.paint_layers")
    path_utils = importlib.import_module(f"{PACKAGE_NAME}.path_utils")
    operator_import = importlib.import_module(f"{PACKAGE_NAME}.operator_import")
    if getattr(bpy.types, operator_import.FBP_OT_ImportSequence.__name__, None) is None:
        bpy.utils.register_class(operator_import.FBP_OT_ImportSequence)
        temporary.append(operator_import.FBP_OT_ImportSequence)

    assert path_utils.is_hidden_import_name(pl.LAYERS_DIRNAME)

    workdir = Path(tempfile.mkdtemp(prefix="fbp_paint_layers_"))
    colors = [(200, 0, 0, 255), (0, 200, 0, 255), (0, 0, 200, 255)]
    names = [f"shot_{index:04d}.png" for index in range(1, 4)]
    for name, color in zip(names, colors):
        write_png(workdir / name, solid(color))
    originals = {name: digest(workdir / name) for name in names}

    assert bpy.ops.fbp.import_sequence(
        'EXEC_DEFAULT', synchronous=True, filepath=str(workdir / names[0]),
        directory=str(workdir), files=[{"name": name} for name in names],
        media_filter='IMAGES',
    ) == {'FINISHED'}
    (rig,) = rigs()
    rig.fbp_start_frame = 1
    # Drawing 2 held for 3 frames: the retouch follows the drawing.
    rig.fbp_images[1].duration = 3
    bpy.context.scene.frame_set(1)

    source_directory, source_files = pl.rig_sequence(rig)
    assert os.path.samefile(source_directory, workdir), source_directory
    # Default hold is 2 frames: 1-2 drawing 1, 3-5 drawing 2, 6-7 drawing 3.
    assert [pl.current_drawing(rig, frame) for frame in range(1, 8)] == [
        names[0], names[0], names[1], names[1], names[1], names[2], names[2],
    ]
    assert not pl.rig_plays_composite(rig)

    # One layer, painted on drawing 2 only.
    assert pl.add_layer(rig) == ""
    layers_dir = Path(pl.rig_layers_dir(rig))
    assert layers_dir == workdir / pl.LAYERS_DIRNAME
    manifest = json.loads((layers_dir / pl.MANIFEST_NAME).read_text(encoding="utf-8"))
    folder = manifest["layers"][0]["folder"]
    write_png(layers_dir / folder / names[1], left_half((255, 255, 255, 255)))
    assert pl.refresh_plane(rig)
    assert pl.rig_plays_composite(rig), "plane must play the merged frames"
    mat = native._native_material_from_rig(rig)
    runtime_directory, runtime_files = native._runtime_sequence_from_material(mat)
    composite = Path(runtime_directory)
    assert composite == layers_dir / pl.COMPOSITE_DIRNAME
    assert native.fbp_native_rig_contract_issues(rig) == [], native.fbp_native_rig_contract_issues(rig)
    node = native.fbp_native_sequence_nodes(mat)[0]
    assert os.path.dirname(bpy.path.abspath(node.image.filepath)) == str(composite)
    merged = composite / runtime_files[1]
    assert pixel(merged, 0, 0) == (255, 255, 255, 255), pixel(merged, 0, 0)
    assert pixel(merged, W - 1, 0) == (0, 200, 0, 255), pixel(merged, W - 1, 0)
    for index in (0, 2):
        assert os.path.samefile(composite / runtime_files[index], workdir / names[index]), index

    # Opacity 50%.
    pl.sync_rig_from_disk(rig)
    pl._SYNCING.add(rig.as_pointer())
    rig.fbp_paint_layers[0].opacity = 0.5
    pl._SYNCING.discard(rig.as_pointer())
    pl.save_rig_manifest(rig)
    assert pl.refresh_plane(rig)
    r, g, b, a = pixel(merged, 0, 0)
    assert abs(r - 128) <= 1 and abs(g - 228) <= 1 and a == 255, (r, g, b, a)

    # Mask on the original: black hides the original's pixels (drawing 1).
    assert pl.set_mask(rig, -1, True) == ""
    mask = [[(0, 0, 0, 255) if y < H // 2 else (255, 255, 255, 255) for _x in range(W)] for y in range(H)]
    write_png(Path(pl.original_mask_file(str(layers_dir), names[0])), mask)
    assert pl.refresh_plane(rig)
    first = composite / runtime_files[0]
    assert not os.path.samefile(first, workdir / names[0])
    assert pixel(first, 0, 0)[3] == 0 and pixel(first, 0, H - 1) == (200, 0, 0, 255)

    # Clipping layer above: paints only inside the layer below it. A new
    # layer goes above the active row (the original mask is active now).
    assert rig.fbp_paint_layers[rig.fbp_paint_layers_index].is_original
    pl._SYNCING.add(rig.as_pointer())
    rig.fbp_paint_layers_index = 0
    pl._SYNCING.discard(rig.as_pointer())
    assert pl.add_layer(rig) == ""
    pl.sync_rig_from_disk(rig)
    top = rig.fbp_paint_layers[0]
    pl._SYNCING.add(rig.as_pointer())
    top.clip = True
    rig.fbp_paint_layers[1].opacity = 1.0
    pl._SYNCING.discard(rig.as_pointer())
    pl.save_rig_manifest(rig)
    write_png(layers_dir / top.folder / names[1], solid((0, 0, 255, 255)))
    write_png(layers_dir / top.folder / names[2], solid((255, 255, 0, 255)))
    assert pl.refresh_plane(rig)
    assert pixel(merged, 0, 0) == (0, 0, 255, 255), pixel(merged, 0, 0)
    assert pixel(merged, W - 1, 0) == (0, 200, 0, 255), "clipped outside its base"
    # Drawing 3 has no pixels on the base layer: the clipped layer shows nothing.
    third = composite / runtime_files[2]
    assert pixel(third, 0, 0) == (0, 0, 200, 255), pixel(third, 0, 0)

    # Hidden base layer hides the clipped one too.
    pl._SYNCING.add(rig.as_pointer())
    rig.fbp_paint_layers[1].visible = False
    pl._SYNCING.discard(rig.as_pointer())
    pl.save_rig_manifest(rig)
    assert pl.refresh_plane(rig)
    assert os.path.samefile(merged, workdir / names[1]) or pixel(merged, 0, 0) == (0, 200, 0, 255)

    # The Layers panel draws with valid UILayout calls (layers, masks, clip).
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from ui_layout_stub import StubLayout
    paint_layers_ui = importlib.import_module(f"{PACKAGE_NAME}.paint_layers_ui")
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.context.scene.frame_set(3)
    stub = StubLayout()
    paint_layers_ui.draw_layers_panel(stub, bpy.context)
    drawn = [call for call in stub.calls if call[0] == "operator"]
    assert any(call[1][0] == "fbp.paint_layers_edit" for call in drawn), drawn
    assert any(call[0] == "template_list" for call in stub.calls)
    # List rows, top first; the original drawing is always the last row.
    assert [item.is_original for item in rig.fbp_paint_layers] == [False, False, True]
    row_stub = StubLayout()
    for index, item in enumerate(rig.fbp_paint_layers):
        paint_layers_ui.FBP_UL_PaintLayers.draw_item(
            None, bpy.context, row_stub, rig, item, 0, rig, "fbp_paint_layers_index", index,
        )
    targets = [call for call in row_stub.calls if call[0] == "operator" and call[1][0] == "fbp.paint_layer_target"]
    assert len(targets) >= 3, targets  # two layers (one with mask) + original mask
    assert any(call[0] == "prop" and call[1][1] == "clip" for call in row_stub.calls)

    # Image Editor with no Frame By Plane object active: the panel finds the
    # layer from the image on screen (the merged frames the plane plays).
    from types import SimpleNamespace
    played = native.fbp_native_sequence_nodes(native._native_material_from_rig(rig))[0].image
    assert pl.rig_for_image(played) == rig
    image_context = SimpleNamespace(object=None, space_data=SimpleNamespace(type='IMAGE_EDITOR', image=played))
    stub = StubLayout()
    paint_layers_ui.draw_layers_panel(stub, image_context)
    assert any(call[0] == "operator" and call[1][0] == "fbp.paint_layers_edit" for call in stub.calls)
    stub = StubLayout()
    paint_layers_ui.draw_layers_panel(stub, SimpleNamespace(object=None, space_data=None))
    assert any(call[0] == "label" for call in stub.calls)

    # Pure compositing math against the reference formula.
    import numpy as np
    base = np.zeros((1, 1, 4), np.float32)
    base[0, 0] = (1.0, 0.0, 0.0, 0.5)
    top_rgb = np.zeros((1, 1, 4), np.float32)
    top_rgb[0, 0] = (0.0, 0.0, 1.0, 1.0)
    out = pl.over(base, top_rgb, np.full((1, 1), 0.5, np.float32))
    assert np.allclose(out[0, 0], (1 / 3, 0.0, 2 / 3, 0.75), atol=1e-5), out[0, 0]

    # Remove everything: the plane plays the original files again.
    for _ in range(len(pl.layer_items(rig))):
        assert pl.remove_layer(rig, 0) == ""
    assert pl.set_mask(rig, -1, False) == ""
    assert pl.refresh_plane(rig)
    assert not pl.rig_plays_composite(rig)
    assert native.fbp_native_rig_contract_issues(rig) == []
    assert (layers_dir / pl.TRASH_DIRNAME).is_dir(), "removed layers go to the trash folder"

    for name in names:
        assert digest(workdir / name) == originals[name], f"original {name} was modified"
    print("FBPTEST paint_layers: PASS")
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
