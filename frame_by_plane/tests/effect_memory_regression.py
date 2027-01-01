"""Mesh effects do not multiply the faces of a mesh without a limit.

* Crumple over a dense mesh adds no faces, over separate pieces it gives each
  piece the detail it asks for, and it never exceeds its face budget.
* Crystal at its highest settings stays within its face budget.
* Frame Stack realizes light slices and keeps heavy ones as instances, with
  the values its material reads stored on the instance.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \\
        --python frame_by_plane/tests/effect_memory_regression.py
"""

import importlib
import os
import sys
import traceback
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


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def grid_object(name, cuts):
    """A flat plane with ``(cuts + 1) ** 2`` quads."""
    mesh = bpy.data.meshes.new(name)
    size = cuts + 1
    vertices = [
        (x / size - 0.5, y / size - 0.5, 0.0)
        for y in range(size + 1)
        for x in range(size + 1)
    ]
    faces = [
        (
            y * (size + 1) + x,
            y * (size + 1) + x + 1,
            (y + 1) * (size + 1) + x + 1,
            (y + 1) * (size + 1) + x,
        )
        for y in range(size)
        for x in range(size)
    ]
    mesh.from_pydata(vertices, [], faces)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def evaluate(obj, group, values):
    """Apply ``group`` to ``obj`` and return (own faces, instances, all faces, instance mesh)."""
    modifier = obj.modifiers.new("Effect", 'NODES')
    modifier.node_group = group
    setter = module("effect_modifier_inputs")._fbp_modifier_input_set
    for item in group.interface.items_tree:
        if getattr(item, "in_out", "") == 'INPUT' and item.name in values:
            setter(modifier, item.identifier, values[item.name])
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    own = len(obj.evaluated_get(depsgraph).data.polygons)
    instances = total = 0
    names = set()
    for item in depsgraph.object_instances:
        if item.object.original != obj or item.object.type != 'MESH':
            continue
        faces = len(item.object.data.polygons)
        total += faces
        if item.is_instance and faces:
            instances += 1
            names.update(attribute.name for attribute in item.object.data.attributes)
    obj.modifiers.remove(modifier)
    return own, instances, total, names


