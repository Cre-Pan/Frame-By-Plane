"""Surface Conform follows its target from the moment the target is chosen.

* Added without a target the effect waits with its modifier off, but that pause
  is never saved as if the artist had hidden the effect: choosing a target
  switches viewport and render on. The same holds for the other mesh effects
  that pause at zero strength.
* Hiding the effect still wins over the pause.
* Project keeps the drawing's proportions, Nearest wraps to the closest points,
  and both stay above the target between their points.
* Max Distance leaves far points flat and Soft Limit fades towards it.
* A target picked or cleared in the Modifiers panel reaches the layer.
* Layers saved before contract 3 keep the Nearest method and lose the pause
  saved as hidden.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/surface_conform_regression.py
"""

import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path

import bpy
from mathutils import Vector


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

EFFECT = "SURFACE_CONFORM"
SPHERE_RADIUS = 1.25


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def build_layer(folder):
    image = bpy.data.images.new("FBP Conform Source", 64, 48, alpha=True)
    image.pixels = [1.0] * (64 * 48 * 4)
    image.filepath_raw = str(folder / "conform_0001.png")
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    return module("builder").build_fbp_rig(
        bpy.context, "Conform", str(folder), ["conform_0001.png"], (0.0, 0.0, 0.0),
        target_collection=bpy.context.scene.collection,
    )


