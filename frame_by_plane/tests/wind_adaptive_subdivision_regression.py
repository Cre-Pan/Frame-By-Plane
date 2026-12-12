"""Wind subdivides only up to the requested density.

* On a single-quad plane, Subdivision N still gives 4 ** N faces, as before.
* On a plane that is already as dense as requested (for example after Mesh
  Wiggle), Wind adds no faces instead of multiplying them by 4 ** N.
* On a plane between the two, Wind adds only the missing levels.
* Mesh Wiggle, loaded from the bundled library, gets the same patch, and the
  patch is idempotent.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/wind_adaptive_subdivision_regression.py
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


def evaluated_faces(obj, group, level):
    modifier = obj.modifiers.new("Wind", 'NODES')
    modifier.node_group = group
    socket = next(
        item for item in group.interface.items_tree
        if getattr(item, "in_out", "") == 'INPUT' and item.name == "Subdivision"
    )
    assert module("effect_modifier_inputs")._fbp_modifier_input_set(
        modifier, socket.identifier, level
    ) or level == socket.default_value, level
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = obj.evaluated_get(depsgraph)
    count = len(evaluated.data.polygons)
    obj.modifiers.remove(modifier)
    return count


def main():
    registry = module("effects_registry")
    definition = registry.fbp_effect_definition("WIND_BENDER")
    builders = module("builtin_effects_geometry")
    group = builders._create_wind_bender("FBP Test Wind")
    assert int(group.get("fbp_adaptive_subdivision_version", 0)) == 1
    assert definition["kind"] == "GEOMETRY"

    single = grid_object("FBP Wind Single", 0)
    assert evaluated_faces(single, group, 0) == 1
    assert evaluated_faces(single, group, 3) == 4 ** 3
    assert evaluated_faces(single, group, 4) == 4 ** 4

    # 16 x 16 quads = 256 faces = 4 ** 4: already as dense as level 4.
    dense = grid_object("FBP Wind Dense", 15)
    assert evaluated_faces(dense, group, 4) == 256
    assert evaluated_faces(dense, group, 2) == 256
    # Level 5 asks for 1024 faces: one more level.
    assert evaluated_faces(dense, group, 5) == 1024

    # 4 x 4 quads = 16 faces = 4 ** 2: level 4 adds the two missing levels.
    middle = grid_object("FBP Wind Middle", 3)
    assert evaluated_faces(middle, group, 4) == 256

    # 3 x 3 = 9 faces sits between levels: rounding up keeps at least the
    # requested density (9 * 4 ** 3 = 576 >= 256).
    odd = grid_object("FBP Wind Odd", 2)
    assert evaluated_faces(odd, group, 4) == 9 * 4 ** 3
    # Mesh Wiggle comes from the bundled .blend and is patched on load.
    adaptive = module("adaptive_subdivision")
    wiggle = module("effect_assets").fbp_load_mesh_wiggle_group()
    assert wiggle is not None
    adaptive.patch_adaptive_subdivision(wiggle)
    nodes_after_first = len(wiggle.nodes)
    assert adaptive.patch_adaptive_subdivision(wiggle) is False
    assert len(wiggle.nodes) == nodes_after_first
    assert int(wiggle.get("fbp_adaptive_subdivision_version", 0)) == 1
    wiggle_single = grid_object("FBP Wiggle Single", 0)
    assert evaluated_faces(wiggle_single, wiggle, 2) == 16
    wiggle_dense = grid_object("FBP Wiggle Dense", 15)
    assert evaluated_faces(wiggle_dense, wiggle, 2) == 256
    print("FBP wind adaptive subdivision regression: PASS")


try:
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