def separate_quads(name, count):
    """``count`` unit quads stacked in depth, like Frame Stack slices."""
    mesh = bpy.data.meshes.new(name)
    corners = ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5), (-0.5, 0.5))
    mesh.from_pydata(
        [(x, y, -0.01 * index) for index in range(count) for x, y in corners], [],
        [tuple(range(index * 4, index * 4 + 4)) for index in range(count)],
    )
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def plane_with_crumbs(name, count):
    """One unit quad next to many tiny ones: a plane with strands on it."""
    mesh = bpy.data.meshes.new(name)
    vertices = [(-0.5, -0.5, 0.0), (0.5, -0.5, 0.0), (0.5, 0.5, 0.0), (-0.5, 0.5, 0.0)]
    size = 0.001
    for index in range(count):
        x, y = (index % 100) * 0.005 - 0.25, (index // 100) * 0.005 - 0.25
        vertices += [(x, y, 0.01), (x + size, y, 0.01), (x + size, y + size, 0.01), (x, y + size, 0.01)]
    mesh.from_pydata(vertices, [], [tuple(range(index * 4, index * 4 + 4)) for index in range(count + 1)])
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def check_crumple():
    adaptive = module("adaptive_subdivision")
    geometry = module("geometry_nodes")
    group = geometry._fbp_load_effect_group("STOP_MOTION_CRUMPLE")
    assert group is not None
    adaptive.patch_adaptive_subdivision(group, "STOP_MOTION_CRUMPLE")
    count = len(group.nodes)
    assert adaptive.patch_adaptive_subdivision(group, "STOP_MOTION_CRUMPLE") is False
    assert len(group.nodes) == count

    def faces(obj, level):
        return evaluate(obj, group, {"Resolution": level})[0]

    single = grid_object("FBP Crumple Single", 0)
    assert [faces(single, level) for level in (0, 3, 4, 6)] == [1, 64, 256, 4096]
    dense = grid_object("FBP Crumple Dense", 63)
    assert faces(dense, 4) == 4096 and faces(dense, 6) == 4096
    # Every piece keeps its own detail, however many there are.
    assert faces(separate_quads("FBP Crumple Pieces", 24), 4) == 24 * 256
    # One large face next to thousands of small ones is held by the budget.
    crumbs = plane_with_crumbs("FBP Crumple Crumbs", 8000)
    held = faces(crumbs, 6)
    assert 8001 < held <= adaptive.SUBDIVISION_FACE_BUDGET, held


def image_plane(name):
    """A unit plane with UVs and an opaque image."""
    obj = grid_object(name, 0)
    layer = obj.data.uv_layers.new(name="UVMap")
    for loop in obj.data.loops:
        x, y, _z = obj.data.vertices[loop.vertex_index].co
        layer.data[loop.index].uv = (x + 0.5, y + 0.5)
    return obj


def check_crystal():
    builders = module("builtin_effects_geometry")
    group = builders._create_crystal("FBP Test Crystal")
    image = bpy.data.images.new("FBP Opaque", 16, 16, alpha=True)
    image.generated_color = (0.5, 0.5, 0.5, 1.0)
    for node in group.nodes:
        if node.get("fbp_alpha_image_node"):
            node.inputs["Image"].default_value = image
    obj = image_plane("FBP Crystal Plane")

    def faces(subdivision, silhouette, surface):
        return evaluate(obj, group, {
            "Subdivision": subdivision, "Silhouette Detail": silhouette, "Surface Subdivision": surface,
        })[0]

    # Levels inside the budget are untouched: each one is four times denser.
    light, dense = faces(4, 2, 1), faces(5, 2, 1)
    assert light >= 4 ** 7 and 3.5 < dense / light < 4.5, (light, dense)
    highest = faces(8, 4, 2)
    assert 4 ** 10 <= highest <= 3 * builders.CRYSTAL_FACE_BUDGET, highest


def check_frame_stack():
    builders = module("builtin_effects_geometry")
    group = builders._create_frame_stack("FBP Test Frame Stack")
    table = bpy.data.images.new("FBP Table", 64, 1, float_buffer=True)
    table.generated_color = (0.0, 1.0, 0.0, 1.0)
    for node in group.nodes:
        if node.get("fbp_frame_stack_table_node"):
            node.inputs["Image"].default_value = table
    values = {"Slices": 9, "Use Atlas": True, "Cycle Length": 20, "Stack Position": 19, "Frame Step": 1}
    light = grid_object("FBP Stack Light", 0)
    assert evaluate(light, group, values)[:3] == (9, 0, 9), evaluate(light, group, values)[:3]
    heavy = grid_object("FBP Stack Heavy", 255)
    own, instances, total, names = evaluate(heavy, group, values)
    assert (own, instances, total) == (65536, 8, 9 * 65536), (own, instances, total)
    assert "fbp_frame_stack_uv" in names, names
    # Knit & Crochet stitches have no UVMap: slices copied in full read theirs.
    stitches = grid_object("FBP Stack Stitches", 1)
    uv = stitches.data.attributes.new("fbp_yarn_uv", 'FLOAT_VECTOR', 'POINT')
    for item in uv.data:
        item.vector = (0.25, 0.75, 0.0)
    modifier = stitches.modifiers.new("Effect", 'NODES')
    modifier.node_group = group
    setter = module("effect_modifier_inputs")._fbp_modifier_input_set
    for item in group.interface.items_tree:
        if getattr(item, "in_out", "") == 'INPUT' and item.name in values:
            setter(modifier, item.identifier, values[item.name])
    mesh = stitches.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    shown = [tuple(item.vector) for item in mesh.attributes["fbp_frame_stack_uv"].data]
    assert len(mesh.polygons) == 9 * 4 and (0.25, 0.75) in shown, (len(mesh.polygons), set(shown))


def main():
    check_crumple()
    check_crystal()
    check_frame_stack()
    print("FBP effect memory regression: PASS")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