def main(folder):
    geo = module("geometry_nodes")
    rig = build_layer(folder)
    plane = geo._fbp_plane(rig, repair=False)
    bpy.context.view_layer.update()
    forward = (plane.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))).normalized()
    center = plane.matrix_world.translation.copy()

    def put(effect_id, **values):
        for name, value in values.items():
            setattr(rig, name, value)
            # The interface applies settings from a timer, absent in background.
            geo.update_effect_setting_cb(rig, bpy.context, effect_id, name)
        bpy.context.view_layer.update()

    def conform(**values):
        put(EFFECT, **{f"fbp_surface_conform_{name}": value for name, value in values.items()})

    def points():
        evaluated = plane.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return [vertex.co.copy() for vertex in evaluated.data.vertices], evaluated

    def shown(effect_id=EFFECT):
        modifier = geo.fbp_find_effect_modifier(rig, effect_id)
        return bool(modifier.show_viewport), bool(modifier.show_render)

    def stored(effect_id=EFFECT):
        return (
            geo._fbp_stored_effect_visibility(rig, effect_id, True),
            geo._fbp_stored_effect_render_visibility(rig, effect_id, True),
        )

    def width(coordinates):
        return max(co.x for co in coordinates) - min(co.x for co in coordinates)

    sphere_center = center - forward * 1.5
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=48, ring_count=24, radius=SPHERE_RADIUS, location=sphere_center)
    sphere = bpy.context.object
    bpy.context.view_layer.objects.active = rig
    flat_width = width(points()[0])

    # Choosing the target is all it takes.
    assert geo.fbp_add_effect(rig, EFFECT)
    geo.fbp_sync_effect_items(rig)
    module("native_modifiers").fbp_sync_native_modifiers(rig)
    assert shown() == (False, False), "nothing to evaluate without a target"
    assert stored() == (True, True), "the pause was saved as the artist's choice"
    assert geo.fbp_effect_visible_state(rig, EFFECT)
    assert geo.fbp_effect_render_visible_state(rig, EFFECT)
    conform(target=sphere)
    assert shown() == (True, True)
    assert min(co.z for co in points()[0]) < -0.2, "the plane must leave its flat position"

    # Project keeps the proportions, Nearest shrinks on a sphere.
    assert abs(width(points()[0]) - flat_width) < 0.02 * flat_width
    conform(method="NEAREST")
    assert width(points()[0]) < 0.8 * flat_width

    # No face centre sinks into the sphere, even with few points.
    local_center = plane.matrix_world.inverted() @ sphere_center
    for method in ("PROJECT", "NEAREST"):
        for level in (3, 5):
            conform(method=method, subdivision=level)
            coordinates, evaluated = points()
            sunk = [
                polygon for polygon in evaluated.data.polygons
                if (polygon.center - local_center).length < SPHERE_RADIUS * 0.995
                and polygon.center.xy.length < SPHERE_RADIUS * 0.8
            ]
            # The sphere is a polyhedron, hence the half percent. Corners past
            # its outline are left out: there is no surface behind them.
            assert not sunk, (method, level, len(sunk), len(coordinates))

    # Max Distance: far points stay flat, Soft Limit lowers what is left.
    conform(method="PROJECT", max_distance=0.1)
    assert max(abs(co.z) for co in points()[0]) < 1.0e-5
    conform(max_distance=0.4, soft_limit=0.0)
    hard = min(co.z for co in points()[0])
    conform(soft_limit=1.0)
    soft = min(co.z for co in points()[0])
    assert hard < soft < -0.01, (hard, soft)
    conform(max_distance=10.0, soft_limit=0.25)

    # Hidden stays hidden, whatever the target does.
    geo.fbp_set_effect_visible(rig, EFFECT, False)
    conform(target=None)
    assert shown() == (False, False) and stored() == (False, True)
    geo.fbp_sync_effect_items(rig)
    conform(target=sphere)
    assert shown() == (False, True)
    geo.fbp_set_effect_visible(rig, EFFECT, True)
    assert shown() == (True, True)

    # Targets made of instances.
    instances = bpy.data.collections.new("FBP Conform Instances")
    instances.objects.link(sphere)
    empty = bpy.data.objects.new("FBP Conform Instancer", None)
    bpy.context.scene.collection.objects.link(empty)
    empty.instance_type = "COLLECTION"
    empty.instance_collection = instances
    conform(target=empty)
    assert min(co.z for co in points()[0]) < -0.2

    # Edits made in the Modifiers panel.
    inputs = module("effect_modifier_inputs")
    modifier = geo.fbp_find_effect_modifier(rig, EFFECT)
    identifiers = {
        item.name: item.identifier for item in modifier.node_group.interface.items_tree
        if item.item_type == "SOCKET" and item.in_out == "INPUT"
    }
    for value in (sphere, None, sphere):
        inputs._fbp_modifier_input_set(modifier, identifiers["Target"], value)
        geo.fbp_pull_geometry_modifier_edits(rig)
        assert rig.fbp_surface_conform_target == value
    inputs._fbp_modifier_input_set(modifier, identifiers["Method"], 0)
    geo.fbp_pull_geometry_modifier_edits(rig)
    assert rig.fbp_surface_conform_method == "NEAREST"

    # A layer from an older file.
    conform(target=None, method="PROJECT")
    group = modifier.node_group
    group["fbp_effect_contract_version"] = 2
    geo._fbp_store_effect_visibility(rig, EFFECT, False)
    geo._fbp_store_effect_render_visibility(rig, EFFECT, False)
    assert geo.fbp_migrate_surface_conform_rigs() == 1
    assert stored() == (True, True) and rig.fbp_surface_conform_method == "NEAREST"
    group["fbp_effect_contract_version"] = 3
    assert geo.fbp_migrate_surface_conform_rigs() == 0
    geo.fbp_remove_effect(rig, EFFECT)

    # The other effects that pause: list refreshed while at zero, then back up.
    for effect_id, name in (
        ("ACCORDION_FOLD", "fbp_accordion_depth"),
        ("SCULPT_WAVES", "fbp_sculpt_waves_amplitude"),
        ("IMAGE_RELIEF", "fbp_image_relief_depth"),
    ):
        setattr(rig, name, 0.0)
        assert geo.fbp_add_effect(rig, effect_id)
        geo.fbp_sync_effect_items(rig)
        assert shown(effect_id) == (False, False), effect_id
        put(effect_id, **{name: 0.1})
        assert shown(effect_id) == (True, True), effect_id
        geo.fbp_remove_effect(rig, effect_id)
    print("FBP surface conform regression: PASS")


try:
    with tempfile.TemporaryDirectory() as temporary:
        main(Path(temporary))
except Exception:
    traceback.print_exc()
    sys.exit(1)
