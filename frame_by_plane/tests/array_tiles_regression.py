"""Array and Kinetic Tiles render correctly in Cycles and beside other effects.

* The transparency limit FBP sets for a Cycles render covers every Array copy,
  every tile a ray can cross, both together, and keyframed counts.
* A Mesh effect added after Array is evaluated before it, and a layer whose
  order was changed by hand keeps showing something.
  The Add command keeps that order.
* Array leaves out copies scaled down to nothing.
* Flat tiles get no walls; Close Back adds one cap behind each raised tile.
* Groups saved by an earlier version are upgraded.
* With FBP_TEST_RENDER=1, a Cycles render has no black in place of transparency.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/array_tiles_regression.py
"""

import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path

import bpy
import numpy as np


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

ARRAY = "LAYERED_ECHO"
TILES = "KINETIC_TILES"


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


geo = module("geometry_nodes")
core = module("core")


def build_layer(folder):
    """A 64 x 48 drawing: an opaque disc on a transparent canvas."""
    width, height = 64, 48
    y, x = np.mgrid[0:height, 0:width]
    pixels = np.ones((height, width, 4), np.float32)
    pixels[..., 3] = np.hypot(x - width / 2, y - height / 2) < 14
    image = bpy.data.images.new("disc", width, height, alpha=True)
    image.pixels.foreach_set(pixels.ravel())
    image.filepath_raw = str(Path(folder) / "disc_0001.png")
    image.file_format = 'PNG'
    image.save()
    bpy.data.images.remove(image)
    return module("builder").build_fbp_rig(
        bpy.context, "Disc", str(folder), ["disc_0001.png"], (0.0, 0.0, 0.0),
        target_collection=bpy.context.scene.collection,
    )


def configure(rig, effect_id, **values):
    for name, value in values.items():
        setattr(rig, name, value)
        geo.update_effect_setting_cb(rig, bpy.context, effect_id, name)
    bpy.context.view_layer.update()


def surfaces(rig):
    return core._fbp_cycles_transparent_surface_count(bpy.context.scene, rigs=[rig])


def evaluated(plane):
    return plane.evaluated_get(bpy.context.evaluated_depsgraph_get())


def instance_count(plane):
    return sum(
        1 for item in bpy.context.evaluated_depsgraph_get().object_instances
        if item.is_instance and item.parent is not None and item.parent.original == plane
    )


def check_transparency_limit(rig):
    geo.fbp_add_effect(rig, ARRAY)
    configure(rig, ARRAY, fbp_layered_echo_render_layers=200)
    assert surfaces(rig) == 200, surfaces(rig)
    recommended, _count = core._fbp_cycles_recommended_transparent_bounces(bpy.context.scene, rigs=[rig])
    assert recommended >= 400, recommended
    configure(rig, ARRAY, fbp_layered_echo_render_layers=10)
    rig.keyframe_insert("fbp_layered_echo_render_layers", frame=1)
    rig.fbp_layered_echo_render_layers = 60
    rig.keyframe_insert("fbp_layered_echo_render_layers", frame=20)
    bpy.context.scene.frame_set(1)
    assert surfaces(rig) == 60, ("keyframed copies", surfaces(rig))
    rig.animation_data_clear()
    configure(rig, ARRAY, fbp_layered_echo_render_layers=10)

    geo.fbp_add_effect(rig, TILES)
    # 64 x 48: level 4 is an 18 x 14 grid.
    configure(rig, TILES, fbp_kinetic_tiles_render_subdivision=4)
    assert surfaces(rig) == 10 * 32, surfaces(rig)
    geo.fbp_remove_effect(rig, ARRAY)
    assert surfaces(rig) == 32, surfaces(rig)
    geo.fbp_remove_effect(rig, TILES)
    assert surfaces(rig) == 1, surfaces(rig)


