"""Extend keeps the area it adds under the image effects.

* Image samples wrap like the layer texture, whatever was added first, and go
  back to their own mode without Extend.
* Repeat and Transparent stop the samples at the sides Extend leaves alone.
* Bloom, Stained Glass and Edge Distance Mask get the outer border, also in
  files saved before they had Border inputs.
* A mirrored strip is the mirror image of the picture (small Cycles renders).

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/extend_effects_regression.py
"""

import importlib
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
if not INSTALLED_PACKAGE:
    addon.register()

geo = importlib.import_module(f"{PACKAGE_NAME}.geometry_nodes")
builder = importlib.import_module(f"{PACKAGE_NAME}.builder")
handlers = importlib.import_module(f"{PACKAGE_NAME}.handlers")
schema = importlib.import_module(f"{PACKAGE_NAME}.effect_schema")

SIZE = 48
SIDES = ("left", "right", "bottom", "top")


def write_png(path):
    """Write a colored disc that touches the left border, on transparency."""
    def chunk(kind, data):
        data = kind + data
        return struct.pack(">I", len(data) - 4) + data + struct.pack(">I", zlib.crc32(data) & 0xFFFFFFFF)

    rows = b""
    for y in range(SIZE):
        rows += b"\x00"
        for x in range(SIZE):
            inside = (x - 12) ** 2 + (y - 24) ** 2 < 16 ** 2
            rows += bytes((60 + 4 * x, 40 + 4 * y, 220 - 3 * x, 255 if inside else 0))
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def extend(rig, mode, **amounts):
    rig.fbp_extend_mode = mode
    for side in SIDES:
        setattr(rig, f"fbp_extend_{side}", amounts.get(side, 0.0))


def effect_node(rig, effect_id):
    return geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id)[0]


def samples(rig, effect_id):
    return geo._fbp_matrix_source_image_nodes(effect_node(rig, effect_id).node_tree)


def modes(rig, effect_id):
    return {image.extension for image in samples(rig, effect_id)}


def limits(rig, effect_id):
    tree = effect_node(rig, effect_id).node_tree
    return [node for node in tree.nodes if node.get("fbp_extend_limit_for")]


def borders(rig, effect_id):
    inputs = effect_node(rig, effect_id).inputs
    return tuple(round(inputs[name].default_value, 4) for name, _default in schema.FBP_BORDER_SOCKETS)


def test_wrap_modes(rig):
    assert geo.fbp_add_effect(rig, "GAUSSIAN_BLUR")
    assert geo.fbp_add_effect(rig, "RIM")
    assert modes(rig, "GAUSSIAN_BLUR") == {"EXTEND"}
    assert modes(rig, "RIM") == {"CLIP"}
    count = len(effect_node(rig, "GAUSSIAN_BLUR").node_tree.nodes)
    uv_sources = [image.inputs["Vector"].links[0].from_node.name for image in samples(rig, "GAUSSIAN_BLUR")]
    for mode, wanted in (("MIRROR", "MIRROR"), ("REPEAT", "REPEAT"), ("TRANSPARENT", "CLIP"), ("EDGE", "EXTEND")):
        extend(rig, mode, left=0.5)
        assert modes(rig, "GAUSSIAN_BLUR") == modes(rig, "RIM") == {wanted}, (mode, modes(rig, "GAUSSIAN_BLUR"))
        limited = len(limits(rig, "GAUSSIAN_BLUR"))
        assert limited == (2 * len(samples(rig, "GAUSSIAN_BLUR")) if wanted in {"REPEAT", "CLIP"} else 0), (mode, limited)
    # Only the side that is not extended has a limit.
    extend(rig, "REPEAT", left=0.5)
    low = next(node for node in limits(rig, "GAUSSIAN_BLUR") if node.operation == "MAXIMUM").inputs[1].default_value
    assert low[0] < -100.0 and abs(low[1] - 0.5 / SIZE) < 1.0e-6, tuple(low)
    rig.fbp_extend_bottom = 0.5
    low = next(node for node in limits(rig, "GAUSSIAN_BLUR") if node.operation == "MAXIMUM").inputs[1].default_value
    assert low[1] < -100.0, tuple(low)
    extend(rig, "REPEAT", left=0.5, right=0.5, bottom=0.5, top=0.5)
    assert not limits(rig, "GAUSSIAN_BLUR")
    # Without Extend every sample is back to its own mode and UV.
    extend(rig, "REPEAT")
    assert modes(rig, "GAUSSIAN_BLUR") == {"EXTEND"} and modes(rig, "RIM") == {"CLIP"}
    tree = effect_node(rig, "GAUSSIAN_BLUR").node_tree
    assert len(tree.nodes) == count
    assert uv_sources == [image.inputs["Vector"].links[0].from_node.name for image in samples(rig, "GAUSSIAN_BLUR")]
    # An effect added to a layer that is already extended.
    extend(rig, "MIRROR", left=0.5)
    assert geo.fbp_add_effect(rig, "ASCII_MATRIX")
    assert modes(rig, "ASCII_MATRIX") == {"MIRROR"}
    for effect_id in ("GAUSSIAN_BLUR", "RIM", "ASCII_MATRIX"):
        geo.fbp_remove_effect(rig, effect_id)
    extend(rig, "MIRROR")


