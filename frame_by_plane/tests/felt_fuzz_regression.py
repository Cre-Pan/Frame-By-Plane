"""Felt Fuzz stays light and follows the image alpha.

* Render Density gives about that many strands, each a 4-triangle ribbon at the
  default subdivisions; thick, yarn-like strands stay tubes.
* Every strand starts on an opaque pixel, and the whole silhouette is covered,
  including lines thinner than a cell of the sampling grid.
* A fully transparent image gives no strands and keeps the plane.
* A group saved by an older version is replaced when the file is opened.

Run with Blender 5.2 or 5.3:
    blender -b --factory-startup --python-exit-code 1 \
        --python frame_by_plane/tests/felt_fuzz_regression.py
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

SIZE = 256
COUNT = 4000


def module(name):
    return importlib.import_module(f"{PACKAGE_NAME}.{name}")


def make_image(folder, name, alpha):
    """Save ``alpha`` as the alpha of a flat image; rows go bottom to top."""
    pixels = np.ones((SIZE, SIZE, 4), np.float32)
    pixels[..., 3] = alpha
    image = bpy.data.images.new(name, SIZE, SIZE, alpha=True)
    image.pixels.foreach_set(pixels.ravel())
    image.filepath_raw = str(Path(folder) / f"{name}.png")
    image.file_format = 'PNG'
    image.save()
    return image


def strands_of(image, group, **settings):
    """Return the strand faces per strand and the strand UVs (one per strand)."""
    bpy.ops.mesh.primitive_plane_add(size=2.0)
    plane = bpy.context.object
    modifier = plane.modifiers.new("Felt Fuzz", 'NODES')
    modifier.node_group = group
    for node in group.nodes:
        if node.get("fbp_alpha_image_node", False):
            node.inputs["Image"].default_value = image
    geometry = module("geometry_nodes")
    values = {"Render Density": float(COUNT), "Viewport %": 1.0, **settings}
    for name, value in values.items():
        identifier = geometry._fbp_interface_input_identifier(group, name)
        geometry._fbp_modifier_input_set(modifier, identifier, value)
    plane.update_tag()
    bpy.context.view_layer.update()
    mesh = plane.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    uv = np.empty(len(mesh.loops) * 2, np.float32)
    mesh.uv_layers["UVMap"].uv.foreach_get("vector", uv)
    uv = uv.reshape(-1, 2)
    faces = len(mesh.polygons) - 1
    bpy.data.objects.remove(plane)
    # All corners of a strand share the UV of its root.
    corner = ((uv == 0.0) | (uv == 1.0)).all(axis=1)  # the plane's own quad
    assert corner.sum() == 4, corner.sum()
    roots = np.unique(uv[~corner], axis=0)
    return faces, roots


def check(image, group, alpha, expected, tolerance):
    faces, roots = strands_of(image, group)
    assert abs(len(roots) - expected) <= expected * tolerance, (len(roots), expected)
    assert faces == 2 * len(roots), (faces, len(roots))
    cells = np.clip((roots * SIZE).astype(int), 0, SIZE - 1)
    reach = alpha.copy()  # linear filtering reaches the next pixel
    for axis in (0, 1):
        reach = np.maximum(reach, np.maximum(np.roll(reach, 1, axis), np.roll(reach, -1, axis)))
    assert (reach[cells[:, 1], cells[:, 0]] > 0.0).all(), "strand on a transparent pixel"
    return cells


def run():
    geometry = module("geometry_nodes")
    builtin = module("builtin_effects")
    registry = module("effects_registry")
    definition = registry.FBP_EFFECT_REGISTRY["FELT_FUZZ"]
    group = geometry._fbp_load_effect_group("FELT_FUZZ")
    assert builtin._builtin_group_is_complete(group, definition)
    y, x = np.mgrid[0:SIZE, 0:SIZE] / SIZE

    with tempfile.TemporaryDirectory() as folder:
        disc = (np.hypot(x - 0.5, y - 0.45) < 0.3).astype(np.float32)
        image = make_image(folder, "disc", disc)
        cells = check(image, group, disc, COUNT, 0.1)
        blocks = np.zeros((16, 16))
        np.add.at(blocks, (cells[:, 1] // 16, cells[:, 0] // 16), 1)
        full = disc.reshape(16, 16, 16, 16).mean((1, 3)) == 1.0
        assert (blocks[full] > 0).all(), "opaque area without strands"

        # Two pixels wide and clear of the 32 x 32 grid: no grid point is on it.
        line = np.zeros((SIZE, SIZE), np.float32)
        slope = (0.313 + 0.4 * x[0]) * SIZE
        for column in range(20, SIZE - 20):
            line[int(slope[column]):int(slope[column]) + 2, column] = 1.0
        thin = make_image(folder, "line", line)
        _faces, roots = strands_of(thin, group)
        columns = np.unique((roots[:, 0] * 16).astype(int))
        assert len(roots) > COUNT * 0.1 and len(columns) >= 14, (len(roots), columns)

        empty = make_image(folder, "empty", np.zeros((SIZE, SIZE), np.float32))
        faces, _roots = strands_of(empty, group)
        assert faces == 0, faces
        faces, roots = strands_of(empty, group, **{"Use Alpha Mask": False})
        assert abs(len(roots) - COUNT) < COUNT * 0.1, len(roots)

        faces, roots = strands_of(image, group, **{"Fuzz Radius": 0.01})
        assert faces == 6 * len(roots), (faces, len(roots))

        bpy.ops.mesh.primitive_plane_add(size=2.0)
        modifier = bpy.context.object.modifiers.new("Saved Felt Fuzz", 'NODES')
        modifier.node_group = group
        group["fbp_effect_contract_version"] = 1
        assert builtin.fbp_upgrade_stale_effect_groups(
            registry.FBP_EFFECT_REGISTRY, Path(builtin.__file__).parent / "assets"
        ) >= 1
        assert int(modifier.node_group["fbp_effect_contract_version"]) == 3


try:
    run()
except Exception:
    traceback.print_exc()
    print("FELT_FUZZ_REGRESSION_FAILED")
    sys.exit(1)
print("FELT_FUZZ_REGRESSION_OK")