def check_array_order(rig, plane):
    for effect_id in (TILES, "SCULPT_WAVES", "ACCORDION_FOLD"):
        geo.fbp_add_effect(rig, ARRAY)
        configure(rig, ARRAY, fbp_layered_echo_layers=5)
        geo.fbp_add_effect(rig, effect_id)
        bpy.context.view_layer.update()
        names = [item.name for item in plane.modifiers]
        array = geo.fbp_find_effect_modifier(rig, ARRAY)
        other = geo.fbp_find_effect_modifier(rig, effect_id)
        assert names.index(other.name) < names.index(array.name), names
        assert instance_count(plane) == 5, (effect_id, instance_count(plane))
        # Added the other way round, Array still copies the finished layer.
        geo.fbp_remove_effect(rig, ARRAY)
        geo.fbp_add_effect(rig, ARRAY)
        bpy.context.view_layer.update()
        array = geo.fbp_find_effect_modifier(rig, ARRAY)
        names = [item.name for item in plane.modifiers]
        assert names.index(other.name) < names.index(array.name), names
        assert instance_count(plane) == 5, (effect_id, instance_count(plane))
        # Order changed by hand: the copies must not disappear.
        plane.modifiers.move(names.index(array.name), names.index(other.name))
        bpy.context.view_layer.update()
        assert instance_count(plane) == 5, ("array first", effect_id, instance_count(plane))
        geo.fbp_remove_effect(rig, effect_id)
        geo.fbp_remove_effect(rig, ARRAY)


def check_add_command(rig, plane):
    """The Add command puts new rows on top, but a Mesh effect stays below Array."""
    # Background sessions skip the operator classes.
    command = module("effect_operators").FBP_OT_AddEffect
    registered = bool(getattr(command, "is_registered", False))
    if not registered:
        bpy.utils.register_class(command)
    for item in bpy.context.view_layer.objects:
        item.select_set(item == rig)
    bpy.context.view_layer.objects.active = rig

    def order():
        return [
            effect_id for effect_id in map(geo._fbp_geometry_effect_id_for_modifier, plane.modifiers)
            if effect_id
        ]

    for effect_id in ("SCULPT_WAVES", ARRAY, TILES, "INVERT", "ACCORDION_FOLD"):
        assert bpy.ops.fbp.add_effect(effect_id=effect_id) == {'FINISHED'}, effect_id
    configure(rig, ARRAY, fbp_layered_echo_layers=5)
    assert order() == ["SCULPT_WAVES", TILES, "ACCORDION_FOLD", ARRAY], order()
    geo.fbp_sync_effect_items(rig)
    assert order() == ["SCULPT_WAVES", TILES, "ACCORDION_FOLD", ARRAY], order()
    assert instance_count(plane) == 5, instance_count(plane)
    for effect_id in ("SCULPT_WAVES", ARRAY, TILES, "INVERT", "ACCORDION_FOLD"):
        geo.fbp_remove_effect(rig, effect_id)
    if not registered:
        bpy.utils.unregister_class(command)


def check_vanishing_copies(rig, plane):
    geo.fbp_add_effect(rig, ARRAY)
    configure(rig, ARRAY, fbp_layered_echo_layers=60, fbp_layered_echo_scale_step=-0.1)
    assert instance_count(plane) == 10, instance_count(plane)
    configure(rig, ARRAY, fbp_layered_echo_layers=16, fbp_layered_echo_scale_step=-0.025)
    assert instance_count(plane) == 16, instance_count(plane)
    geo.fbp_remove_effect(rig, ARRAY)


def check_tiles(rig, plane):
    geo.fbp_add_effect(rig, TILES)
    configure(
        rig, TILES, fbp_kinetic_tiles_subdivision=3,
        fbp_kinetic_tiles_thickness=0.1, fbp_kinetic_tiles_motion=0.0,
    )
    tiles = 9 * 7
    assert len(evaluated(plane).data.polygons) == tiles * 5
    configure(rig, TILES, fbp_kinetic_tiles_close_back=True)
    normals = [polygon.normal.z for polygon in evaluated(plane).data.polygons]
    assert len(normals) == tiles * 6, len(normals)
    assert sum(z > 0.9 for z in normals) == sum(z < -0.9 for z in normals) == tiles
    # Pushed back, the tile's own face already closes it.
    configure(rig, TILES, fbp_kinetic_tiles_thickness=-0.1)
    assert len(evaluated(plane).data.polygons) == tiles * 5
    configure(rig, TILES, fbp_kinetic_tiles_thickness=0.0)
    assert len(evaluated(plane).data.polygons) == tiles
    geo.fbp_remove_effect(rig, TILES)