def test_borders(rig):
    effects = ("BLOOM", "STAINED_GLASS", "EDGE_DISTANCE_MASK")
    for effect_id in effects:
        assert geo.fbp_add_effect(rig, effect_id)
        assert borders(rig, effect_id) == (0.0, 1.0, 0.0, 1.0), effect_id
    extend(rig, "MIRROR", left=0.5, top=1.0)
    for effect_id in effects:
        assert borders(rig, effect_id) == (-0.25, 1.0, 0.0, 1.5), (effect_id, borders(rig, effect_id))
    # Empty strips: the picture keeps its border, the Bloom halo fills them.
    extend(rig, "TRANSPARENT", left=0.5)
    assert borders(rig, "STAINED_GLASS") == borders(rig, "EDGE_DISTANCE_MASK") == (0.0, 1.0, 0.0, 1.0)
    assert borders(rig, "BLOOM") == (-0.25, 1.0, 0.0, 1.0)
    extend(rig, "MIRROR")
    for effect_id in effects:
        assert borders(rig, effect_id) == (0.0, 1.0, 0.0, 1.0), effect_id


def test_edge_pixel_strip_keeps_uvs(rig):
    extend(rig, "EDGE", left=0.5)
    us = [loop.uv[0] for loop in rig.fbp_plane_target.data.uv_layers["UVMap"].data]
    assert abs(min(us) + 0.25) < 1.0e-6, min(us)
    extend(rig, "MIRROR")


def test_old_groups_are_upgraded(rig):
    """Groups saved without the Border inputs get them, with the right values."""
    extend(rig, "MIRROR", left=0.5)
    for effect_id in ("BLOOM", "STAINED_GLASS", "EDGE_DISTANCE_MASK"):
        tree = effect_node(rig, effect_id).node_tree
        tree["fbp_effect_contract_version"] = 1
        for item in tuple(tree.interface.items_tree):
            if item.item_type == "SOCKET" and item.name.startswith("Border "):
                tree.interface.remove(item)
    rig.fbp_bloom_intensity = 1.5
    handlers.fbp_deferred_load_post_rebuild()
    for effect_id in ("BLOOM", "STAINED_GLASS", "EDGE_DISTANCE_MASK"):
        assert borders(rig, effect_id) == (-0.25, 1.0, 0.0, 1.0), effect_id
        assert modes(rig, effect_id) == {"MIRROR"}, effect_id
        geo.fbp_remove_effect(rig, effect_id)
    extend(rig, "MIRROR")


def render_alpha(path):
    """Return rows of (r, g, b, a) of one small Cycles render."""
    scene = bpy.context.scene
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(str(path))
    width, height = image.size
    flat = list(image.pixels)
    bpy.data.images.remove(image)
    return [[flat[4 * (y * width + x):4 * (y * width + x) + 4] for x in range(width)] for y in range(height)]


def test_mirrored_strip(rig, work):
    from mathutils import Vector
    scene = bpy.context.scene
    extend(rig, "MIRROR", left=2.0)
    bpy.context.view_layer.update()
    plane = rig.fbp_plane_target
    corners = [plane.matrix_world @ Vector(corner) for corner in plane.bound_box]
    normal = (plane.matrix_world.to_3x3() @ plane.data.polygons[0].normal).normalized()
    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = max(a.x for a in corners) - min(a.x for a in corners)
    camera.location = sum(corners, Vector()) / 8 + normal * 5
    camera.rotation_euler = (-normal).to_track_quat("-Z", "Y").to_euler()
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = False
    scene.render.film_transparent = True
    scene.render.resolution_x, scene.render.resolution_y = 2 * SIZE, SIZE
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    for effect_id in (
        "GAUSSIAN_BLUR", "DEPTH_BLUR", "TILT_SHIFT", "OIL_PAINT", "RGB_PIXELS",
        "LUMINANCE_MASK", "EDGE_DISTANCE_MASK", "RIM", "BLOOM",
    ):
        assert geo.fbp_add_effect(rig, effect_id)
        rows = render_alpha(work / f"{effect_id}.png")
        picture = sum(row[x][3] for row in rows for x in range(SIZE, 2 * SIZE))
        strip = sum(row[x][3] for row in rows for x in range(SIZE))
        assert picture > 20.0, (effect_id, picture)
        assert abs(strip - picture) < 0.06 * picture, (effect_id, strip, picture)
        geo.fbp_remove_effect(rig, effect_id)


try:
    for obj in tuple(bpy.data.objects):
        bpy.data.objects.remove(obj)
    work = Path(tempfile.mkdtemp(prefix="fbp_extend_effects_"))
    write_png(work / "disc.png")
    rig = builder.build_fbp_rig(
        bpy.context, "Disc", str(work), ["disc.png"], (0, 0, 0),
        target_collection=bpy.context.scene.collection,
    )
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    test_wrap_modes(rig)
    test_borders(rig)
    test_edge_pixel_strip_keeps_uvs(rig)
    test_old_groups_are_upgraded(rig)
    test_mirrored_strip(rig, work)
    print("FBPTEST extend_effects: PASS")
except Exception:
    traceback.print_exc()
    raise
finally:
    if not INSTALLED_PACKAGE:
        try:
            addon.unregister()
        except Exception:
            traceback.print_exc()
