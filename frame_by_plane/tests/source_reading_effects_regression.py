"""Blur, edge and print effects that read the layer image again.

* They are evaluated before the other color effects, whatever their row.
* Their pixel radii use the stored image size while Blender still reports a
  0 x 0 sequence, and a saved one-pixel size is repaired on load.
* A new effect scales its pixel sizes to the layer image; values the artist
  set are never touched. Built-in presets scale the same way.
* A new Dot Matrix and its presets keep dark drawings visible.
* A new Wave Mask, and a reset one, starts where its Detail has an effect; a
  saved one keeps its look.
* Neighbor samples follow the color effects evaluated before (checked with a
  Cycles render when FBP_TEST_RENDER=1).

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/source_reading_effects_regression.py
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
operators = importlib.import_module(f"{PACKAGE_NAME}.effect_operators")
registry = importlib.import_module(f"{PACKAGE_NAME}.effects_registry")


def write_png(path, width, height):
    """Write a mid-grey picture with a dark vertical bar in the middle."""
    def chunk(kind, data):
        data = kind + data
        return struct.pack(">I", len(data) - 4) + data + struct.pack(">I", zlib.crc32(data) & 0xFFFFFFFF)

    row = b"\x00" + b"".join(
        bytes((40, 40, 40, 255) if abs(x - width // 2) < width // 10 else (200, 150, 120, 255))
        for x in range(width)
    )
    Path(path).write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * height))
        + chunk(b"IEND", b"")
    )


def make_layer(work, name, width, height, x=0.0):
    folder = work / name
    folder.mkdir()
    names = [f"{name}_{frame:04d}.png" for frame in (1, 2)]
    for filename in names:
        write_png(folder / filename, width, height)
    scene = bpy.context.scene
    rig = builder.build_fbp_rig(
        bpy.context, name, str(folder), names, (x, 0, 0), target_collection=scene.collection
    )
    bpy.context.view_layer.objects.active = rig
    return rig


def evaluated(rig):
    material = geo._fbp_plane_materials(rig)[0]
    return [geo._fbp_shader_effect_id(node) for node in geo._fbp_color_stage_evaluation_nodes(material, rig)]


def texel(rig, effect_id):
    node = geo._fbp_find_shader_effect_nodes_for_rig(rig, effect_id)[0]
    return node, tuple(round(1.0 / node.inputs[name].default_value) for name in ("Texel X", "Texel Y"))


def test_order(rig):
    for stack in (["INVERT", "GAUSSIAN_BLUR", "ASCII_MATRIX"], ["ASCII_MATRIX", "GAUSSIAN_BLUR", "INVERT"]):
        for effect_id in stack:
            assert geo.fbp_add_effect(rig, effect_id)
        assert evaluated(rig) == ["GAUSSIAN_BLUR", "ASCII_MATRIX", "INVERT"], evaluated(rig)
        assert geo.fbp_source_reading_effect_covered(rig, "GAUSSIAN_BLUR")
        assert not geo.fbp_source_reading_effect_covered(rig, "ASCII_MATRIX")
        for effect_id in stack:
            geo.fbp_remove_effect(rig, effect_id)


def test_unloaded_sequence_size(rig):
    image = geo._fbp_shader_image_node(geo._fbp_plane_materials(rig)[0]).image
    size = (rig["fbp_source_width"], rig["fbp_source_height"])
    unloaded = tuple(image.size) == (0, 0)
    for effect_id in ("DEPTH_BLUR", "DITHER", "EDGE_DETECT"):
        assert geo.fbp_add_effect(rig, effect_id)
        node, found = texel(rig, effect_id)
        assert found == size, (effect_id, found, size, unloaded)
    # A file saved by an older version can hold the one-pixel size.
    for socket in ("Texel X", "Texel Y"):
        node.inputs[socket].default_value = 1.0
    geo._fbp_plane_materials(rig)[0]["fbp_shader_chain_wiring_version"] = 4
    assert geo.fbp_upgrade_shader_chains() == 1
    assert geo.fbp_upgrade_shader_chains() == 0
    assert texel(rig, "EDGE_DETECT")[1] == size
    for effect_id in ("DEPTH_BLUR", "DITHER", "EDGE_DETECT"):
        geo.fbp_remove_effect(rig, effect_id)


def test_start_values(small, large):
    geo.fbp_add_effect(small, "OIL_PAINT")
    assert small.fbp_oil_paint_radius == 6.0
    geo.fbp_add_effect(large, "OIL_PAINT")
    assert large.fbp_oil_paint_radius == 12.0
    node = geo._fbp_find_shader_effect_nodes_for_rig(large, "OIL_PAINT")[0]
    assert node.inputs["Radius"].default_value == 12.0
    large.fbp_oil_paint_radius = 5.0
    geo.fbp_remove_effect(large, "OIL_PAINT")
    geo.fbp_add_effect(large, "OIL_PAINT")
    assert large.fbp_oil_paint_radius == 5.0, "an artist value must survive"
    preset = operators.FBP_BUILTIN_EFFECT_PRESETS["OIL_PAINT"]["Impasto"]
    assert geo.fbp_scale_pixel_size_values(large, "OIL_PAINT", preset)["fbp_oil_paint_radius"] == 16.0
    assert geo.fbp_scale_pixel_size_values(small, "OIL_PAINT", preset) == preset
    for effect_id, names in registry.FBP_PIXEL_SIZE_PROPERTIES.items():
        known = {*registry.FBP_EFFECT_REGISTRY[effect_id].get("property_map", {})}
        assert set(names) <= known, (effect_id, names)
        assert all(hasattr(small, name) for name in names), effect_id
    for rig in (small, large):
        geo.fbp_remove_effect(rig, "OIL_PAINT")


def test_wave_mask_start(rig):
    roughness = "fbp_wave_mask_detail_roughness"

    def socket():
        return geo._fbp_find_shader_effect_nodes_for_rig(rig, "WAVE_MASK")[0].inputs["Detail Roughness"].default_value

    for effect_id, values in registry.FBP_EFFECT_START_VALUES.items():
        assert set(values) <= set(registry.FBP_EFFECT_REGISTRY[effect_id]["property_map"]), effect_id
    # Files saved before hold an untouched zero: the property default.
    assert rig.bl_rna.properties[roughness].default == 0.0
    assert geo.fbp_add_effect(rig, "WAVE_MASK")
    assert getattr(rig, roughness) == 0.5 and socket() == 0.5
    assert rig.fbp_wave_mask_detail == 0.0, "a new mask keeps its clean stripes"
    rig.property_unset(roughness)
    geo.fbp_update_shader_effect(rig, "WAVE_MASK")
    geo.fbp_add_effect(rig, "WAVE_MASK")
    assert getattr(rig, roughness) == 0.0 and socket() == 0.0, "an effect in use must keep its values"
    if not hasattr(bpy.types, "FBP_OT_reset_active_effect"):
        bpy.utils.register_class(operators.FBP_OT_ResetActiveEffect)
    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    assert bpy.ops.fbp.reset_active_effect(effect_id="WAVE_MASK") == {"FINISHED"}
    assert getattr(rig, roughness) == 0.5 and socket() == 0.5
    geo.fbp_remove_effect(rig, "WAVE_MASK")


def test_neighbor_samples_follow_earlier_effects(rig, work):
    """After Invert, flat areas must look like the same effect on the inverse."""
    scene = bpy.context.scene
    plane = geo._fbp_plane(rig)
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    bpy.context.view_layer.update()
    normal = (plane.matrix_world.to_3x3() @ plane.data.polygons[0].normal).normalized()
    corners = [plane.matrix_world @ vertex.co for vertex in plane.data.vertices]
    center = sum(corners[1:], corners[0].copy()) / len(corners)
    camera.location = center + normal * 10.0
    camera.rotation_euler = (-normal).to_track_quat("-Z", "Y").to_euler()
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = max((a - b).length for a in corners for b in corners) * 0.3
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 4
    scene.cycles.use_denoising = False
    scene.render.resolution_x = scene.render.resolution_y = 24
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Standard"

    def corner_color(effects):
        for effect_id in effects:
            geo.fbp_add_effect(rig, effect_id)
        # Rows are layers, the lowest is evaluated first.
        by_id = {geo._fbp_effect_ref_effect_id(token): token for token in geo._fbp_mixed_effect_tokens(rig)}
        geo._fbp_apply_mixed_effect_order(rig, [by_id[effect_id] for effect_id in reversed(effects)])
        assert evaluated(rig) == list(effects), evaluated(rig)
        scene.render.filepath = str(work / "render.png")
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(scene.render.filepath, check_existing=False)
        pixel = tuple(image.pixels[:3])
        bpy.data.images.remove(image)
        for effect_id in effects:
            geo.fbp_remove_effect(rig, effect_id)
        return pixel

    def near(a, b, tolerance=0.03):
        return all(abs(x - y) <= tolerance for x, y in zip(a, b))

    inverted = corner_color(["INVERT"])
    assert not near(inverted, corner_color([]), 0.1), "the fixture must change with Invert"
    for effect_id in ("UNSHARP_MASK", "CHROMATIC_ABERRATION"):
        found = corner_color(["INVERT", effect_id])
        assert near(found, inverted), (effect_id, found, inverted)
    for effect_id in ("ADAPTIVE_THRESHOLD", "PENCIL_SKETCH"):
        plain, found = corner_color([effect_id]), corner_color(["INVERT", effect_id])
        assert near(found, plain), (effect_id, found, plain)


def test_dot_matrix_dark_drawings(rig):
    """New Dot Matrix effects and presets keep a dark drawing visible."""
    assert geo.fbp_add_effect(rig, "DOT_MATRIX")
    assert abs(rig.fbp_dot_matrix_response - 0.5) < 1e-5
    assert abs(rig.fbp_dot_matrix_min_size - 0.3) < 1e-5
    presets = operators.FBP_BUILTIN_EFFECT_PRESETS["DOT_MATRIX"]
    written = [set(values) - {"fbp_dot_matrix_foreground"} for values in presets.values()]
    assert all(names == written[0] for names in written), "a preset leaves values of the previous one"
    for name in ("Printed Dots", "LED Wall"):
        assert operators._fbp_apply_preset_values(rig, "DOT_MATRIX", presets[name]), name
        assert rig.fbp_dot_matrix_invert == (name == "Printed Dots"), name
        assert not rig.fbp_dot_matrix_transparent_background, name
    geo.fbp_remove_effect(rig, "DOT_MATRIX")

    # Values the artist already chose survive adding the effect again.
    rig.fbp_dot_matrix_response = 2.0
    assert geo.fbp_add_effect(rig, "DOT_MATRIX")
    assert abs(rig.fbp_dot_matrix_response - 2.0) < 1e-5
    geo.fbp_remove_effect(rig, "DOT_MATRIX")


def main():
    with tempfile.TemporaryDirectory(prefix="fbp_source_reading_") as folder:
        work = Path(folder)
        for obj in list(bpy.data.objects):  # the default cube hides the layer
            bpy.data.objects.remove(obj)
        small = make_layer(work, "small", 64, 48)
        large = make_layer(work, "large", 1920, 1080, x=100.0)
        test_order(small)
        test_unloaded_sequence_size(small)
        test_start_values(small, large)
        test_dot_matrix_dark_drawings(small)
        test_wave_mask_start(small)
        if os.environ.get("FBP_TEST_RENDER") == "1":
            test_neighbor_samples_follow_earlier_effects(small, work)
    print("FBP_SOURCE_READING_EFFECTS_OK")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