def check_upgrade(rig):
    builtin, registry = module("builtin_effects"), module("effects_registry")
    assets = Path(builtin.__file__).parent / "assets"
    for effect_id, version in ((ARRAY, 2), (TILES, 3)):
        geo.fbp_add_effect(rig, effect_id)
        geo.fbp_find_effect_modifier(rig, effect_id).node_group["fbp_effect_contract_version"] = 1
        assert builtin.fbp_upgrade_stale_effect_groups(registry.FBP_EFFECT_REGISTRY, assets) >= 1
        group = geo.fbp_find_effect_modifier(rig, effect_id).node_group
        assert int(group["fbp_effect_contract_version"]) == version, effect_id
        geo.fbp_remove_effect(rig, effect_id)


def check_render(rig, plane, folder):
    """White drawing, no lights needed: any opaque black pixel is the bug."""
    scene = bpy.context.scene
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    world = plane.matrix_world
    center = world @ (sum((vertex.co for vertex in plane.data.vertices), plane.data.vertices[0].co * 0) / len(plane.data.vertices))
    normal = (world.to_3x3() @ plane.data.polygons[0].normal).normalized()
    side = (world.to_3x3() @ (plane.data.vertices[1].co - plane.data.vertices[0].co)).normalized()
    direction = (normal + side * 1.2).normalized()
    camera.location = center + direction * max(plane.dimensions) * 2.0
    camera.data.clip_start = 0.001
    camera.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 2
    scene.cycles.use_denoising = False
    scene.cycles.transparent_max_bounces = 8
    scene.render.resolution_x, scene.render.resolution_y = 96, 72
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    for effect_id, values in (
        (ARRAY, {"fbp_layered_echo_render_layers": 150, "fbp_layered_echo_spacing": 0.004,
                 "fbp_layered_echo_scale_step": 0.0}),
        (TILES, {"fbp_kinetic_tiles_render_subdivision": 6, "fbp_kinetic_tiles_thickness": 1.0}),
    ):
        geo.fbp_add_effect(rig, effect_id)
        configure(rig, effect_id, **values)
        path = str(Path(folder) / f"{effect_id}.png")
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(path)
        pixels = np.empty(96 * 72 * 4, np.float32)
        image.pixels.foreach_get(pixels)
        pixels = pixels.reshape(-1, 4)
        drawn = pixels[:, 3] > 0.9
        black = drawn & (pixels[:, :3].sum(axis=1) < 0.02)
        assert drawn.any(), (effect_id, "nothing rendered")
        assert not black.any(), (effect_id, int(black.sum()), "black pixels")
        geo.fbp_remove_effect(rig, effect_id)


def main():
    for item in tuple(bpy.data.objects):  # The startup cube would hide the layer.
        bpy.data.objects.remove(item)
    with tempfile.TemporaryDirectory() as folder:
        rig = build_layer(folder)
        plane = geo._fbp_plane(rig, repair=False)
        bpy.context.view_layer.objects.active = rig
        for effect_id, view, playback, render in (
            (ARRAY, "fbp_layered_echo_layers", "fbp_layered_echo_playback_layers", "fbp_layered_echo_render_layers"),
            (TILES, "fbp_kinetic_tiles_subdivision", "fbp_kinetic_tiles_playback_subdivision", "fbp_kinetic_tiles_render_subdivision"),
        ):
            values = {getattr(rig, name) for name in (view, playback, render)}
            assert len(values) == 1, (effect_id, "the viewport does not show what renders", values)
        check_transparency_limit(rig)
        check_array_order(rig, plane)
        check_add_command(rig, plane)
        check_vanishing_copies(rig, plane)
        check_tiles(rig, plane)
        check_upgrade(rig)
        if os.environ.get("FBP_TEST_RENDER") == "1":
            check_render(rig, plane, folder)
    print("PASS array_tiles_regression")


try:
    main()
except Exception:
    traceback.print_exc()
    raise SystemExit(1) from None
finally:
    if not INSTALLED_PACKAGE:
        addon.unregister()
